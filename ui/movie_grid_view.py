"""Virtualized QListView + Delegate for rendering large movie and collection grids."""

from datetime import datetime
import shiboken6
from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QModelIndex,
    QObject,
    QRect,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListView,
    QPushButton,
    QStackedWidget,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from ui.movie_card import (
    ImageLoader,
    get_cached_pixmap,
    get_image_pool,
    get_tv_badge_pixmap,
    normalize_image_url,
    put_cached_pixmap,
)
from ui.theme_manager import ThemeManager

CARD_WIDTH = 160
CARD_HEIGHT = 280
POSTER_HEIGHT = 240

_COLLECTION_POSTER_CACHE: dict[tuple[str, str], str | None] = {}


def _format_movie_info(movie_data: dict) -> str:
    cached = movie_data.get("_formatted_info")
    if cached is not None:
        return cached

    rating = movie_data.get("vote_average", "N/A")
    raw_date = movie_data.get("release_date", "") or ""
    if len(raw_date) >= 10:
        try:
            date_str = datetime.strptime(raw_date[:10], "%Y-%m-%d").strftime("%b %d, %Y")
        except Exception:
            date_str = raw_date[:4]
    else:
        date_str = raw_date[:4] if raw_date else ""

    info_text = f"⭐ {rating}   {date_str}"
    movie_data["_formatted_info"] = info_text
    return info_text


class _FolderPosterSignals(QObject):
    finished = Signal(object, object)  # (series_name, media_type), poster_url


class _FolderPosterWorker(QRunnable):
    def __init__(self, series_name: str, media_type: str):
        super().__init__()
        self.series_name = series_name
        self.media_type = media_type
        self.signals = _FolderPosterSignals()

    def run(self):
        import tmdb_api

        try:
            url = tmdb_api.get_collection_poster(self.series_name, self.media_type)
        except Exception:
            url = None
        try:
            self.signals.finished.emit((self.series_name, self.media_type), url)
        except RuntimeError:
            pass


class CardListModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[dict] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        row = index.row()
        if 0 <= row < len(self._items) and role == Qt.UserRole:
            return self._items[row]
        return None

    def set_items(self, items: list[dict]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def append_items(self, items: list[dict]) -> None:
        if not items:
            return
        start = len(self._items)
        end = start + len(items) - 1
        self.beginInsertRows(QModelIndex(), start, end)
        self._items.extend(items)
        self.endInsertRows()

    def clear(self) -> None:
        if not self._items:
            return
        self.beginResetModel()
        self._items.clear()
        self.endResetModel()

    def item_at(self, row: int) -> dict | None:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def notify_row(self, row: int) -> None:
        if 0 <= row < len(self._items):
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx, [Qt.UserRole])

    def notify_all(self) -> None:
        if self._items:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._items) - 1, 0), [Qt.UserRole])


class CardItemDelegate(QStyledItemDelegate):
    def __init__(self, view: "VirtualizedCardGrid"):
        super().__init__(view)
        self._view = view

    def sizeHint(self, option, index) -> QSize:
        return QSize(CARD_WIDTH, CARD_HEIGHT)

    def paint(self, painter: QPainter, option, index) -> None:
        item = index.data(Qt.UserRole)
        if not item:
            return

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)

        rect = option.rect
        card_x = rect.x() + max(0, (rect.width() - CARD_WIDTH) // 2)
        poster_rect = QRect(card_x, rect.y(), CARD_WIDTH, POSTER_HEIGHT)
        is_hovered = self._view._hover_row == index.row()

        theme_name = ThemeManager.get_current_theme_name()
        theme = ThemeManager.THEMES[theme_name]
        primary = theme["primary"]
        rgba_parts = [int(x.strip()) for x in theme["rgba_base"].split(",")]

        if item.get("kind") == "folder":
            self._paint_folder(painter, poster_rect, index.row(), item, is_hovered, primary, rgba_parts)
        else:
            card_rect = QRect(card_x, rect.y(), CARD_WIDTH, CARD_HEIGHT)
            self._paint_movie(painter, card_rect, poster_rect, index.row(), item["data"], is_hovered, primary, rgba_parts)

        painter.restore()

    def _draw_poster_background(self, painter: QPainter, poster_rect: QRect, url: str | None, row: int) -> None:
        clip = QPainterPath()
        clip.addRoundedRect(poster_rect.x(), poster_rect.y(), poster_rect.width(), poster_rect.height(), 12, 12)
        painter.setClipPath(clip)
        painter.fillRect(poster_rect, QColor("#1A1C23"))

        if url:
            dpr = self._view.devicePixelRatioF()
            target_w = int(CARD_WIDTH * dpr)
            target_h = int(POSTER_HEIGHT * dpr)
            pix = get_cached_pixmap(url, target_w, target_h)
            if pix is not None:
                painter.drawPixmap(poster_rect, pix)
            else:
                self._view._request_image(url, row, target_w, target_h)

    def _paint_movie(
        self,
        painter: QPainter,
        rect: QRect,
        poster_rect: QRect,
        row: int,
        movie_data: dict,
        is_hovered: bool,
        primary: str,
        rgba_parts: list[int],
    ) -> None:
        painter.save()
        self._draw_poster_background(painter, poster_rect, movie_data.get("poster_path"), row)

        if movie_data.get("media_type") == "tv":
            badge = get_tv_badge_pixmap()
            if not badge.isNull():
                bx = poster_rect.x() + 8 + (24 - 14) // 2
                by = poster_rect.y() + 8 + (24 - 14) // 2
                painter.drawPixmap(bx, by, 14, 14, badge)

        if is_hovered:
            grad = QLinearGradient(poster_rect.x(), poster_rect.y(), poster_rect.x(), poster_rect.bottom())
            grad.setColorAt(0.0, QColor(0, 0, 0, 153))
            grad.setColorAt(0.25, QColor(0, 0, 0, 0))
            grad.setColorAt(0.75, QColor(0, 0, 0, 0))
            grad.setColorAt(1.0, QColor(0, 0, 0, 153))
            painter.fillRect(poster_rect, grad)

            import tmdb_api
            if tmdb_api.is_account_connected():
                status = movie_data.get("status")
                later_rect = QRect(poster_rect.x() + 120, poster_rect.y() + 160, 32, 32)
                watched_rect = QRect(poster_rect.x() + 120, poster_rect.y() + 200, 32, 32)

                self._paint_action_circle(
                    painter,
                    later_rect,
                    "+",
                    active=(status == "watch_later"),
                    btn_hovered=(self._view._hover_btn == "later"),
                    primary=primary,
                    rgba_parts=rgba_parts,
                    font_size=20,
                    y_offset=-1,
                )
                self._paint_action_circle(
                    painter,
                    watched_rect,
                    "✓",
                    active=(status == "watched"),
                    btn_hovered=(self._view._hover_btn == "watched"),
                    primary=primary,
                    rgba_parts=rgba_parts,
                    font_size=16,
                    y_offset=0,
                )

        painter.restore()

        # Title
        title_font = QFont(self._view.font())
        title_font.setPixelSize(14)
        painter.setFont(title_font)
        painter.setPen(QColor("#FFFFFF"))
        title = movie_data.get("title", "Unknown") or "Unknown"
        title_elided = painter.fontMetrics().elidedText(title, Qt.ElideRight, CARD_WIDTH - 10)
        title_rect = QRect(rect.x(), rect.y() + POSTER_HEIGHT + 4, CARD_WIDTH, 20)
        painter.drawText(title_rect, Qt.AlignLeft | Qt.AlignVCenter, title_elided)

        # Info line
        info_rect = QRect(rect.x(), rect.y() + POSTER_HEIGHT + 24, CARD_WIDTH, 16)
        painter.drawText(info_rect, Qt.AlignLeft | Qt.AlignVCenter, _format_movie_info(movie_data))

    def _paint_action_circle(
        self,
        painter: QPainter,
        btn_rect: QRect,
        symbol: str,
        active: bool,
        btn_hovered: bool,
        primary: str,
        rgba_parts: list[int],
        font_size: int,
        y_offset: int,
    ) -> None:
        if active:
            alpha = 153 if btn_hovered else 102
            bg = QColor(rgba_parts[0], rgba_parts[1], rgba_parts[2], alpha)
            fg = QColor("#FFFFFF") if btn_hovered else QColor(primary)
        else:
            alpha = 51 if btn_hovered else 26
            bg = QColor(255, 255, 255, alpha)
            fg = QColor("#FFFFFF")

        painter.setPen(Qt.NoPen)
        painter.setBrush(bg)
        painter.drawEllipse(btn_rect)

        font = QFont(self._view.font())
        font.setPixelSize(font_size)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(fg)
        draw_rect = btn_rect.adjusted(0, y_offset, 0, y_offset)
        painter.drawText(draw_rect, Qt.AlignCenter, symbol)

    def _paint_folder(
        self,
        painter: QPainter,
        poster_rect: QRect,
        row: int,
        item: dict,
        is_hovered: bool,
        primary: str,
        rgba_parts: list[int],
    ) -> None:
        series_name = item["series_name"]
        media_type = item.get("media_type", "movie")
        count = item["count"]

        cache_key = (series_name, media_type)
        if cache_key in _COLLECTION_POSTER_CACHE:
            poster_url = _COLLECTION_POSTER_CACHE[cache_key]
        else:
            poster_url = None
            self._view._request_folder_poster(series_name, media_type, row)

        painter.save()
        self._draw_poster_background(painter, poster_rect, poster_url, row)

        # Dark card overlay
        painter.fillRect(poster_rect, QColor(0, 0, 0, 191))

        if is_hovered:
            grad = QLinearGradient(poster_rect.x(), poster_rect.y(), poster_rect.x(), poster_rect.bottom())
            grad.setColorAt(0.0, QColor(0, 0, 0, 153))
            grad.setColorAt(0.25, QColor(0, 0, 0, 0))
            grad.setColorAt(0.75, QColor(0, 0, 0, 0))
            grad.setColorAt(1.0, QColor(0, 0, 0, 153))
            painter.fillRect(poster_rect, grad)

        # Series title
        title_font = QFont(self._view.font())
        title_font.setPixelSize(14)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QColor("#E2E8F0"))
        title_rect = QRect(poster_rect.x() + 10, poster_rect.y() + 28, CARD_WIDTH - 20, 76)
        painter.drawText(title_rect, Qt.AlignHCenter | Qt.AlignBottom | Qt.TextWordWrap, series_name)

        # Count label
        count_font = QFont(self._view.font())
        count_font.setPixelSize(13)
        count_font.setBold(True)
        painter.setFont(count_font)
        painter.setPen(QColor(primary))
        count_text = f"{count} items" if media_type == "tv" else f"{count} movies"
        count_rect = QRect(poster_rect.x() + 10, poster_rect.y() + 110, CARD_WIDTH - 20, 22)
        painter.drawText(count_rect, Qt.AlignCenter, count_text)

        # View Collection button
        btn_rect = QRect(poster_rect.x() + 12, poster_rect.y() + 148, CARD_WIDTH - 24, 34)
        if is_hovered:
            painter.setBrush(QColor(rgba_parts[0], rgba_parts[1], rgba_parts[2], 26))
        else:
            painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(primary), 1.5))
        painter.drawRoundedRect(btn_rect, 6, 6)
        painter.setPen(QColor(primary))
        painter.drawText(btn_rect, Qt.AlignCenter, "View Collection")

        painter.restore()


class VirtualizedCardGrid(QListView):
    def __init__(self, on_status_change, on_movie_click, on_folder_click=None, parent=None):
        super().__init__(parent)
        self.on_status_change = on_status_change
        self.on_movie_click = on_movie_click
        self.on_folder_click = on_folder_click
        self._hover_row = -1
        self._hover_btn = None
        self._in_flight_urls: dict[str, set[int]] = {}
        self._in_flight_folders: dict[tuple[str, str], set[int]] = {}
        self._active_workers: set = set()
        self._pending_scroll_y: int | None = None

        self._model = CardListModel(self)
        self.setModel(self._model)
        self._delegate = CardItemDelegate(self)
        self.setItemDelegate(self._delegate)

        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setWrapping(True)
        self.setUniformItemSizes(True)
        self.setMovement(QListView.Static)
        self.setSpacing(0)
        self.setGridSize(QSize(CARD_WIDTH + 16, CARD_HEIGHT + 18))
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setFocusPolicy(Qt.NoFocus)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QListView.NoFrame)
        self.setStyleSheet("QListView { background: transparent; border: none; outline: none; }")
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

    def _apply_pending_scroll(self, finalize: bool = False) -> None:
        if not shiboken6.isValid(self) or self._pending_scroll_y is None:
            return
        sb = self.verticalScrollBar()
        target = self._pending_scroll_y
        if sb.maximum() > 0:
            sb.setValue(min(target, sb.maximum()))
            if sb.maximum() >= target:
                self._pending_scroll_y = None
                return
        if finalize:
            self._pending_scroll_y = None

    def _sync_item_statuses(self, items: list[dict]) -> None:
        status_by_key = {}
        for item in items:
            if item.get("kind") == "movie":
                m = item["data"]
                status_by_key[(m.get("media_type", "movie"), m.get("id"))] = m.get("status")
        for item in self._model._items:
            if item.get("kind") == "movie":
                m = item["data"]
                key = (m.get("media_type", "movie"), m.get("id"))
                if key in status_by_key:
                    m["status"] = status_by_key[key]
        self._model.notify_all()
        self.viewport().update()

    def set_items(self, items: list[dict], scroll_y: int = 0) -> None:
        self._hover_row = -1
        self._hover_btn = None
        self._in_flight_urls.clear()
        self._in_flight_folders.clear()
        self._pending_scroll_y = max(0, int(scroll_y)) if scroll_y > 0 else None
        self._model.set_items(items)
        self._sync_grid_size()
        if self._pending_scroll_y is not None:
            self._apply_pending_scroll()
            QTimer.singleShot(0, lambda: self._apply_pending_scroll(finalize=True))

    def append_items(self, items: list[dict]) -> None:
        self._model.append_items(items)
        self._sync_grid_size()

    def clear_items(self) -> None:
        self._hover_row = -1
        self._hover_btn = None
        self._in_flight_urls.clear()
        self._in_flight_folders.clear()
        self._model.clear()

    def refresh_status(self, db_cache: dict) -> None:
        for item in self._model._items:
            if item.get("kind") == "movie":
                m = item["data"]
                m_type = m.get("media_type", "movie")
                m["status"] = db_cache.get(f"{m_type}_{m['id']}")
        self._model.notify_all()
        self.viewport().update()

    def _request_image(self, url: str, row: int, target_w: int, target_h: int) -> None:
        norm = normalize_image_url(url)
        if not norm:
            return
        rows = self._in_flight_urls.get(norm)
        if rows is not None:
            rows.add(row)
            return

        self._in_flight_urls[norm] = {row}
        loader = ImageLoader(norm, target_size=(target_w, target_h))
        self._active_workers.add(loader)
        loader.signals.finished_img.connect(
            lambda img, u=norm, w=target_w, h=target_h, ldr=loader: self._on_image_loaded(u, w, h, img, ldr)
        )
        get_image_pool().start(loader)

    def _on_image_loaded(self, url: str, target_w: int, target_h: int, img, loader) -> None:
        if not shiboken6.isValid(self) or not shiboken6.isValid(self._model):
            return
        self._active_workers.discard(loader)
        rows = self._in_flight_urls.pop(url, set())
        if img and not img.isNull():
            pix = QPixmap.fromImage(img)
            pix.setDevicePixelRatio(self.devicePixelRatioF())
            put_cached_pixmap(url, target_w, target_h, pix)
            for row in rows:
                self._model.notify_row(row)

    def _request_folder_poster(self, series_name: str, media_type: str, row: int) -> None:
        key = (series_name, media_type)
        if key in _COLLECTION_POSTER_CACHE:
            return
        rows = self._in_flight_folders.get(key)
        if rows is not None:
            rows.add(row)
            return

        self._in_flight_folders[key] = {row}
        worker = _FolderPosterWorker(series_name, media_type)
        self._active_workers.add(worker)
        worker.signals.finished.connect(
            lambda cache_key, url, w=worker: self._on_folder_poster_loaded(cache_key, url, w)
        )
        QThreadPool.globalInstance().start(worker)

    def _on_folder_poster_loaded(self, cache_key: tuple[str, str], url: str | None, worker) -> None:
        _COLLECTION_POSTER_CACHE[cache_key] = url
        if not shiboken6.isValid(self) or not shiboken6.isValid(self._model):
            return
        self._active_workers.discard(worker)
        rows = self._in_flight_folders.pop(cache_key, set())
        for row in rows:
            self._model.notify_row(row)

    def _sync_grid_size(self) -> None:
        w = self.viewport().width()
        if w <= 0:
            return
        min_gap = 10
        # Reserve 12px slack so Qt QListView IconMode never drops the final column onto the next row
        usable_w = max(CARD_WIDTH, w - 12)
        cols = max(1, (usable_w + min_gap) // (CARD_WIDTH + min_gap))
        cell_w = max(CARD_WIDTH + 4, usable_w // cols)
        new_size = QSize(cell_w, CARD_HEIGHT + 18)
        if self.gridSize() != new_size:
            self.setGridSize(new_size)
            self.doItemsLayout()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_grid_size()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_grid_size()
        self.verticalScrollBar().setSingleStep(20)

    def updateGeometries(self) -> None:
        super().updateGeometries()
        self.verticalScrollBar().setSingleStep(20)
        self._apply_pending_scroll()

    def wheelEvent(self, event) -> None:
        self._pending_scroll_y = None
        bar = self.verticalScrollBar()
        pixel_y = event.pixelDelta().y()
        angle_y = event.angleDelta().y()
        if pixel_y:
            bar.setValue(bar.value() - pixel_y)
            event.accept()
            return
        if angle_y:
            # Match standard QScrollArea vertical scroll speed (~60 px per 120-unit wheel notch)
            delta_px = round((angle_y / 120.0) * 60.0)
            bar.setValue(bar.value() - delta_px)
            event.accept()
            return
        super().wheelEvent(event)

    def _hit_test_button(self, item: dict, rect: QRect, pos) -> str | None:
        import tmdb_api
        if item.get("kind") != "movie" or not tmdb_api.is_account_connected():
            return None
        card_x = rect.x() + max(0, (rect.width() - CARD_WIDTH) // 2)
        later_rect = QRect(card_x + 120, rect.y() + 160, 32, 32)
        if later_rect.contains(pos):
            return "later"
        watched_rect = QRect(card_x + 120, rect.y() + 200, 32, 32)
        if watched_rect.contains(pos):
            return "watched"
        return None

    def mouseMoveEvent(self, event) -> None:
        pos = event.pos()
        idx = self.indexAt(pos)
        new_row = idx.row() if idx.isValid() else -1
        new_btn = None
        if new_row != -1:
            item = self._model.item_at(new_row)
            if item is not None:
                new_btn = self._hit_test_button(item, self.visualRect(idx), pos)

        if new_row != self._hover_row or new_btn != self._hover_btn:
            old_row = self._hover_row
            self._hover_row = new_row
            self._hover_btn = new_btn
            if old_row != -1:
                self._model.notify_row(old_row)
            if new_row != -1:
                self._model.notify_row(new_row)
            self.viewport().setCursor(Qt.PointingHandCursor if new_row != -1 else Qt.ArrowCursor)

        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_row != -1:
            old_row = self._hover_row
            self._hover_row = -1
            self._hover_btn = None
            self._model.notify_row(old_row)
            self.viewport().setCursor(Qt.ArrowCursor)
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            pos = event.pos()
            idx = self.indexAt(pos)
            if idx.isValid():
                item = self._model.item_at(idx.row())
                if item is not None:
                    if item.get("kind") == "folder":
                        if self.on_folder_click:
                            self.on_folder_click(item["series_name"])
                    else:
                        movie_data = item["data"]
                        btn = self._hit_test_button(item, self.visualRect(idx), pos)
                        if btn in ("later", "watched"):
                            target_status = "watch_later" if btn == "later" else "watched"
                            current_status = movie_data.get("status")
                            new_status = "remove" if current_status == target_status else target_status
                            movie_data["status"] = None if new_status == "remove" else new_status
                            self._model.notify_row(idx.row())
                            if self.on_status_change:
                                self.on_status_change(movie_data, new_status)
                        elif self.on_movie_click:
                            self.on_movie_click(movie_data)
        super().mouseReleaseEvent(event)


class LibraryListPage:
    """Shared controller mixin for CollectionPage and WishlistPage."""

    @staticmethod
    def build_items(movies: list[dict], filter_type: str, current_series: str | None) -> tuple[list[dict] | None, bool]:
        """Group library rows into folders/movies; returns (items, reset_series)."""
        series_groups = {}
        standalone = []
        for m in movies:
            s_name = m.get("series_name")
            if s_name:
                series_groups.setdefault(s_name, []).append(m)
            else:
                standalone.append(m)

        items = []
        if current_series:
            series_movies = series_groups.get(current_series, [])
            if not series_movies:
                return None, True
            for m in series_movies:
                items.append({"kind": "movie", "data": m})
        else:
            for s_name, s_movies in series_groups.items():
                items.append({
                    "kind": "folder",
                    "series_name": s_name,
                    "count": len(s_movies),
                    "media_type": filter_type,
                })
            for m in standalone:
                items.append({"kind": "movie", "data": m})
        return items, False


class _LibrarySignals(QObject):
    loaded = Signal(int, list)    # gen, movies
    enriched = Signal(int, bool)  # gen, changed


class _LibraryLoadWorker(QRunnable):
    def __init__(self, gen: int, list_status: str, force_refresh: bool):
        super().__init__()
        self.gen = gen
        self.list_status = list_status
        self.force_refresh = force_refresh
        self.signals = _LibrarySignals()

    def run(self):
        import tmdb_api

        try:
            items = tmdb_api.get_account_movies_summary(self.list_status, refresh=self.force_refresh)
        except Exception as exc:
            print(f"LibraryLoadWorker ({self.list_status}) error: {exc}")
            items = []
        try:
            self.signals.loaded.emit(self.gen, items)
        except RuntimeError:
            pass


class _SeriesEnrichWorker(QRunnable):
    def __init__(self, gen: int, movies: list[dict]):
        super().__init__()
        self.gen = gen
        self.movies = movies
        self.signals = _LibrarySignals()

    def run(self):
        import tmdb_api

        try:
            changed = tmdb_api.enrich_series_names(self.movies)
        except Exception:
            changed = False
        try:
            self.signals.enriched.emit(self.gen, changed)
        except RuntimeError:
            pass


class BaseLibraryPage(QWidget):
    """Async TMDB-backed library view shared by CollectionPage and WishlistPage."""

    def __init__(
        self,
        list_status: str,
        default_title: str,
        series_prefix: str,
        noun: str,
        empty_verb: str,
        change_status_callback,
        on_movie_click_callback,
    ):
        super().__init__()
        self.list_status = list_status
        self.default_title = default_title
        self.series_prefix = series_prefix
        self.noun = noun
        self.empty_verb = empty_verb
        self.change_status = change_status_callback
        self.on_movie_click = on_movie_click_callback
        self.current_series = None
        self._load_gen = 0
        self._cached_movies: list[dict] = []
        self._workers: set = set()
        self._scroll_positions: dict[tuple[str, str | None], int] = {}
        self._active_view_key: tuple[str, str | None] = ("movie", None)
        self._rendered_sig = None

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)

        self.back_btn = QPushButton("←")
        self.back_btn.setFixedSize(40, 40)
        primary = ThemeManager.get_color("primary")
        self.back_btn.setStyleSheet(f"""
            QPushButton {{ background-color: transparent; color: white; font-weight: bold; font-size: 28px; border: none; }}
            QPushButton:hover {{ color: {primary}; }}
        """)
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.clicked.connect(lambda: self.set_series_view(None))
        self.back_btn.hide()

        from ui.components import SegmentedToggle, create_page_header
        self.type_toggle = SegmentedToggle("Movies", "TV Series")
        self.type_toggle.toggled.connect(lambda _: self.set_series_view(None))

        header_layout, self.title_label = create_page_header(
            self.default_title, left_widget=self.back_btn, right_widget=self.type_toggle
        )
        self.layout.addLayout(header_layout)

        self.empty_label = QLabel("")
        self.empty_label.setStyleSheet("color: #A0AEC0; font-size: 16px; font-weight: 500; margin: 20px; background: transparent;")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setWordWrap(True)

        self.grid_view = VirtualizedCardGrid(
            self.change_status,
            self.on_movie_click,
            on_folder_click=self.set_series_view,
        )

        self.body_stack = QStackedWidget()
        self.body_stack.addWidget(self.empty_label)
        self.body_stack.addWidget(self.grid_view)
        self.body_stack.setCurrentIndex(1)
        self.layout.addWidget(self.body_stack, 1)

    def _current_filter_type(self) -> str:
        return "movie" if self.type_toggle.current == "Movies" else "tv"

    def _save_active_scroll(self) -> None:
        if self.body_stack.currentIndex() == 1 and self.grid_view.model().rowCount() > 0:
            self._scroll_positions[self._active_view_key] = self.grid_view.verticalScrollBar().value()

    @staticmethod
    def _items_signature(items: list[dict]) -> tuple:
        sig = []
        for item in items:
            kind = item.get("kind")
            if kind == "folder":
                sig.append((kind, item.get("media_type", "movie"), item.get("series_name"), item.get("count")))
            else:
                m = item["data"]
                sig.append((kind, m.get("media_type", "movie"), m.get("id")))
        return tuple(sig)

    def set_series_view(self, series_name):
        self._save_active_scroll()
        prev_series = self.current_series
        self.current_series = series_name
        # Reset closed folder scroll so opening a different collection later starts cleanly at top,
        # while the overview scroll under (filter_type, None) remains preserved.
        if series_name is None and prev_series is not None:
            self._scroll_positions.pop((self._active_view_key[0], prev_series), None)
        self.back_btn.setVisible(series_name is not None)
        if series_name:
            self.title_label.setText(f"{self.series_prefix}: {series_name}")
        else:
            self.title_label.setText(self.default_title)
        self.load_lists()

    def _show_disconnected_state(self, session_expired: bool) -> None:
        self._cached_movies = []
        self._scroll_positions.clear()
        self._rendered_sig = None
        self.grid_view.clear_items()
        if session_expired:
            self.empty_label.setText(
                f"Your TMDB session expired — reconnect your account in Settings to sync your {self.noun.lower()}."
            )
        else:
            self.empty_label.setText(
                f"Connect your TMDB / Google account in Settings to sync your {self.noun.lower()}."
            )
        self.body_stack.setCurrentIndex(0)

    def load_lists(self, media_type=None, force_refresh: bool = False):
        import tmdb_api

        if media_type:
            target = "Movies" if media_type == "movie" else "TV Series"
            self.type_toggle.blockSignals(True)
            self.type_toggle.set_current(target)
            self.type_toggle.blockSignals(False)

        self._load_gen += 1
        gen = self._load_gen

        if not tmdb_api.is_account_connected():
            self._show_disconnected_state(tmdb_api.is_session_expired())
            return

        # Fast-path if account cache is already populated in RAM and no refresh requested
        if not force_refresh and tmdb_api._account_items is not None:
            self._on_items_loaded(gen, tmdb_api.get_account_movies_summary(self.list_status), None)
            return

        if not self._cached_movies:
            self.empty_label.setText(f"Syncing {self.noun.lower()} from TMDB...")
            self.body_stack.setCurrentIndex(0)

        worker = _LibraryLoadWorker(gen, self.list_status, force_refresh)
        self._workers.add(worker)
        worker.signals.loaded.connect(lambda g, items, w=worker: self._on_items_loaded(g, items, w))
        QThreadPool.globalInstance().start(worker)

    def _on_items_loaded(self, gen: int, all_movies: list[dict], worker):
        import tmdb_api
        if worker is not None:
            self._workers.discard(worker)
        if not shiboken6.isValid(self) or gen != self._load_gen:
            return

        if not tmdb_api.is_account_connected():
            self._show_disconnected_state(tmdb_api.is_session_expired())
            return

        self._cached_movies = list(all_movies)
        self._render_movies(gen, all_movies, trigger_enrich=True)

    def _render_movies(self, gen: int, all_movies: list[dict], trigger_enrich: bool):
        filter_type = self._current_filter_type()
        movies = [m for m in all_movies if m.get("media_type", "movie") == filter_type]

        if not movies:
            self._rendered_sig = None
            self._active_view_key = (filter_type, self.current_series)
            self.grid_view.clear_items()
            media_text = "movies" if filter_type == "movie" else "TV series"
            self.empty_label.setText(f"Your {self.noun.lower()} is empty. {self.empty_verb.format(media=media_text)}")
            self.body_stack.setCurrentIndex(0)
            return

        view_key = (filter_type, self.current_series)
        if self._active_view_key == view_key:
            self._save_active_scroll()

        self.body_stack.setCurrentIndex(1)
        items, reset_series = LibraryListPage.build_items(movies, filter_type, self.current_series)
        if reset_series:
            self.set_series_view(None)
            return

        sig = self._items_signature(items)
        if self._active_view_key == view_key and self._rendered_sig == sig:
            self.grid_view._sync_item_statuses(items)
        else:
            saved_scroll = self._scroll_positions.get(view_key, 0)
            self.grid_view.set_items(items, scroll_y=saved_scroll)
            self._active_view_key = view_key
            self._rendered_sig = sig

        if trigger_enrich and filter_type == "movie":
            import tmdb_api
            needs_enrich = any(("movie", m["id"]) not in tmdb_api._series_cache for m in movies)
            if needs_enrich:
                ew = _SeriesEnrichWorker(gen, movies)
                self._workers.add(ew)
                ew.signals.enriched.connect(lambda g, changed, w=ew: self._on_series_enriched(g, changed, w))
                QThreadPool.globalInstance().start(ew)

    def _on_series_enriched(self, gen: int, changed: bool, worker):
        self._workers.discard(worker)
        if not shiboken6.isValid(self) or gen != self._load_gen or not changed:
            return
        self._render_movies(gen, self._cached_movies, trigger_enrich=False)

