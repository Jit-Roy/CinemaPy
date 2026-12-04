from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QPushButton, QHBoxLayout, QFrame
from PySide6.QtGui import QPixmap, QImage, QPainter, QPainterPath, QColor, QIcon
from PySide6.QtCore import Qt, QUrl, QRunnable, QThreadPool, Signal, QObject
import hashlib
import os
import net_client

# ---------------------------------------------------------------------------
# Disk-persistent image cache with in-memory LRU layer
# ---------------------------------------------------------------------------
_CACHE_DIR = os.path.join(os.getenv('LOCALAPPDATA', os.path.expanduser('~')), 'CinemaPy', 'images')
os.makedirs(_CACHE_DIR, exist_ok=True)

_DISK_CACHE_MAX_BYTES = 250 * 1024 * 1024   # 250 MB cap
_DISK_CACHE_MAX_FILES = 1500
_MEM_CACHE_MAX = 300            # max number of images kept in RAM
_mem_cache: dict[str, bytes] = {}   # url -> raw bytes (insertion-ordered in Python 3.7+)
_PIXMAP_CACHE_MAX = 400
_pixmap_cache: dict[tuple, QPixmap] = {}  # (url, target_w, target_h) -> scaled QPixmap
_tv_badge_pixmap: QPixmap | None = None
_btn_style_cache: dict[tuple, str] = {}
import threading
import time
_cache_lock = threading.Lock()
_loader_lock = threading.Lock()
_prune_lock = threading.Lock()
ACTIVE_LOADERS = set()
_image_pool: QThreadPool | None = None


def get_image_pool() -> QThreadPool:
    """Dedicated bounded thread pool so image I/O never starves TMDB API calls."""
    global _image_pool
    if _image_pool is None:
        _image_pool = QThreadPool()
        _image_pool.setMaxThreadCount(10)
    return _image_pool

class _GlobalCleanupSignals(QObject):
    cleanup = Signal(object)

_cleanup_signals = _GlobalCleanupSignals()

def _do_cleanup(loader):
    with _loader_lock:
        ACTIVE_LOADERS.discard(loader)

_cleanup_signals.cleanup.connect(_do_cleanup)


def _url_to_cache_path(url: str) -> str:
    key = hashlib.md5(url.encode()).hexdigest()
    return os.path.join(_CACHE_DIR, key)


def _mem_put(url: str, data: bytes):
    """Insert into in-memory LRU cache, evicting oldest entry when full."""
    with _cache_lock:
        if url in _mem_cache:
            _mem_cache.pop(url)          # re-insert at end (most recently used)
        elif len(_mem_cache) >= _MEM_CACHE_MAX:
            try:
                _mem_cache.pop(next(iter(_mem_cache)))  # evict oldest
            except (RuntimeError, StopIteration, KeyError):
                pass
        _mem_cache[url] = data


def _get_cached_image(url: str) -> bytes | None:
    """Check memory cache first, then disk cache."""
    with _cache_lock:
        if url in _mem_cache:
            # Promote to end (LRU touch)
            data = _mem_cache.pop(url)
            _mem_cache[url] = data
            return data

    path = _url_to_cache_path(url)
    if os.path.exists(path):
        try:
            st = os.stat(path)
            with open(path, "rb") as f:
                data = f.read()
            if time.time() - st.st_mtime > 3600:
                try:
                    os.utime(path, None)
                except OSError:
                    pass
            _mem_put(url, data)
            return data
        except OSError:
            pass
    return None


def _save_to_disk(url: str, data: bytes):
    path = _url_to_cache_path(url)
    try:
        with open(path, "wb") as f:
            f.write(data)
    except OSError:
        pass


def prune_disk_cache(max_bytes: int = _DISK_CACHE_MAX_BYTES, max_files: int = _DISK_CACHE_MAX_FILES) -> int:
    """Evict oldest cached image files on disk when count or size exceeds caps."""
    if not _prune_lock.acquire(blocking=False):
        return 0
    removed = 0
    try:
        if not os.path.isdir(_CACHE_DIR):
            return 0
        entries = []
        total_bytes = 0
        with os.scandir(_CACHE_DIR) as it:
            for entry in it:
                if not entry.is_file():
                    continue
                try:
                    st = entry.stat()
                    entries.append((st.st_mtime, st.st_size, entry.path))
                    total_bytes += st.st_size
                except OSError:
                    continue

        total_files = len(entries)
        if total_files <= max_files and total_bytes <= max_bytes:
            return 0

        entries.sort(key=lambda x: x[0])  # oldest mtime first
        for _, size, path in entries:
            if total_files <= max_files and total_bytes <= max_bytes:
                break
            try:
                os.remove(path)
                total_files -= 1
                total_bytes -= size
                removed += 1
            except OSError:
                pass
        return removed
    finally:
        _prune_lock.release()


def normalize_image_url(url: str | None) -> str | None:
    if url and url.startswith("/"):
        return f"https://image.tmdb.org/t/p/w500{url}"
    return url


def get_cached_pixmap(url: str | None, target_w: int, target_h: int) -> QPixmap | None:
    norm = normalize_image_url(url)
    if not norm:
        return None
    key = (norm, target_w, target_h)
    pix = _pixmap_cache.pop(key, None)
    if pix is not None:
        _pixmap_cache[key] = pix
    return pix


def put_cached_pixmap(url: str | None, target_w: int, target_h: int, pixmap: QPixmap) -> None:
    norm = normalize_image_url(url)
    if not norm or pixmap.isNull():
        return
    key = (norm, target_w, target_h)
    if key in _pixmap_cache:
        _pixmap_cache.pop(key)
    elif len(_pixmap_cache) >= _PIXMAP_CACHE_MAX:
        try:
            _pixmap_cache.pop(next(iter(_pixmap_cache)))
        except (RuntimeError, StopIteration, KeyError):
            pass
    _pixmap_cache[key] = pixmap


def get_tv_badge_pixmap() -> QPixmap:
    global _tv_badge_pixmap
    if _tv_badge_pixmap is None:
        _tv_badge_pixmap = QIcon("assets/icons/tv_badge.svg").pixmap(14, 14)
    return _tv_badge_pixmap


def _get_card_btn_style(kind: str, active: bool, theme_name: str, primary: str, rgba_base: str) -> str:
    key = (kind, active, theme_name)
    cached = _btn_style_cache.get(key)
    if cached is not None:
        return cached
    base_style = "border-radius: 15px; font-weight: bold; font-size: 16px; border: none;"
    if kind == "watched":
        if active:
            style = (
                f"QPushButton {{ {base_style} background-color: rgba({rgba_base}, 0.4); color: {primary}; }}"
                f"QPushButton:hover {{ background-color: rgba({rgba_base}, 0.6); color: white; }}"
            )
        else:
            style = (
                f"QPushButton {{ {base_style} background-color: rgba(255, 255, 255, 0.1); color: #FFFFFF; }}"
                f"QPushButton:hover {{ background-color: rgba(255, 255, 255, 0.2); }}"
            )
    else:
        if active:
            style = (
                f"QPushButton {{ {base_style} font-size: 20px; background-color: rgba({rgba_base}, 0.4); color: {primary}; padding-bottom: 2px; }}"
                f"QPushButton:hover {{ background-color: rgba({rgba_base}, 0.6); color: white; }}"
            )
        else:
            style = (
                f"QPushButton {{ {base_style} font-size: 20px; background-color: rgba(255, 255, 255, 0.1); color: #FFFFFF; padding-bottom: 2px; }}"
                f"QPushButton:hover {{ background-color: rgba(255, 255, 255, 0.2); }}"
            )
    _btn_style_cache[key] = style
    return style


class ImageLoaderSignals(QObject):
    finished = Signal(bytes)
    finished_img = Signal(QImage)  # Must be QImage to ensure safe cross-thread copying


class ImageLoader(QRunnable):
    def __init__(self, url: str, target_size: tuple = None, logo_compose_spec: tuple = None):
        super().__init__()
        self.url = url
        if self.url and self.url.startswith("/"):
            self.url = f"https://image.tmdb.org/t/p/w500{self.url}"

        self.target_size = target_size
        self.logo_compose_spec = logo_compose_spec
        self.signals = ImageLoaderSignals()
        with _loader_lock:
            ACTIVE_LOADERS.add(self)

    @staticmethod
    def check_mem_cache(url: str):
        if url and url.startswith("/"):
            url = f"https://image.tmdb.org/t/p/w500{url}"
        with _cache_lock:
            if url in _mem_cache:
                data = _mem_cache.pop(url)
                _mem_cache[url] = data
                return data
        return None

    # Synchronous cache fetching removed to prevent UI thread blocking.
    # ImageLoader.run() handles cache checks asynchronously.

    def run(self):
        try:
            data = None
            cached = _get_cached_image(self.url)
            if cached is not None:
                data = cached
            else:
                headers = {"User-Agent": "WorldsIveWatched/1.0"}
                for attempt in range(3):
                    try:
                        status_code, content, retry_after = net_client.request_bytes_ex(
                            "GET", self.url, headers=headers, timeout=10
                        )
                        if status_code == 200 and content:
                            data = content
                            _mem_put(self.url, data)
                            _save_to_disk(self.url, data)
                            break
                        if status_code in (429, 500, 502, 503, 504) and attempt < 2:
                            time.sleep(net_client.compute_retry_delay(attempt, retry_after, base=0.5, cap=6.0))
                            continue
                        break
                    except net_client.RequestConnectionError:
                        if attempt < 2:
                            time.sleep(net_client.compute_retry_delay(attempt, base=0.5, cap=6.0))
                            continue
                        break

            if not data:
                try:
                    self.signals.finished.emit(b"")
                    self.signals.finished_img.emit(None)
                except RuntimeError:
                    pass
                return

            if self.logo_compose_spec is not None:
                from PySide6.QtGui import QImage, QPainter
                from PySide6.QtCore import Qt
                img = QImage()
                if img.loadFromData(data):
                    canvas_w, canvas_h, box_w, box_h, y_offset = self.logo_compose_spec
                    scaled_logo = img.scaled(box_w, box_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    final_img = QImage(canvas_w, canvas_h, QImage.Format_ARGB32_Premultiplied)
                    final_img.fill(Qt.transparent)
                    painter = QPainter(final_img)
                    painter.setRenderHint(QPainter.SmoothPixmapTransform)
                    x = (canvas_w - scaled_logo.width()) // 2
                    y = ((canvas_h - scaled_logo.height()) // 2) + y_offset
                    painter.drawImage(x, y, scaled_logo)
                    painter.end()
                    try:
                        self.signals.finished_img.emit(final_img)
                    except RuntimeError:
                        pass
                else:
                    try:
                        self.signals.finished_img.emit(None)
                    except RuntimeError:
                        pass
            elif self.target_size is not None:
                from PySide6.QtGui import QImage
                from PySide6.QtCore import Qt
                img = QImage()
                if img.loadFromData(data):
                    if self.target_size == (0, 0):
                        result_img = img
                    else:
                        result_img = img.scaled(
                            self.target_size[0], self.target_size[1],
                            Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
                        )
                    try:
                        self.signals.finished_img.emit(result_img)
                    except RuntimeError:
                        pass
                else:
                    try:
                        self.signals.finished_img.emit(None)
                    except RuntimeError:
                        pass
            else:
                try:
                    self.signals.finished.emit(data)
                except RuntimeError:
                    pass

        except Exception:
            try:
                self.signals.finished.emit(b"")
                self.signals.finished_img.emit(None)
            except RuntimeError:
                pass
        finally:
            try:
                _cleanup_signals.cleanup.emit(self)
            except RuntimeError:
                pass


class RoundedImage(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.pixmap = None

    def setPixmap(self, pixmap):
        self.pixmap = pixmap
        super().setPixmap(pixmap)

    def clear(self):
        self.pixmap = None
        super().clear()

    def paintEvent(self, event):
        if not self.pixmap:
            super().paintEvent(event)
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)

        path = QPainterPath()
        path.addRoundedRect(0, 0, self.width(), self.height(), 12, 12)

        painter.setClipPath(path)
        painter.drawPixmap(0, 0, self.width(), self.height(), self.pixmap)


class MovieCard(QWidget):
    def __init__(self, movie_data, on_status_change, on_click=None):
        super().__init__()
        self.movie_data = movie_data
        self.on_status_change = on_status_change
        self.on_click = on_click
        self.setObjectName("movieCard")
        self.setFixedSize(160, 280)
        self.setCursor(Qt.PointingHandCursor)

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setAlignment(Qt.AlignTop)

        # Poster Container
        self.poster_container = QWidget()
        self.poster_container.setFixedSize(160, 240)
        poster_layout = QVBoxLayout(self.poster_container)
        poster_layout.setContentsMargins(0, 0, 0, 0)

        self.poster_label = RoundedImage()
        self.poster_label.setFixedSize(160, 240)
        self.poster_label.setStyleSheet("background-color: #1A1C23; border-radius: 12px;")
        poster_layout.addWidget(self.poster_label)

        # Overlay Buttons (Hidden by default)
        self.overlay = QWidget(self.poster_container)
        self.overlay.setFixedSize(160, 240)
        self.overlay.setStyleSheet("""
            QWidget {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(0,0,0,0.6), stop:0.25 rgba(0,0,0,0),
                    stop:0.75 rgba(0,0,0,0), stop:1 rgba(0,0,0,0.6));
                border-radius: 12px;
            }
        """)
        overlay_layout = QVBoxLayout(self.overlay)
        overlay_layout.setContentsMargins(8, 8, 8, 8)

        overlay_layout.addStretch()

        btn_layout = QVBoxLayout()
        btn_layout.setSpacing(8)

        self.btn_later = QPushButton()
        self.btn_later.setFixedSize(32, 32)
        self.btn_later.setCursor(Qt.PointingHandCursor)
        self.btn_later.setFocusPolicy(Qt.NoFocus)
        self.btn_later.clicked.connect(lambda checked=False: self.on_action_click("watch_later"))

        self.btn_watched = QPushButton()
        self.btn_watched.setFixedSize(32, 32)
        self.btn_watched.setCursor(Qt.PointingHandCursor)
        self.btn_watched.setFocusPolicy(Qt.NoFocus)
        self.btn_watched.clicked.connect(lambda checked=False: self.on_action_click("watched"))

        btn_layout.addWidget(self.btn_later)
        btn_layout.addWidget(self.btn_watched)

        bottom_row = QHBoxLayout()
        bottom_row.addStretch()
        bottom_row.addLayout(btn_layout)

        overlay_layout.addLayout(bottom_row)

        self.update_buttons()

        self.overlay.hide()
        layout.addWidget(self.poster_container)

        # Title
        self.title_label = QLabel(self.movie_data.get("title", "Unknown"))
        self.title_label.setObjectName("movieTitle")
        self.title_label.setWordWrap(True)
        # Limit to 1 line
        font_metrics = self.title_label.fontMetrics()
        elided_text = font_metrics.elidedText(self.title_label.text(), Qt.ElideRight, 150)
        self.title_label.setText(elided_text)
        layout.addWidget(self.title_label)

        # Add TV badge
        if self.movie_data.get("media_type") == "tv":
            tv_badge = QLabel(self.poster_container)
            tv_badge.setPixmap(get_tv_badge_pixmap())
            tv_badge.setAlignment(Qt.AlignCenter)
            tv_badge.setStyleSheet("background-color: transparent;")
            tv_badge.setFixedSize(24, 24)
            tv_badge.move(8, 8)

        # Info
        rating = self.movie_data.get("vote_average", "N/A")

        raw_date = self.movie_data.get("release_date", "")
        if raw_date and len(raw_date) >= 10:
            try:
                from datetime import datetime
                date = datetime.strptime(raw_date[:10], "%Y-%m-%d").strftime("%b %d, %Y")
            except Exception:
                date = raw_date[:4]
        else:
            date = raw_date[:4] if raw_date else ""

        info_text = f"⭐ {rating}   {date}"
        self.info_label = QLabel(info_text)
        self.info_label.setObjectName("movieInfo")
        layout.addWidget(self.info_label)

        self.setLayout(layout)
        self.load_poster()

    def on_action_click(self, target_status):
        current_status = self.movie_data.get("status")
        new_status = "remove" if current_status == target_status else target_status
        # Optimistically update local status so update_buttons() reflects immediately
        self.movie_data["status"] = None if new_status == "remove" else new_status
        self.update_buttons()
        if self.on_status_change:
            self.on_status_change(self.movie_data, new_status)

    def update_buttons(self):
        import tmdb_api
        connected = tmdb_api.is_account_connected()
        self.btn_watched.setVisible(connected)
        self.btn_later.setVisible(connected)
        if not connected:
            return

        from ui.theme_manager import ThemeManager
        theme_name = ThemeManager.get_current_theme_name()
        theme = ThemeManager.THEMES[theme_name]
        primary = theme["primary"]
        rgba_base = theme["rgba_base"]

        status = self.movie_data.get("status")
        self.btn_watched.setText("✓")
        self.btn_watched.setStyleSheet(
            _get_card_btn_style("watched", status == "watched", theme_name, primary, rgba_base)
        )
        self.btn_later.setText("+")
        self.btn_later.setStyleSheet(
            _get_card_btn_style("later", status == "watch_later", theme_name, primary, rgba_base)
        )

    def enterEvent(self, event):
        self.overlay.show()
        super().enterEvent(event)

    def leaveEvent(self, event):
        # Only hide overlay if mouse truly left the card bounds
        # (not just moved to a child widget like a button inside the overlay)
        pos = self.mapFromGlobal(self.cursor().pos())
        if not self.rect().contains(pos):
            self.overlay.hide()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        # Prevent clicks on the buttons from triggering the detail page
        clicked_widget = self.childAt(event.pos())
        if clicked_widget in (self.btn_later, self.btn_watched):
            super().mouseReleaseEvent(event)
            return
            
        if self.on_click:
            self.on_click(self.movie_data)
        super().mouseReleaseEvent(event)

    def load_poster(self):
        url = self.movie_data.get("poster_path")
        if not url:
            return
        dpr = self.devicePixelRatioF()
        target_w = int(160 * dpr)
        target_h = int(240 * dpr)
        cached = get_cached_pixmap(url, target_w, target_h)
        if cached is not None:
            self.poster_label.setPixmap(cached)
            return
        loader = ImageLoader(url, target_size=(target_w, target_h))
        loader.signals.finished_img.connect(self.on_scaled_image_loaded)
        get_image_pool().start(loader)

    def on_scaled_image_loaded(self, img):
        if img:
            dpr = self.devicePixelRatioF()
            pixmap = QPixmap.fromImage(img)
            pixmap.setDevicePixelRatio(dpr)
            put_cached_pixmap(
                self.movie_data.get("poster_path"),
                int(160 * dpr),
                int(240 * dpr),
                pixmap,
            )
            self.poster_label.setPixmap(pixmap)
        else:
            self._retry_poster()

    def _retry_poster(self):
        if not hasattr(self, "image_retries"):
            self.image_retries = 3
        if self.image_retries > 0:
            self.image_retries -= 1
            from PySide6.QtCore import QTimer
            QTimer.singleShot(1000, self.load_poster)


class SeriesFolderCard(QFrame):
    def __init__(self, series_name, count, on_click, media_type="movie"):
        super().__init__()
        self.series_name = series_name
        self.count = count
        self.on_click = on_click
        self.media_type = media_type
        self.setObjectName("seriesFolder")
        self.setFixedSize(160, 280)
        self.setCursor(Qt.PointingHandCursor)

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setAlignment(Qt.AlignTop)

        self.poster_container = QWidget()
        self.poster_container.setFixedSize(160, 240)
        poster_layout = QVBoxLayout(self.poster_container)
        poster_layout.setContentsMargins(0, 0, 0, 0)

        self.poster_label = RoundedImage()
        self.poster_label.setFixedSize(160, 240)
        self.poster_label.setStyleSheet("background-color: #1A1C23; border-radius: 12px;")
        poster_layout.addWidget(self.poster_label)

        self.overlay = QWidget(self.poster_container)
        self.overlay.setFixedSize(160, 240)
        self.overlay.setStyleSheet("background-color: rgba(0,0,0,0.75); border-radius: 12px;")
        overlay_layout = QVBoxLayout(self.overlay)
        overlay_layout.setContentsMargins(10, 10, 10, 10)

        title_label = QLabel(series_name)
        title_label.setWordWrap(True)
        title_label.setAlignment(Qt.AlignCenter)
        title_label.setStyleSheet("font-weight: bold; font-size: 14px; color: #E2E8F0; border: none; background: transparent;")

        count_label = QLabel(f"{self.count} items" if self.media_type == "tv" else f"{self.count} movies")
        count_label.setAlignment(Qt.AlignCenter)
        from ui.theme_manager import ThemeManager
        primary = ThemeManager.get_color("primary")
        rgba_base = ThemeManager.THEMES[ThemeManager.get_current_theme_name()]["rgba_base"]

        count_label.setStyleSheet(f"color: {primary}; font-weight: bold; font-size: 13px; border: none; background: transparent;")

        open_btn = QPushButton("View Collection")
        open_btn.setStyleSheet(f"""
            QPushButton {{ background-color: transparent; color: {primary}; border: 1.5px solid {primary}; border-radius: 6px; padding: 8px 10px; font-weight: bold; font-size: 13px; }}
            QPushButton:hover {{ background-color: rgba({rgba_base}, 0.1); }}
        """)
        open_btn.clicked.connect(lambda: on_click(series_name))

        overlay_layout.addStretch()
        overlay_layout.addWidget(title_label)
        overlay_layout.addWidget(count_label)
        overlay_layout.addSpacing(15)
        overlay_layout.addWidget(open_btn)
        overlay_layout.addStretch()

        # Hover highlight overlay (hidden by default)
        self.hover_overlay = QWidget(self.poster_container)
        self.hover_overlay.setFixedSize(160, 240)
        self.hover_overlay.setStyleSheet("""
            QWidget {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(0,0,0,0.6), stop:0.25 rgba(0,0,0,0),
                    stop:0.75 rgba(0,0,0,0), stop:1 rgba(0,0,0,0.6));
                border-radius: 12px;
            }
        """)
        self.hover_overlay.hide()
        self.hover_overlay.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hover_overlay.raise_()

        layout.addWidget(self.poster_container)
        self.setLayout(layout)

        self.load_poster()

    def enterEvent(self, event):
        self.hover_overlay.show()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hover_overlay.hide()
        super().leaveEvent(event)

    def load_poster(self):
        class Signals(QObject):
            url_ready = Signal(str)

        self.signals = Signals()
        self.signals.url_ready.connect(self._on_poster_url_ready)

        class LookupWorker(QRunnable):
            def __init__(self, series, media_type, signals):
                super().__init__()
                self.series = series
                self.media_type = media_type
                self.signals = signals

            def run(self):
                import tmdb_api
                url = tmdb_api.get_collection_poster(self.series, self.media_type) or ""
                try:
                    self.signals.url_ready.emit(url)
                except RuntimeError:
                    pass

        self._lookup_worker = LookupWorker(self.series_name, self.media_type, self.signals)
        QThreadPool.globalInstance().start(self._lookup_worker)

    def _on_poster_url_ready(self, url: str):
        if not url:
            return
        dpr = self.devicePixelRatioF()
        target_w = int(160 * dpr)
        target_h = int(240 * dpr)
        self._resolved_cache_info = (url, target_w, target_h, dpr)
        cached = get_cached_pixmap(url, target_w, target_h)
        if cached is not None:
            self.poster_label.setPixmap(cached)
            return
        loader = ImageLoader(url, target_size=(target_w, target_h))
        loader.signals.finished_img.connect(self.on_image_loaded)
        get_image_pool().start(loader)

    def on_image_loaded(self, img):
        if img and not img.isNull():
            info = getattr(self, "_resolved_cache_info", None)
            dpr = info[3] if info else self.devicePixelRatioF()
            pixmap = QPixmap.fromImage(img)
            pixmap.setDevicePixelRatio(dpr)
            if info:
                put_cached_pixmap(info[0], info[1], info[2], pixmap)
            self.poster_label.setPixmap(pixmap)
