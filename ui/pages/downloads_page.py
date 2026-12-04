import os
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QScrollArea, QFrame, QProgressBar, QPushButton,
    QSizePolicy, QStackedWidget
)
from PySide6.QtCore import Qt, QSize, QThreadPool
from PySide6.QtGui import QPixmap, QIcon, QImage

from download_manager import DownloadManager
from ui.movie_card import ImageLoader, get_cached_pixmap, put_cached_pixmap, get_image_pool

class CircularProgressPoster(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(80, 120)
        self.progress = 0
        self.status = "Initializing..."
        self.pixmap = None
        self.check_icon = QIcon("assets/icons/check_circle.svg")
        
    def setPixmap(self, pixmap):
        self.pixmap = pixmap
        self.update()
        
    def setProgress(self, progress, status):
        self.progress = progress
        self.status = status
        self.update()
        
    def paintEvent(self, event):
        from PySide6.QtGui import QPainter, QPainterPath, QColor, QPen, QBrush
        from PySide6.QtCore import QRectF, Qt
        
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        
        path = QPainterPath()
        path.addRoundedRect(0, 0, self.width(), self.height(), 8, 8)
        painter.setClipPath(path)
        
        if self.pixmap:
            painter.drawPixmap(self.rect(), self.pixmap)
        else:
            painter.fillRect(self.rect(), QColor("#222"))
            
        if self.status == "Completed":
            # Just draw the check icon slightly overlaid
            icon_pixmap = self.check_icon.pixmap(32, 32)
            # Center it
            x = (self.width() - 32) // 2
            y = (self.height() - 32) // 2
            painter.fillRect(self.rect(), QColor(0, 0, 0, 100))
            painter.drawPixmap(x, y, icon_pixmap)
        else:
            painter.fillRect(self.rect(), QColor(0, 0, 0, 150))
            
            if self.status.startswith("Error"):
                color = QColor("#ff4444")
            elif self.status == "Paused":
                color = QColor("#ff9800")
            else:
                from ui.theme_manager import ThemeManager
                color = QColor(ThemeManager.get_color("primary"))
                
            ring_rect = QRectF(20, 40, 40, 40)
            
            pen_track = QPen(QColor(255, 255, 255, 30), 4)
            pen_track.setCapStyle(Qt.RoundCap)
            painter.setPen(pen_track)
            painter.drawArc(ring_rect, 0, 360 * 16)
            
            pen_prog = QPen(color, 4)
            pen_prog.setCapStyle(Qt.RoundCap)
            painter.setPen(pen_prog)
            
            span_angle = int((self.progress / 100.0) * 360 * 16)
            painter.drawArc(ring_rect, 90 * 16, -span_angle)
            
        painter.end()


class DownloadItemWidget(QFrame):
    def __init__(self, tmdb_id, movie_data, parent=None):
        super().__init__(parent)
        self.tmdb_id = tmdb_id
        self.movie_data = movie_data
        
        self.setObjectName("DownloadItem")
        self.setStyleSheet("""
            QFrame#DownloadItem {
                background-color: rgba(255, 255, 255, 0.03);
                border: 1px solid rgba(255, 255, 255, 0.05);
                border-radius: 12px;
            }
            QFrame#DownloadItem:hover {
                background-color: rgba(255, 255, 255, 0.05);
                border: 1px solid rgba(255, 255, 255, 0.1);
            }
        """)
        
        self.init_ui()
        self.load_poster()
        
    def init_ui(self):
        self.setFixedHeight(150)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setAlignment(Qt.AlignTop)
        layout.setSpacing(20)
        
        # Poster
        self.poster_label = CircularProgressPoster()
        layout.addWidget(self.poster_label, alignment=Qt.AlignTop)
        
        # Details Layout
        details_layout = QVBoxLayout()
        details_layout.setSpacing(8)
        
        # Title & Meta Header
        header_layout = QHBoxLayout()
        header_layout.setSpacing(10)
        
        title = self.movie_data.get("title", "Unknown Title")
        self.title_label = QLabel(title)
        self.title_label.setStyleSheet("color: white; font-size: 20px; font-weight: bold;")
        header_layout.addWidget(self.title_label)
        
        self.meta_badge = QLabel("")
        self.meta_badge.setStyleSheet("""
            background-color: rgba(255, 255, 255, 0.05);
            color: #ccc;
            font-size: 12px;
            font-weight: bold;
            padding: 4px 10px;
            border-radius: 12px;
        """)
        self.meta_badge.hide()
        header_layout.addWidget(self.meta_badge)
        header_layout.addStretch()
        
        details_layout.addLayout(header_layout)
        
        # Status Label
        self.status_label = QLabel("Initializing...")
        self.status_label.setStyleSheet("color: #aaa; font-size: 14px;")
        self.status_label.setWordWrap(True)
        details_layout.addWidget(self.status_label)
        
        details_layout.addStretch()
        layout.addLayout(details_layout)
        
        # Actions
        actions_layout = QVBoxLayout()
        actions_layout.addStretch()
        
        actions_inner_layout = QHBoxLayout()
        actions_inner_layout.setSpacing(12)
        
        self.action_btn = QPushButton()
        self.action_btn.setFixedSize(40, 40)
        self.action_btn.setCursor(Qt.PointingHandCursor)
        self.action_btn.setIconSize(QSize(22, 22))
        self.action_btn.setToolTip("Pause")
        self.action_btn.setIcon(QIcon("assets/icons/pause.svg"))
        self.action_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                border: none;
                border-radius: 20px;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.1);
            }
        """)
        actions_inner_layout.addWidget(self.action_btn)
        
        self.delete_btn = QPushButton()
        self.delete_btn.setFixedSize(40, 40)
        self.delete_btn.setCursor(Qt.PointingHandCursor)
        self.delete_btn.setIconSize(QSize(22, 22))
        self.delete_btn.setToolTip("Delete")
        self.delete_btn.setIcon(QIcon("assets/icons/trash.svg"))
        self.delete_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                border: none;
                border-radius: 20px;
            }
            QPushButton:hover {
                background-color: rgba(255, 68, 68, 0.1);
            }
        """)
        actions_inner_layout.addWidget(self.delete_btn)
        
        actions_layout.addLayout(actions_inner_layout)
        actions_layout.addStretch()
        
        layout.addLayout(actions_layout)
        
        self.action_btn.clicked.connect(self.toggle_pause)
        self.delete_btn.clicked.connect(self.delete_item)

    def delete_item(self):
        manager = DownloadManager()
        manager.remove_download(self.tmdb_id)

    def toggle_pause(self):
        manager = DownloadManager()
        if self.action_btn.toolTip() == "Pause":
            manager.pause_download(self.tmdb_id)
        elif self.action_btn.toolTip() == "Resume":
            manager.resume_download(self.tmdb_id)

    def update_progress(self, dl_info):
        percent = int(dl_info.get("percent", 0))
        self.poster_label.setProgress(percent, dl_info.get("status", "Downloading..."))
        
        # Format speed
        speed = dl_info.get("speed", 0)
        if isinstance(speed, str):
            speed = 0
            
        if speed and speed > 1024 * 1024:
            speed_str = f"{speed / (1024 * 1024):.1f} MB/s"
        elif speed and speed > 1024:
            speed_str = f"{speed / 1024:.1f} KB/s"
        else:
            speed_str = f"{speed} B/s" if speed else ""
            
        eta = dl_info.get("eta", 0)
        if eta:
            import datetime
            eta_str = f"ETA: {datetime.timedelta(seconds=int(eta))}"
        else:
            eta_str = ""
        
        total_bytes = dl_info.get("total_bytes", 0)
        if isinstance(total_bytes, str):
            try:
                total_bytes = float(total_bytes)
            except:
                total_bytes = 0
                
        size_str = ""
        if total_bytes and total_bytes > 1024 * 1024 * 1024:
            size_str = f"{total_bytes / (1024 * 1024 * 1024):.1f} GB"
        elif total_bytes and total_bytes > 1024 * 1024:
            size_str = f"{total_bytes / (1024 * 1024):.1f} MB"

        meta_parts = []
        if size_str:
            meta_parts.append(size_str)
        if speed_str:
            meta_parts.append(speed_str)
        if eta_str:
            meta_parts.append(eta_str)
        
        if meta_parts:
            self.meta_badge.setText("  •  ".join(meta_parts))
            self.meta_badge.show()
        else:
            self.meta_badge.hide()

    def load_poster(self):
        url = self.movie_data.get("poster_path")
        if not url:
            return

        dpr = self.devicePixelRatioF()
        target_w = int(80 * dpr)
        target_h = int(120 * dpr)
        self._poster_cache_info = (url, target_w, target_h)
        cached_pix = get_cached_pixmap(url, target_w, target_h)
        if cached_pix is not None:
            self.poster_label.setPixmap(cached_pix)
            return
        loader = ImageLoader(url, target_size=(target_w, target_h))
        loader.signals.finished_img.connect(self._apply_image)
        get_image_pool().start(loader)

    def _apply_image(self, img):
        if not img: return
        from PySide6.QtGui import QPixmap
        dpr = self.devicePixelRatioF()
        pixmap = QPixmap.fromImage(img)
        pixmap.setDevicePixelRatio(dpr)
        info = getattr(self, "_poster_cache_info", None)
        if info:
            put_cached_pixmap(info[0], info[1], info[2], pixmap)
        self.poster_label.setPixmap(pixmap)

    def on_image_loaded(self, image_data):
        self._apply_image(image_data)
            
    def update_status(self, status):
        self.status_label.setText(status)
        self.poster_label.setProgress(self.poster_label.progress, status)
        
        if status == "Completed":
            self.meta_badge.hide()
            self.action_btn.setIcon(QIcon("assets/icons/folder.svg"))
            self.action_btn.setToolTip("Open Folder")
            try:
                self.action_btn.clicked.disconnect()
            except Exception:
                pass
            self.action_btn.clicked.connect(self.open_folder)
            from ui.theme_manager import ThemeManager
            rgba_base = ThemeManager.get_color("rgba_base")
            self.action_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: transparent;
                    border: none;
                    border-radius: 20px;
                }}
                QPushButton:hover {{
                    background-color: rgba({rgba_base}, 0.2);
                }}
            """)
        elif status == "Paused":
            self.action_btn.setIcon(QIcon("assets/icons/play.svg"))
            self.action_btn.setToolTip("Resume")
        elif status == "Downloading...":
            self.action_btn.setIcon(QIcon("assets/icons/pause.svg"))
            self.action_btn.setToolTip("Pause")
            
    def open_folder(self):
        import platform
        import subprocess
        
        manager = DownloadManager()
        path = manager.download_path
        if platform.system() == "Windows":
            os.startfile(path)
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])

class DownloadsPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.manager = DownloadManager()
        self.items = {} # tmdb_id -> DownloadItemWidget
        self.init_ui()
        self.connect_signals()
        
    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        
        # Header
        from ui.components import create_page_header
        header_layout, _ = create_page_header("Downloads")
        layout.addLayout(header_layout)
        
        # Scroll Area
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setStyleSheet("""
            QScrollArea {
                border: none;
                background: transparent;
            }
            QScrollBar:vertical {
                background: transparent;
                width: 10px;
                margin: 0px 0px 0px 0px;
            }
            QScrollBar::handle:vertical {
                background: rgba(255, 255, 255, 30);
                min-height: 20px;
                border-radius: 5px;
            }
            QScrollBar::handle:vertical:hover {
                background: rgba(255, 255, 255, 50);
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
                background: none;
            }
        """)
        
        self.scroll_content = QWidget()
        self.scroll_content.setStyleSheet("background: transparent;")
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(20, 10, 20, 20)
        self.scroll_layout.setSpacing(15)
        self.scroll_layout.setAlignment(Qt.AlignTop)
        
        self.empty_label = QLabel("No active or past downloads.")
        self.empty_label.setStyleSheet("color: #A0AEC0; font-size: 16px; font-weight: 500; margin: 20px; background: transparent;")
        self.empty_label.setAlignment(Qt.AlignCenter)

        self.scroll_area.setWidget(self.scroll_content)

        self.body_stack = QStackedWidget()
        self.body_stack.addWidget(self.empty_label)
        self.body_stack.addWidget(self.scroll_area)
        self.body_stack.setCurrentIndex(0)
        layout.addWidget(self.body_stack, 1)

        self.populate_existing_downloads()

    def populate_existing_downloads(self):
        for tmdb_id, dl_info in self.manager.active_downloads.items():
            self.on_download_started(tmdb_id, dl_info)
            self.on_progress_updated(tmdb_id, dl_info)
            self.on_status_updated(tmdb_id, dl_info.get("status", ""))
        
    def connect_signals(self):
        self.manager.download_started.connect(self.on_download_started)
        self.manager.progress_updated.connect(self.on_progress_updated)
        self.manager.status_updated.connect(self.on_status_updated)
        self.manager.download_removed.connect(self.on_download_removed)
        
    def on_download_started(self, tmdb_id, dl_info):
        self.body_stack.setCurrentIndex(1)
        if tmdb_id not in self.items:
            item = DownloadItemWidget(tmdb_id, dl_info.get("movie_data", {}))
            self.items[tmdb_id] = item
            self.scroll_layout.insertWidget(0, item) # Add to top
            
    def on_progress_updated(self, tmdb_id, dl_info):
        if tmdb_id in self.items:
            try:
                self.items[tmdb_id].update_progress(dl_info)
            except RuntimeError:
                del self.items[tmdb_id]
            
    def on_status_updated(self, tmdb_id, status):
        if tmdb_id in self.items:
            try:
                self.items[tmdb_id].update_status(status)
            except RuntimeError:
                del self.items[tmdb_id]

    def on_download_removed(self, tmdb_id):
        if tmdb_id in self.items:
            item = self.items.pop(tmdb_id)
            item.hide()
            item.deleteLater()
            if not self.items:
                self.body_stack.setCurrentIndex(0)
