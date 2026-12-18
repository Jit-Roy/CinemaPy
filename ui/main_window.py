from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QStackedWidget, QMessageBox
from PySide6.QtCore import Qt, QEvent, QRunnable, QThreadPool, Signal, QObject, QTimer
import sys
import tmdb_api

from ui.pages.discover_page import DiscoverPage
from ui.theme_manager import ThemeManager


class TabStack(QStackedWidget):
    def __init__(self, tab_index, parent=None):
        super().__init__(parent)
        self.tab_index = tab_index
        self.page_history = []
        self.forward_history = []
        self.is_text_search = False
        self.main_page = None
        self.detail_page = None
        self.grid_page = None
        self.person_page = None
        self.season_page = None


# ---------------------------------------------------------------------------
# Worker: sync Watchlist / Favorite status via TMDB POST API off GUI thread
# ---------------------------------------------------------------------------
class _StatusWorkerSignals(QObject):
    finished = Signal(object, str, bool, str)   # movie_data dict, new_status, success, error_msg


class _StatusWorker(QRunnable):
    def __init__(self, movie_data, new_status):
        super().__init__()
        self.movie_data = movie_data
        self.new_status = new_status
        self.signals = _StatusWorkerSignals()

    def run(self):
        try:
            tmdb_api.set_media_status(self.movie_data, self.new_status)
            success = True
            error_msg = ""
        except Exception as exc:
            success = False
            error_msg = str(exc)
        try:
            self.signals.finished.emit(self.movie_data, self.new_status, success, error_msg)
        except RuntimeError:
            pass


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        
        self.setWindowTitle("CinemaPy")
        self.setMinimumSize(1200, 800)
        
        import sys
        from PySide6.QtGui import QIcon
        from pathlib import Path
        basedir = Path(__file__).resolve().parent.parent
        abs_icon = str(basedir / "assets" / "icons" / "app_icon.ico")
        
        import sys
        if sys.platform != "win32":
            # Linux and macOS gracefully use the native icon (Mac doesn't show titlebar icons natively anyway)
            from PySide6.QtGui import QIcon
            from pathlib import Path
            basedir = Path(__file__).resolve().parent.parent
            abs_icon = str(basedir / "assets" / "icons" / "app_icon.ico")
            self.setWindowIcon(QIcon(abs_icon))
        
        self.all_detail_pages = []
        self.all_grid_pages = []

        self.central_widget = QWidget()
        self.setCentralWidget(self.central_widget)
        self.layout = QHBoxLayout(self.central_widget)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)

        self.setup_left_sidebar()

        self.center_area = QWidget()
        self.center_layout = QVBoxLayout(self.center_area)
        self.center_layout.setContentsMargins(30, 20, 30, 20)

        self.setup_top_nav()

        self.main_stack = QStackedWidget()
        self._current_main_index = 0
        self.main_stack.currentChanged.connect(self._on_tab_changed)
        self.tab_search_texts = {} 

        self.discover_page = DiscoverPage(self.change_status, self.show_movie_detail, self.show_person_detail, self.show_grid_view)
        self.movies_page = None
        self.tv_page = None
        self.collection_page = None
        self.wishlist_page = None
        self.analytics_page = None
        self.downloads_page = None
        self.settings_page = None

        self.current_media_type = "movie"

        # Create lightweight TabStacks; only Discover (index 0) is populated at startup.
        # Tabs 1..7 and sub-pages (detail/grid/person/season) are imported & created lazily.
        # Indices: 0: Discover, 1: Movies, 2: TV, 3: Collection, 4: Wishlist, 5: Analytics, 6: Downloads, 7: Settings
        self.tab_stacks = {}
        for idx in range(8):
            t_stack = TabStack(idx)
            if idx == 0:
                t_stack.addWidget(self.discover_page)  # Inner Index 0
                t_stack.main_page = self.discover_page
            else:
                t_stack.addWidget(QWidget())           # Lazy slot for Inner Index 0

            if idx in (0, 1, 2, 3, 4, 5):
                # Reserve slots 1..4 (detail, grid, person, season) for lazy instantiation
                for _ in range(4):
                    t_stack.addWidget(QWidget())

            t_stack.currentChanged.connect(self._on_inner_page_changed)
            self.tab_stacks[idx] = t_stack
            self.main_stack.addWidget(t_stack)

        self.center_layout.addWidget(self.main_stack)
        self.layout.addWidget(self.center_area, 1)

        self.collection_dirty = False
        self.wishlist_dirty = False
        self.analytics_dirty = False

        QApplication.instance().installEventFilter(self)

    def _swap_stack_slot(self, t_stack, slot_idx: int, real_widget: QWidget):
        old = t_stack.widget(slot_idx)
        t_stack.insertWidget(slot_idx, real_widget)
        if old is not None:
            t_stack.removeWidget(old)
            old.deleteLater()
        return real_widget

    def _ensure_tab_page(self, index: int):
        t_stack = self.tab_stacks.get(index)
        if t_stack is None:
            return None, False
        if t_stack.main_page is not None:
            return t_stack.main_page, False

        if index == 1:
            from ui.pages.movies_page import MoviesPage
            page = MoviesPage(self.change_status, self.show_movie_detail, self.show_grid_view)
            self.movies_page = page
        elif index == 2:
            from ui.pages.tv_page import TvPage
            page = TvPage(self.change_status, self.show_movie_detail, self.show_grid_view)
            self.tv_page = page
        elif index == 3:
            from ui.pages.collection_page import CollectionPage
            page = CollectionPage(self.change_status, self.show_movie_detail)
            self.collection_page = page
            page.load_lists()
            self.collection_dirty = False
        elif index == 4:
            from ui.pages.wishlist_page import WishlistPage
            page = WishlistPage(self.change_status, self.show_movie_detail)
            self.wishlist_page = page
            page.load_lists()
            self.wishlist_dirty = False
        elif index == 5:
            from ui.pages.analytics_page import AnalyticsPage
            page = AnalyticsPage(self.show_grid_view)
            self.analytics_page = page
            self.analytics_dirty = False
        elif index == 6:
            from ui.pages.downloads_page import DownloadsPage
            page = DownloadsPage()
            self.downloads_page = page
        elif index == 7:
            from ui.pages.settings_page import SettingsPage
            page = SettingsPage()
            page.api_key_changed.connect(self._on_api_key_changed)
            page.account_changed.connect(self._on_account_changed)
            self.settings_page = page
        else:
            return None, False

        t_stack.main_page = page
        was_on_main = t_stack.currentIndex() == 0
        self._swap_stack_slot(t_stack, 0, page)
        if was_on_main:
            t_stack.setCurrentIndex(0)
        return page, True

    def _ensure_detail_page(self, t_stack):
        if t_stack.detail_page is None:
            from ui.pages.detail_page import MovieDetailPage
            detail = MovieDetailPage(
                self.go_back_to_previous_page,
                self.change_status,
                self.show_movie_detail,
                self.show_person_detail,
                self.show_grid_view,
                self.show_season_detail,
            )
            self._swap_stack_slot(t_stack, 1, detail)
            t_stack.detail_page = detail
            self.all_detail_pages.append(detail)
        return t_stack.detail_page

    def _ensure_grid_page(self, t_stack):
        if t_stack.grid_page is None:
            from ui.pages.grid_page import GridPage
            grid = GridPage(self.go_back_to_previous_page, self.change_status, self.show_movie_detail)
            self._swap_stack_slot(t_stack, 2, grid)
            t_stack.grid_page = grid
            self.all_grid_pages.append(grid)
        return t_stack.grid_page

    def _ensure_person_page(self, t_stack):
        if t_stack.person_page is None:
            from ui.pages.person_page import PersonPage
            person = PersonPage(
                self.go_back_to_previous_page,
                self.change_status,
                self.show_movie_detail,
                self.show_grid_view,
            )
            self._swap_stack_slot(t_stack, 3, person)
            t_stack.person_page = person
        return t_stack.person_page

    def _ensure_season_page(self, t_stack):
        if t_stack.season_page is None:
            from ui.pages.season_page import SeasonPage
            season = SeasonPage(self.go_back_to_previous_page)
            self._swap_stack_slot(t_stack, 4, season)
            t_stack.season_page = season
        return t_stack.season_page

    def showEvent(self, event):
        super().showEvent(event)
        # Apply native styles AFTER the window is shown, so Qt doesn't overwrite them
        self._apply_dwm_titlebar()

    def nativeEvent(self, eventType, message):
        return super().nativeEvent(eventType, message)

    def _apply_dwm_titlebar(self):
        import sys
        if sys.platform != "win32":
            return
            
        try:
            import ctypes
            from ctypes import wintypes
            from ctypes import c_int
            
            hwnd = int(self.winId())
            
            # --- 1. Paint the title bar and hide text using DWM ---
            color = 0x001A1311
            DWMWA_CAPTION_COLOR = 35
            DWMWA_TEXT_COLOR = 36
            
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, DWMWA_CAPTION_COLOR, ctypes.byref(c_int(color)), ctypes.sizeof(c_int))
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, DWMWA_TEXT_COLOR, ctypes.byref(c_int(color)), ctypes.sizeof(c_int))
                
            # --- 2. Hide the title bar icon natively ---
            # We must re-apply this here because Qt forcibly resets GWL_EXSTYLE during window.show()
            try:
                from ui.win32_utils import hide_titlebar_icon
                hide_titlebar_icon(hwnd)
            except Exception as e:
                print(f"Failed to hide titlebar icon: {e}")
                
        except Exception:
            pass

    def _on_api_key_changed(self):
        # Refresh grid pages when the API key is updated
        self.discover_page.load_discover_content()
        self.movies_page.load_content()
        self.tv_page.load_content()

    def setup_left_sidebar(self):
        self.left_sidebar = QWidget()
        self.left_sidebar.setObjectName("leftSidebar")
        self.left_sidebar.setStyleSheet("#leftSidebar { background-color: #11131A; border-right: 1px solid #1E202B; }")
        self.left_sidebar.setFixedWidth(255)
        layout = QVBoxLayout(self.left_sidebar)
        layout.setAlignment(Qt.AlignTop)
        layout.setContentsMargins(20, 30, 10, 20)

        logo_container = QWidget()
        logo_layout = QHBoxLayout(logo_container)
        logo_layout.setContentsMargins(0, 16, 0, 20)
        logo_layout.setAlignment(Qt.AlignCenter)

        from ui.curved_logo import CurvedLogo
        self.logo_widget = CurvedLogo("CINEMAPY")

        logo_layout.addWidget(self.logo_widget)

        layout.addWidget(logo_container)
        layout.addSpacing(30)

        nav_style = """
            QPushButton {
                background-color: transparent; color: #A0AEC0; text-align: left;
                padding: 12px 16px; border-radius: 8px; font-size: 14px; font-weight: 500; border: none; outline: none;
            }
            QPushButton:hover {
                color: #FFFFFF; background-color: #1A1C23;
            }
            QPushButton:checked {
                color: #1AE0A1; background-color: rgba(255, 255, 255, 0.05); border-left: 3px solid #1AE0A1;
                border-top-left-radius: 0px; border-bottom-left-radius: 0px;
            }
        """

        self.discover_btn = QPushButton("  Discover")
        self.discover_btn.setStyleSheet(nav_style)
        self.discover_btn.setCheckable(True)
        self.discover_btn.clicked.connect(lambda: self.switch_page(0, self.discover_btn))
        layout.addWidget(self.discover_btn)

        self.movies_btn = QPushButton("  Movies")
        self.movies_btn.setStyleSheet(nav_style)
        self.movies_btn.setCheckable(True)
        self.movies_btn.clicked.connect(lambda: self.switch_page(1, self.movies_btn))
        layout.addWidget(self.movies_btn)

        self.tv_btn = QPushButton("  TV Series")
        self.tv_btn.setStyleSheet(nav_style)
        self.tv_btn.setCheckable(True)
        self.tv_btn.clicked.connect(lambda: self.switch_page(2, self.tv_btn))
        layout.addWidget(self.tv_btn)

        self.col_btn = QPushButton("  Collection")
        self.col_btn.setStyleSheet(nav_style)
        self.col_btn.setCheckable(True)
        self.col_btn.clicked.connect(lambda: self.switch_page(3, self.col_btn))
        layout.addWidget(self.col_btn)

        self.wish_btn = QPushButton("  Wishlist")
        self.wish_btn.setStyleSheet(nav_style)
        self.wish_btn.setCheckable(True)
        self.wish_btn.clicked.connect(lambda: self.switch_page(4, self.wish_btn))
        layout.addWidget(self.wish_btn)

        self.analytics_btn = QPushButton("  Analytics")
        self.analytics_btn.setStyleSheet(nav_style)
        self.analytics_btn.setCheckable(True)
        self.analytics_btn.clicked.connect(lambda: self.switch_page(5, self.analytics_btn))
        layout.addWidget(self.analytics_btn)

        self.downloads_btn = QPushButton("  Downloads")
        self.downloads_btn.setStyleSheet(nav_style)
        self.downloads_btn.setCheckable(True)
        self.downloads_btn.clicked.connect(lambda: self.switch_page(6, self.downloads_btn))
        layout.addWidget(self.downloads_btn)

        self.discover_btn.toggled.connect(self.update_nav_icons)
        self.movies_btn.toggled.connect(self.update_nav_icons)
        self.tv_btn.toggled.connect(self.update_nav_icons)
        self.col_btn.toggled.connect(self.update_nav_icons)
        self.wish_btn.toggled.connect(self.update_nav_icons)
        self.analytics_btn.toggled.connect(self.update_nav_icons)
        self.downloads_btn.toggled.connect(self.update_nav_icons)

        layout.addStretch()
        
        self.settings_btn = QPushButton("  Settings")
        self.settings_btn.setStyleSheet(nav_style)
        self.settings_btn.setCheckable(True)
        self.settings_btn.clicked.connect(lambda: self.switch_page(7, self.settings_btn))
        self.settings_btn.toggled.connect(self.update_nav_icons)
        layout.addWidget(self.settings_btn)

        for btn in (
            self.discover_btn,
            self.movies_btn,
            self.tv_btn,
            self.col_btn,
            self.wish_btn,
            self.analytics_btn,
            self.downloads_btn,
            self.settings_btn,
        ):
            btn.setFocusPolicy(Qt.NoFocus)

        self.discover_btn.setChecked(True)
        self.update_nav_icons()
        
        self.layout.addWidget(self.left_sidebar)

    def update_nav_icons(self):
        if hasattr(self, 'logo_widget'):
            self.logo_widget.update()
            
        from PySide6.QtGui import QIcon
        self.discover_btn.setIcon(QIcon("assets/icons/discover_active.svg" if self.discover_btn.isChecked() else "assets/icons/discover.svg"))
        self.movies_btn.setIcon(QIcon("assets/icons/movies_active.svg" if self.movies_btn.isChecked() else "assets/icons/movies.svg"))
        self.tv_btn.setIcon(QIcon("assets/icons/tv_active.svg" if self.tv_btn.isChecked() else "assets/icons/tv.svg"))
        self.col_btn.setIcon(QIcon("assets/icons/collection_active.svg" if self.col_btn.isChecked() else "assets/icons/collection.svg"))
        self.wish_btn.setIcon(QIcon("assets/icons/wishlist_active.svg" if self.wish_btn.isChecked() else "assets/icons/wishlist.svg"))
        self.analytics_btn.setIcon(QIcon("assets/icons/analytics_active.svg" if self.analytics_btn.isChecked() else "assets/icons/analytics.svg"))
        self.downloads_btn.setIcon(QIcon("assets/icons/downloads_active.svg" if self.downloads_btn.isChecked() else "assets/icons/downloads.svg"))
        self.settings_btn.setIcon(QIcon("assets/icons/settings_active.svg" if self.settings_btn.isChecked() else "assets/icons/settings.svg"))

        if hasattr(self, 'search_glow'):
            from ui.theme_manager import ThemeManager
            r_str, g_str, b_str = ThemeManager.THEMES[ThemeManager.get_current_theme_name()]["rgba_base"].split(",")
            from PySide6.QtGui import QColor
            self.search_glow.setColor(QColor(int(r_str), int(g_str), int(b_str), 70))
            
        # Update CSS styling for all nav buttons
        from ui.theme_manager import ThemeManager
        primary = ThemeManager.get_color("primary")
        
        nav_style = f"""
            QPushButton {{
                background-color: transparent; color: #A0AEC0; text-align: left;
                padding: 12px 16px; border-radius: 8px; font-size: 14px; font-weight: 500; border: none; outline: none;
            }}
            QPushButton:hover {{
                color: #FFFFFF; background-color: #1A1C23;
            }}
            QPushButton:checked {{
                color: {primary}; background-color: rgba(255, 255, 255, 0.05); border-left: 3px solid {primary};
                border-top-left-radius: 0px; border-bottom-left-radius: 0px;
            }}
        """
        # Removed sub_nav_style to prevent buttons from looking like sub-menus

        self.discover_btn.setStyleSheet(nav_style)
        self.movies_btn.setStyleSheet(nav_style)
        self.tv_btn.setStyleSheet(nav_style)
        self.col_btn.setStyleSheet(nav_style)
        self.wish_btn.setStyleSheet(nav_style)
        self.analytics_btn.setStyleSheet(nav_style)
        self.downloads_btn.setStyleSheet(nav_style)
        self.settings_btn.setStyleSheet(nav_style)

    def switch_page(self, index, active_btn):
        old_index = self.main_stack.currentIndex()
        if hasattr(self, "search_bar"):
            self.tab_search_texts[old_index] = self.search_bar.text()

        _, created_now = self._ensure_tab_page(index)

        self.main_stack.setCurrentIndex(index)
        self.discover_btn.setChecked(False)
        self.movies_btn.setChecked(False)
        self.tv_btn.setChecked(False)
        self.col_btn.setChecked(False)
        self.wish_btn.setChecked(False)
        self.analytics_btn.setChecked(False)
        self.downloads_btn.setChecked(False)
        self.settings_btn.setChecked(False)
        active_btn.setChecked(True)

        if hasattr(self, "search_bar"):
            if index == 0:
                self.search_bar.setPlaceholderText("Search for a movie, TV show, or actor...")
            elif index == 1:
                self.search_bar.setPlaceholderText("Search for a movie title...")
            elif index == 2:
                self.search_bar.setPlaceholderText("Search for a TV series title...")

        t_stack = self.tab_stacks.get(index)
        if t_stack and t_stack.currentIndex() == 0 and not created_now:
            if index == 3 and self.collection_page is not None:
                self.collection_page.load_lists()
            elif index == 4 and self.wishlist_page is not None:
                self.wishlist_page.load_lists()
            elif index == 5 and self.analytics_page is not None:
                self.analytics_page.load_data()


        # Restore this tab's own saved search text LAST so nothing can overwrite it
        if hasattr(self, "search_bar"):
            if self.search_bar.hasFocus():
                self.search_bar.clearFocus()
            self.search_bar.blockSignals(True)
            self.search_bar.setText(self.tab_search_texts.get(index, ""))
            self.search_bar.blockSignals(False)

    def _on_api_key_changed(self):
        """Called when the user saves a new TMDB API Key from the settings page."""
        self.discover_page.load_discover_content()
        if self.movies_page is not None:
            self.movies_page.load_home_content()
        if self.tv_page is not None:
            self.tv_page.load_home_content()
        self._on_account_changed()

    def _on_account_changed(self):
        """Refresh TMDB-synced views when account connects, disconnects, or key changes."""
        self.collection_dirty = True
        self.wishlist_dirty = True
        self.analytics_dirty = True
        if self.collection_page is not None:
            self.collection_page.load_lists(force_refresh=True)
            self.collection_dirty = False
        if self.wishlist_page is not None:
            self.wishlist_page.load_lists(force_refresh=True)
            self.wishlist_dirty = False
        for detail_page in getattr(self, 'all_detail_pages', []):
            detail_page.update_buttons()
        for grid_page in getattr(self, 'all_grid_pages', []):
            grid_page.refresh_status()
            if getattr(grid_page, "filter_bar", None) is not None:
                grid_page.filter_bar.refresh_account_state()
        for page in (self.discover_page, self.movies_page, self.tv_page):
            if page is None:
                continue
            if getattr(page, "filter_bar", None) is not None:
                page.filter_bar.refresh_account_state()
            if hasattr(page, "refresh_carousels"):
                page.refresh_carousels()
            hero_carousel = getattr(page, "hero_carousel", None)
            if hero_carousel is not None:
                hero_carousel.refresh_status()

    def show_person_detail(self, person_id):
        t_stack = self.main_stack.currentWidget()
        if not isinstance(t_stack, TabStack) or t_stack.tab_index not in (0, 1, 2, 3, 4, 5):
            return
        person_page = self._ensure_person_page(t_stack)

        current_index = t_stack.currentIndex()
        state = t_stack.detail_page.movie_data if (current_index == 1 and t_stack.detail_page) else (person_page.person_id if current_index == 3 and hasattr(person_page, 'person_id') else None)
        self._record_navigation(t_stack, current_index, state)

        person_page.person_id = person_id
        person_page.load_person(person_id)
        t_stack.setCurrentIndex(3)

    def _get_current_page_state(self, t_stack):
        current_index = t_stack.currentIndex()
        if current_index == 1:
            return t_stack.detail_page.movie_data
        elif current_index == 2:
            fb = getattr(t_stack.grid_page, "filter_bar", None)
            fallback_visibility = fb.isVisible() if fb else False
            show_filter = getattr(t_stack.grid_page, "show_filter_bar", fallback_visibility)
            
            return {
                "title": getattr(t_stack.grid_page, "current_title", t_stack.grid_page.title_label.text()),
                "fetch_func": getattr(t_stack.grid_page, "fetch_func", None),
                "initial_params": getattr(t_stack.grid_page, "initial_params", getattr(t_stack.grid_page, "current_params", None)),
                "card_renderer": getattr(t_stack.grid_page, "card_renderer", None),
                "show_filter_bar": show_filter,
                "media_type": getattr(t_stack.grid_page, "_grid_media_type", getattr(t_stack.grid_page, "media_type", "movie"))
            }
        elif current_index == 3:
            return getattr(t_stack.person_page, "person_id", None)
        elif current_index == 4:
            return {
                "tv_id": getattr(t_stack.season_page, "tv_id", None),
                "tv_name": getattr(t_stack.season_page, "tv_name", ""),
                "season_number": getattr(t_stack.season_page, "season_number", None)
            }
        return None

    def show_season_detail(self, tv_id, tv_name, season_number):
        t_stack = self.main_stack.currentWidget()
        if not isinstance(t_stack, TabStack) or t_stack.tab_index not in (0, 1, 2, 3, 4, 5):
            return
        season_page = self._ensure_season_page(t_stack)

        current_index = t_stack.currentIndex()
        state = self._get_current_page_state(t_stack)
        self._record_navigation(t_stack, current_index, state)

        season_page.load_season(tv_id, tv_name, season_number)
        t_stack.setCurrentIndex(4)

    def show_movie_detail(self, movie_data):
        t_stack = self.main_stack.currentWidget()
        if not isinstance(t_stack, TabStack) or t_stack.tab_index not in (0, 1, 2, 3, 4, 5):
            return
        detail_page = self._ensure_detail_page(t_stack)

        current_index = t_stack.currentIndex()
        state = self._get_current_page_state(t_stack)
        self._record_navigation(t_stack, current_index, state)

        # Inject fresh DB status so buttons are correct from the very first render
        tmdb_api.inject_db_status([movie_data])
        detail_page.load_movie(movie_data)
        t_stack.setCurrentIndex(1)

    def show_analytics_discovery(self, category, value):
        import tmdb_api
        params = {"sort_by": "popularity.desc"}
        title = f"Discover: {value}"
        
        if category == "Studio Loyalty":
            data = tmdb_api._make_request("/search/company", {"query": value, "page": 1})
            results = data.get("results", [])
            if results:
                params["with_companies"] = results[0]["id"]
            else:
                return # Not found
        elif category == "Cinematic World Map":
            params["with_original_language"] = value.lower()
        elif category == "Top Countries":
            params["with_origin_country"] = value
        elif category == "Rating Distribution":
            params["vote_average.gte"] = value
            params["vote_average.lte"] = str(float(value) + 0.99)
        elif category in ["Top Actors", "Top Directors", "Favorite Actors"]:
            data = tmdb_api._make_request("/search/person", {"query": value, "page": 1})
            results = data.get("results", [])
            if results:
                self.show_person_detail(results[0]["id"])
            return
        elif category == "Top Genres":
            all_genres = tmdb_api.get_genres()
            genre_id = next((g["id"] for g in all_genres if g["name"].lower() == value.lower()), None)
            if genre_id:
                params["with_genres"] = genre_id
            else:
                return
        elif category == "Time Traveler (Decades)":
            year = value.replace("s", "")
            params["primary_release_date.gte"] = f"{year}-01-01"
            params["primary_release_date.lte"] = f"{int(year)+9}-12-31"
            
        fetch_func = lambda page=1: tmdb_api.advanced_discover(params, page=page)
        self.show_grid_view(title, fetch_func, initial_params=params)

    def show_grid_view(self, title, fetch_func, initial_params=None, card_renderer=None, show_filter_bar=True, media_type="movie"):
        t_stack = self.main_stack.currentWidget()
        if not isinstance(t_stack, TabStack) or t_stack.tab_index not in (0, 1, 2, 3, 4, 5):
            # If triggered from somewhere without a grid (like downloads), force switch to Home
            self.switch_page(0, getattr(self, "home_btn", self.discover_btn))
            t_stack = self.tab_stacks[0]
        grid_page = self._ensure_grid_page(t_stack)

        current_index = t_stack.currentIndex()
        state = self._get_current_page_state(t_stack)
        self._record_navigation(t_stack, current_index, state)

        t_stack.is_text_search = initial_params is not None and "query" in initial_params
        grid_page.load_grid(title, fetch_func, initial_params, card_renderer, show_filter_bar, media_type)
        t_stack.setCurrentIndex(2)

    def setup_top_nav(self):
        from PySide6.QtWidgets import (
            QLineEdit, QHBoxLayout, QLabel, QFrame, QGraphicsDropShadowEffect
        )
        from PySide6.QtCore import Qt, QPropertyAnimation, QEasingCurve, QByteArray
        from PySide6.QtGui import QColor, QPixmap, QPainter, QShortcut, QKeySequence
        from PySide6.QtSvg import QSvgRenderer

        # ── Wrapper frame ──────────────────────────────────────────────────────
        self.search_wrapper = QFrame()
        self.search_wrapper.setObjectName("search_wrapper")
        self.search_wrapper.setFixedHeight(48)

        wrapper_layout = QHBoxLayout(self.search_wrapper)
        wrapper_layout.setContentsMargins(16, 0, 16, 0)
        wrapper_layout.setSpacing(12)

        # ── SVG search icon ────────────────────────────────────────────────────
        icon_svg = b"""<svg width="16" height="16" viewBox="0 0 16 16" fill="none"
            xmlns="http://www.w3.org/2000/svg">
            <circle cx="6.5" cy="6.5" r="5" stroke="#4A5070" stroke-width="1.5"/>
            <path d="M11 11L14 14" stroke="#4A5070" stroke-width="1.5"
                stroke-linecap="round"/>
        </svg>"""
        renderer = QSvgRenderer(QByteArray(icon_svg))
        icon_pix = QPixmap(16, 16)
        icon_pix.fill(Qt.transparent)
        p = QPainter(icon_pix)
        renderer.render(p)
        p.end()

        icon_label = QLabel()
        icon_label.setPixmap(icon_pix)
        icon_label.setFixedSize(20, 20)
        icon_label.setAlignment(Qt.AlignCenter)

        # ── Thin vertical divider ──────────────────────────────────────────────
        divider = QFrame()
        divider.setFrameShape(QFrame.VLine)
        divider.setFixedSize(1, 18)
        divider.setStyleSheet("background: #252836; border: none;")

        # ── Input ──────────────────────────────────────────────────────────────
        self.search_bar = QLineEdit()
        self.search_bar.setFocusPolicy(Qt.ClickFocus)
        self.search_bar.setPlaceholderText("Search for a movie, TV show, or actor...")
        self.search_bar.setStyleSheet("""
            QLineEdit {
                background: transparent;
                border: none;
                color: #DDE0FF;
                font-size: 14px;
                letter-spacing: 0.1px;
            }
        """)
        self.search_bar.returnPressed.connect(self.perform_search)
        self.search_bar.installEventFilter(self)

        wrapper_layout.addWidget(icon_label)
        wrapper_layout.addWidget(divider)
        wrapper_layout.addWidget(self.search_bar, 1)

        # ── Glow effect + animation ────────────────────────────────────────────
        self.search_glow = QGraphicsDropShadowEffect()
        self.search_glow.setBlurRadius(0)
        from ui.theme_manager import ThemeManager
        r_str, g_str, b_str = ThemeManager.THEMES[ThemeManager.get_current_theme_name()]["rgba_base"].split(",")
        self.search_glow.setColor(QColor(int(r_str), int(g_str), int(b_str), 70))
        self.search_glow.setOffset(0, 0)
        self.search_wrapper.setGraphicsEffect(self.search_glow)

        self._glow_anim = QPropertyAnimation(self.search_glow, b"blurRadius")
        self._glow_anim.setDuration(220)
        self._glow_anim.setEasingCurve(QEasingCurve.OutCubic)

        # ── Ctrl+K shortcut ────────────────────────────────────────────────────
        QShortcut(QKeySequence("Ctrl+K"), self).activated.connect(
            self.search_bar.setFocus
        )

        self._set_search_style(focused=False)

        self.center_layout.addWidget(self.search_wrapper)
        self.center_layout.addSpacing(5)

    def _set_search_style(self, focused: bool):
        from ui.theme_manager import ThemeManager
        primary = ThemeManager.get_color("primary")
        border = primary if focused else "#1E2030"
        bg     = "#0B0D16" if focused else "#0D0F18"
        self.search_wrapper.setStyleSheet(f"""
            QFrame#search_wrapper {{
                background-color: {bg};
                border: 1px solid {border};
                border-radius: 24px;
            }}
        """)
        self._glow_anim.stop()
        self._glow_anim.setStartValue(self.search_glow.blurRadius())
        self._glow_anim.setEndValue(26.0 if focused else 0.0)
        self._glow_anim.start()

    def eventFilter(self, obj, event):
        search_bar = getattr(self, "search_bar", None)
        if obj is search_bar:
            if event.type() == QEvent.Type.FocusIn:
                self._set_search_style(focused=True)
            elif event.type() == QEvent.Type.FocusOut:
                self._set_search_style(focused=False)
        elif event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            if event.button() in (Qt.MouseButton.XButton1, Qt.MouseButton.XButton2):
                if event.type() == QEvent.Type.MouseButtonRelease:
                    handler = (
                        self._handle_mouse_back
                        if event.button() == Qt.MouseButton.XButton1
                        else self.go_forward_to_next_page
                    )
                    QTimer.singleShot(0, handler)
                return True
        return super().eventFilter(obj, event)

    def _handle_mouse_back(self):
        main_stack = getattr(self, "main_stack", None)
        if main_stack is None:
            return

        t_stack = main_stack.currentWidget()
        if not isinstance(t_stack, TabStack):
            return

        if (
            t_stack.tab_index == 3
            and t_stack.currentIndex() == 0
            and self.collection_page is not None
            and self.collection_page.current_series is not None
        ):
            self.collection_page.set_series_view(None)
        elif (
            t_stack.tab_index == 4
            and t_stack.currentIndex() == 0
            and self.wishlist_page is not None
            and self.wishlist_page.current_series is not None
        ):
            self.wishlist_page.set_series_view(None)
        else:
            self.go_back_to_previous_page()

    def perform_search(self):
        t_stack = self.main_stack.currentWidget()
        if getattr(self, "settings_page", None) and t_stack == self.tab_stacks[7]:
            self.switch_page(0, self.discover_btn)
            t_stack = self.tab_stacks[0]
            
        def _do_discover_search():
            query = self.search_bar.text().strip()
            if query:
                import tmdb_api
                from ui.pages.discover_page import PersonCard
                from ui.movie_card import MovieCard
                
                def renderer(item):
                    if item.get("media_type") == "person":
                        return PersonCard(item, lambda p: self.show_person_detail(p["id"]), card_width=160, card_height=280, img_width=160, img_height=240)
                    return MovieCard(item, self.change_status, self.show_movie_detail)
                    
                self.show_grid_view(f"Search Results for '{query}'", lambda page: tmdb_api.search_multi(query, page), {"query": query}, renderer, media_type="multi")

        # Hitting Enter in the search bar acts exactly like clicking "Discover"
        if t_stack.currentIndex() == 2 and getattr(t_stack, "is_text_search", False):
            fb = getattr(t_stack.grid_page, "filter_bar", None)
            query = self.search_bar.text().strip()
            if not query:
                # Search bar was cleared — go back to the Discover home page
                self.go_back_to_previous_page()
            elif fb is not None and fb.isVisible():
                fb._apply()
            elif t_stack.tab_index == 0:
                _do_discover_search()
        elif t_stack.tab_index == 0:
            _do_discover_search()
        elif t_stack.tab_index == 1:
            movies_page, _ = self._ensure_tab_page(1)
            movies_page.filter_bar._apply()
        elif t_stack.tab_index == 2:
            tv_page, _ = self._ensure_tab_page(2)
            tv_page.filter_bar._apply()
        else:
            # Not on home page and not on a search grid, let's switch to discover and search
            self.switch_page(0, self.discover_btn)
            _do_discover_search()

    def _record_navigation(self, t_stack, current_index, state):
        t_stack.page_history.append((current_index, state))
        t_stack.forward_history.clear()

    def _restore_page(self, t_stack, page_index, state):
        if page_index == 0:
            self._ensure_tab_page(t_stack.tab_index)
            if t_stack.tab_index == 3 and self.collection_page is not None:
                if getattr(self, "collection_dirty", False):
                    self.collection_page.load_lists()
                    self.collection_dirty = False
            elif t_stack.tab_index == 4 and self.wishlist_page is not None:
                if getattr(self, "wishlist_dirty", False):
                    self.wishlist_page.load_lists()
                    self.wishlist_dirty = False
            elif t_stack.tab_index == 5 and self.analytics_page is not None:
                if getattr(self, "analytics_dirty", False):
                    self.analytics_page.load_data()
                    self.analytics_dirty = False

        elif page_index == 1 and state:
            detail_page = self._ensure_detail_page(t_stack)
            current_id = getattr(detail_page, "movie_data", {}).get("id")
            if current_id != state.get("id"):
                detail_page.load_movie(state)

        elif page_index == 2 and isinstance(state, dict):
            grid_page = self._ensure_grid_page(t_stack)
            current_title = getattr(grid_page, "current_title", "")
            current_params = getattr(grid_page, "initial_params", None)
            if current_title != state.get("title") or current_params != state.get("initial_params"):
                grid_page.load_grid(
                    state.get("title", ""),
                    state.get("fetch_func"),
                    state.get("initial_params"),
                    state.get("card_renderer"),
                    state.get("show_filter_bar", True),
                    state.get("media_type", "movie")
                )

        elif page_index == 3 and state:
            person_page = self._ensure_person_page(t_stack)
            current_person_id = getattr(person_page, "person_id", None)
            if current_person_id != state:
                person_page.person_id = state
                person_page.load_person(state)

        elif page_index == 4 and state:
            season_page = self._ensure_season_page(t_stack)
            current_tv_id = getattr(season_page, "tv_id", None)
            current_season = getattr(season_page, "season_number", None)
            if current_tv_id != state.get("tv_id") or current_season != state.get("season_number"):
                season_page.load_season(state.get("tv_id"), state.get("tv_name"), state.get("season_number"))

        t_stack.setCurrentIndex(page_index)

    def go_back_to_previous_page(self):
        t_stack = self.main_stack.currentWidget()
        if not isinstance(t_stack, TabStack) or not t_stack.page_history:
            return

        t_stack.forward_history.append(
            (t_stack.currentIndex(), self._get_current_page_state(t_stack))
        )
        page_index, state = t_stack.page_history.pop()
        self._restore_page(t_stack, page_index, state)

    def go_forward_to_next_page(self):
        t_stack = self.main_stack.currentWidget()
        if not isinstance(t_stack, TabStack) or not t_stack.forward_history:
            return

        t_stack.page_history.append(
            (t_stack.currentIndex(), self._get_current_page_state(t_stack))
        )
        page_index, state = t_stack.forward_history.pop()
        self._restore_page(t_stack, page_index, state)

    def _on_tab_changed(self, index):
        self._current_main_index = index
        
        t_stack = self.main_stack.widget(index)
        if isinstance(t_stack, TabStack):
            self._update_search_visibility(t_stack)
                
            if t_stack.currentIndex() == 0:
                if index == 3 and getattr(self, "collection_dirty", False) and self.collection_page is not None:
                    self.collection_page.load_lists()
                    self.collection_dirty = False
                elif index == 4 and getattr(self, "wishlist_dirty", False) and self.wishlist_page is not None:
                    self.wishlist_page.load_lists()
                    self.wishlist_dirty = False
                elif index == 5 and getattr(self, "analytics_dirty", False) and self.analytics_page is not None:
                    self.analytics_page.load_data()
                    self.analytics_dirty = False
        else:
            if hasattr(self, "search_wrapper"):
                self.search_wrapper.setVisible(False)

    def _on_inner_page_changed(self, inner_index):
        t_stack = self.sender()
        if t_stack == self.main_stack.currentWidget():
            self._update_search_visibility(t_stack)
            
    def _update_search_visibility(self, t_stack):
        if not hasattr(self, "search_wrapper"): return
        inner_index = t_stack.currentIndex()
        if inner_index == 0 and t_stack.tab_index in (0, 1, 2):
            self.search_wrapper.setVisible(True)
        elif inner_index == 2 and getattr(t_stack, "is_text_search", False):
            fb = getattr(t_stack.grid_page, "filter_bar", None)
            if fb is not None:
                self.search_wrapper.setVisible(fb.isVisible())
            else:
                self.search_wrapper.setVisible(True)
        else:
            self.search_wrapper.setVisible(False)

    # ------------------------------------------------------------------
    # change_status — optimistic UI + async TMDB POST API
    # ------------------------------------------------------------------
    def change_status(self, movie_data, new_status):
        if not tmdb_api.is_account_connected():
            # Revert optimistic card button state and prompt user to connect in Settings
            tmdb_api.inject_db_status([movie_data])
            self._post_status_update(movie_data, new_status)
            QMessageBox.information(
                self,
                "TMDB Account Required",
                "Connect your TMDB account in Settings first to save movies to your Collection or Wishlist.",
            )
            return

        # Optimistic UI update so buttons feel instant
        movie_data["status"] = None if new_status == "remove" else new_status
        for detail_page in getattr(self, 'all_detail_pages', []):
            if detail_page.movie_data and detail_page.movie_data.get("id") == movie_data["id"]:
                detail_page.update_buttons()

        worker = _StatusWorker(movie_data, new_status)
        self._status_workers = getattr(self, "_status_workers", set())
        self._status_workers.add(worker)
        worker.signals.finished.connect(
            lambda md, ns, ok, err, w=worker: self._on_status_worker_finished(md, ns, ok, err, w)
        )
        QThreadPool.globalInstance().start(worker)

    def _on_status_worker_finished(self, movie_data, new_status, success, error_msg, worker):
        if hasattr(self, "_status_workers"):
            self._status_workers.discard(worker)
        if not success:
            tmdb_api.inject_db_status([movie_data])
            self._post_status_update(movie_data, new_status)
            if tmdb_api.is_session_expired() and self.settings_page is not None:
                self.settings_page._refresh_account_ui()
            title = "TMDB Session Expired" if tmdb_api.is_session_expired() else "TMDB Sync Failed"
            QMessageBox.warning(self, title, f"Could not update TMDB account: {error_msg}")
            return
        self._post_status_update(movie_data, new_status)

    def _post_status_update(self, movie_data, new_status):
        """Refresh dependent views after a status change."""
        self.collection_dirty = True
        self.wishlist_dirty = True
        self.analytics_dirty = True
        
        t_stack = self.main_stack.currentWidget()
        if isinstance(t_stack, TabStack) and t_stack.currentIndex() == 0:
            from PySide6.QtCore import QTimer
            current_idx = t_stack.tab_index
            if current_idx == 3 and self.collection_page is not None:
                QTimer.singleShot(50, self.collection_page.load_lists)
                self.collection_dirty = False
            elif current_idx == 4 and self.wishlist_page is not None:
                QTimer.singleShot(50, self.wishlist_page.load_lists)
                self.wishlist_dirty = False
            elif current_idx == 5 and self.analytics_page is not None:
                QTimer.singleShot(50, self.analytics_page.load_data)
                self.analytics_dirty = False
                
        for detail_page in getattr(self, 'all_detail_pages', []):
            if detail_page.movie_data and detail_page.movie_data.get("id") == movie_data["id"]:
                detail_page.update_buttons()
                
        for grid_page in getattr(self, 'all_grid_pages', []):
            grid_page.refresh_status()
            
        # Keep all visible home-page cards in sync no matter where the change came from.
        for page in (self.discover_page, self.movies_page, self.tv_page):
            if page is None:
                continue
            if hasattr(page, "refresh_carousels"):
                page.refresh_carousels()
            hero_carousel = getattr(page, "hero_carousel", None)
            if hero_carousel is not None:
                hero_carousel.refresh_status()

    def closeEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        if 'download_manager' not in sys.modules:
            super().closeEvent(event)
            return

        from download_manager import DownloadManager
        dm = DownloadManager()
        
        # Safely pause all active downloads so the cache doesn't corrupt!
        active_ids = []
        for tmdb_id, info in dm.active_downloads.items():
            status = info.get("status", "")
            if status in ["Downloading...", "Probing servers...", "Pending selection...", "Initializing...", "Resuming..."]:
                active_ids.append(tmdb_id)
                
        if active_ids:
            for tmdb_id in active_ids:
                dm.pause_download(tmdb_id)
            
            # Give background threads up to 3 seconds to catch the pause signal 
            # and flush the .ytdl cache state to disk safely.
            from PySide6.QtCore import QCoreApplication
            import time
            start_time = time.time()
            while time.time() - start_time < 3:
                all_paused = True
                for tmdb_id in active_ids:
                    status = dm.active_downloads.get(tmdb_id, {}).get("status", "")
                    if status not in ["Paused", "Completed"] and not status.startswith("Failed") and not status.startswith("Error"):
                        all_paused = False
                        break
                if all_paused:
                    break
                QCoreApplication.processEvents()
                time.sleep(0.1)
                
        super().closeEvent(event)
