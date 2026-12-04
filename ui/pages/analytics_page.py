from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                             QScrollArea, QFrame, QGridLayout, QSizePolicy, QGraphicsDropShadowEffect)
from PySide6.QtCore import Qt, Signal, QPropertyAnimation, QEasingCurve, QVariantAnimation, QObject, QRunnable, QThreadPool
from PySide6.QtGui import QCursor, QColor, QFontMetrics
import shiboken6
import tmdb_api


class _AnalyticsWorkerSignals(QObject):
    finished = Signal(int, dict)


class _AnalyticsWorker(QRunnable):
    def __init__(self, gen: int):
        super().__init__()
        self.gen = gen
        self.signals = _AnalyticsWorkerSignals()

    def run(self):
        try:
            data = tmdb_api.get_analytics_data()
        except Exception as exc:
            print(f"AnalyticsWorker error: {exc}")
            data = {
                "connected": tmdb_api.is_account_connected(),
                "expired": tmdb_api.is_session_expired(),
                "watched": [],
                "wishlist_movies_count": 0,
                "wishlist_tv_count": 0,
            }
        try:
            self.signals.finished.emit(self.gen, data)
        except RuntimeError:
            pass

class HoverAnimatedWidget(QWidget):
    clicked = Signal(str, str)
    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.PointingHandCursor)
        self.bg_color = QColor(255, 255, 255, 0)
        self.hover_color = QColor(255, 255, 255, 10)
        
        self.setObjectName("hoverWidget")
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(150)
        self.anim.valueChanged.connect(self._on_anim_update)
        
        self._on_anim_update(self.bg_color)
        
    def _on_anim_update(self, color):
        alpha_float = color.alpha() / 255.0
        self.setStyleSheet(f"#hoverWidget {{ background-color: rgba({color.red()}, {color.green()}, {color.blue()}, {alpha_float:.3f}); border-radius: 8px; }}")
        
    def enterEvent(self, event):
        self.anim.stop()
        self.anim.setStartValue(self.bg_color)
        self.anim.setEndValue(self.hover_color)
        self.anim.start()
        super().enterEvent(event)
        
    def leaveEvent(self, event):
        self.anim.stop()
        self.anim.setStartValue(self.hover_color)
        self.anim.setEndValue(self.bg_color)
        self.anim.start()
        super().leaveEvent(event)
        
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.category, self.name)

class ClickableBarItem(HoverAnimatedWidget):
    def __init__(self, category, name, value, max_value, gradient_start, gradient_end):
        super().__init__()
        self.category = category
        self.name = name
        self.setFixedHeight(36)
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(15)
        
        # Name label (fixed width with clean ellipsis so long studio names never push pills out)
        name_lbl = QLabel()
        name_lbl.setFixedWidth(126)
        name_lbl.setStyleSheet("/* NOTHEME */ color: #E2E8F0; font-size: 13px; font-weight: 500; background: transparent;")
        name_lbl.ensurePolished()
        fm = QFontMetrics(name_lbl.font())
        name_lbl.setText(fm.elidedText(str(name), Qt.ElideRight, 122))
        if str(name) != name_lbl.text():
            name_lbl.setToolTip(str(name))
        
        # Bar container
        bar_container = QWidget()
        bar_container.setStyleSheet("background: transparent;")
        bar_container.setMinimumWidth(30)
        bar_container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        bar_container_layout = QVBoxLayout(bar_container)
        bar_container_layout.setContentsMargins(0, 8, 0, 8)
        
        # The actual bar with gradient
        self.bar = QFrame()
        self.bar.setMinimumWidth(0)
        grad = f"qlineargradient(x1: 0, y1: 0, x2: 1, y2: 0, stop: 0 {gradient_start}, stop: 1 {gradient_end})"
        self.bar.setStyleSheet(f"/* NOTHEME */ background: {grad}; border-radius: 6px;")
        
        percentage = (value / max_value) if max_value > 0 else 0
        
        bar_layout = QHBoxLayout()
        bar_layout.setContentsMargins(0, 0, 0, 0)
        bar_layout.addWidget(self.bar, int(percentage * 100))
        bar_layout.addStretch(int((1 - percentage) * 100))
        
        bar_container_layout.addLayout(bar_layout)
        
        # Value Pill
        val_lbl = QLabel(str(value))
        val_lbl.setMinimumWidth(42)
        val_lbl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        val_lbl.setAlignment(Qt.AlignCenter)
        val_lbl.setStyleSheet(f"""
            /* NOTHEME */
            QLabel {{
                background-color: rgba(255, 255, 255, 0.08);
                color: {gradient_end};
                font-weight: bold;
                font-size: 12px;
                border-radius: 10px;
                padding: 2px 10px;
            }}
        """)
        
        layout.addWidget(name_lbl)
        layout.addWidget(bar_container, 1)
        layout.addWidget(val_lbl)

class VerticalBarItem(QWidget):
    def __init__(self, category, name, value, max_value, gradient_start, gradient_end):
        super().__init__()
        self.category = category
        self.name = name
        self.setMinimumWidth(20)
        self.setMaximumWidth(46)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 10, 4, 10)
        layout.setSpacing(8)
        
        # Value Pill
        val_lbl = QLabel(str(value))
        val_lbl.setAlignment(Qt.AlignCenter)
        val_lbl.setStyleSheet(f"""
            QLabel {{
                background-color: rgba(255, 255, 255, 0.08);
                color: {gradient_start};
                font-weight: bold;
                font-size: 11px;
                border-radius: 8px;
                padding: 2px 0px;
            }}
        """)
        
        bar_container = QWidget()
        bar_container.setStyleSheet("background: transparent;")
        bar_container.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        
        percentage = (value / max_value) if max_value > 0 else 0
        
        bar_container_layout = QVBoxLayout(bar_container)
        bar_container_layout.setContentsMargins(0, 0, 0, 0)
        bar_container_layout.addStretch(int((1 - percentage) * 100))
        
        self.bar = QFrame()
        grad = f"qlineargradient(x1: 0, y1: 1, x2: 0, y2: 0, stop: 0 {gradient_start}, stop: 1 {gradient_end})"
        self.bar.setStyleSheet(f"background: {grad}; border-radius: 6px;")
        
        # Center horizontally
        h_layout = QHBoxLayout()
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.addStretch()
        h_layout.addWidget(self.bar, stretch=20) # fixed relative width
        h_layout.addStretch()
        
        wrapper = QWidget()
        wrapper.setStyleSheet("background: transparent;")
        wrapper.setLayout(h_layout)
        
        bar_container_layout.addWidget(wrapper, int(percentage * 100))
        
        name_lbl = QLabel(name)
        name_lbl.setAlignment(Qt.AlignCenter)
        name_lbl.setStyleSheet("color: #A0AEC0; font-size: 12px; font-weight: 500; background: transparent;")
        
        layout.addWidget(val_lbl)
        layout.addWidget(bar_container)
        layout.addWidget(name_lbl)


class AnalyticsPage(QWidget):
    def __init__(self, show_grid_view):
        super().__init__()
        self.show_grid_view = show_grid_view
        self.setStyleSheet("background-color: transparent;")
        
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Header
        from ui.components import create_page_header
        header_layout, _ = create_page_header("Analytics & Discovery")
        main_layout.addLayout(header_layout)
        
        # Scroll Area
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { border: none; background-color: transparent; }")
        
        main_layout.addWidget(self.scroll)
        self._load_gen = 0
        self._workers: set = set()
        self.load_data()

    def load_data(self):
        if self.scroll.widget():
            self.scroll.widget().deleteLater()

        content = QWidget()
        content.setStyleSheet("background-color: transparent;")
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setSpacing(30)
        self.content_layout.setContentsMargins(10, 10, 20, 40)

        self.scroll.setWidget(content)

        self._load_gen += 1
        gen = self._load_gen

        if not tmdb_api.is_account_connected():
            msg = (
                "Your TMDB session expired — reconnect your account in Settings to generate Analytics!"
                if tmdb_api.is_session_expired()
                else "Connect your TMDB account in Settings to generate Analytics!"
            )
            self._render_empty_state(msg)
            return

        self._render_empty_state("Loading analytics from TMDB...")

        worker = _AnalyticsWorker(gen)
        self._workers.add(worker)
        worker.signals.finished.connect(lambda g, payload, w=worker: self._on_analytics_loaded(g, payload, w))
        QThreadPool.globalInstance().start(worker)

    def _on_analytics_loaded(self, gen: int, payload: dict, worker):
        self._workers.discard(worker)
        if not shiboken6.isValid(self) or gen != self._load_gen:
            return

        if self.scroll.widget():
            self.scroll.widget().deleteLater()

        content = QWidget()
        content.setStyleSheet("background-color: transparent;")
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setSpacing(30)
        self.content_layout.setContentsMargins(10, 10, 20, 40)

        self.scroll.setWidget(content)

        if not payload.get("connected"):
            msg = (
                "Your TMDB session expired — reconnect your account in Settings to generate Analytics!"
                if (payload.get("expired") or tmdb_api.is_session_expired())
                else "Connect your TMDB account in Settings to generate Analytics!"
            )
            self._render_empty_state(msg)
            return

        watched = payload.get("watched", [])
        watched_movies_count = sum(1 for m in watched if m.get("media_type", "movie") == "movie")
        watched_tv_count = sum(1 for m in watched if m.get("media_type") == "tv")
        wishlist_movies_count = payload.get("wishlist_movies_count", 0)
        wishlist_tv_count = payload.get("wishlist_tv_count", 0)

        if not watched and wishlist_movies_count == 0 and wishlist_tv_count == 0:
            self._render_empty_state()
            return

        if not watched:
            self._render_empty_state("No watched movies yet.\nMark some movies as watched to generate beautiful analytics!")
            return

        # 1. Main Stats "Hero" Card
        total_mins = sum((m.get("runtime") or 0) for m in watched)
        hours = total_mins // 60
        
        stats_frame = QFrame()
        stats_frame.setStyleSheet("""
            QFrame {
                background: transparent;
                border: none;
            }
        """)
        
        stats_layout = QHBoxLayout(stats_frame)
        stats_layout.setContentsMargins(20, 20, 20, 20)
        stats_layout.setSpacing(12)
        
        def create_stat_widget(title_text, val_text, color):
            w = QWidget()
            w.setStyleSheet("background: transparent; border: none;")
            l = QVBoxLayout(w)
            l.setContentsMargins(0, 0, 0, 0)
            
            t = QLabel(title_text)
            t.setStyleSheet("color: #A0AEC0; font-size: 12px; text-transform: uppercase; font-weight: 700; letter-spacing: 0.5px;")
            
            v = QLabel(val_text)
            v.setStyleSheet(f"color: {color}; font-size: 32px; font-weight: 800;")
            
            l.addWidget(t)
            l.addWidget(v)
            return w
            
        from ui.theme_manager import ThemeManager
        primary = ThemeManager.get_color("primary")
        stats_layout.addWidget(create_stat_widget("Total Time Watched", f"{hours:,} Hours", primary))
        stats_layout.addStretch()
        stats_layout.addWidget(create_stat_widget("Movies Watched", f"{watched_movies_count:,}", "#00C6FF"))
        stats_layout.addStretch()
        stats_layout.addWidget(create_stat_widget("TV Watched", f"{watched_tv_count:,}", "#8E2DE2"))
        stats_layout.addStretch()
        stats_layout.addWidget(create_stat_widget("Wishlist Movies", f"{wishlist_movies_count:,}", "#FF3366"))
        stats_layout.addStretch()
        stats_layout.addWidget(create_stat_widget("Wishlist TV", f"{wishlist_tv_count:,}", "#F5AF19"))
        
        self.content_layout.addWidget(stats_frame)
        
        # Setup Grid for Charts
        charts_layout = QGridLayout()
        charts_layout.setSpacing(25)
        charts_layout.setColumnStretch(0, 1)
        charts_layout.setColumnStretch(1, 1)
        self.content_layout.addLayout(charts_layout)
        
        # 2. Studio Loyalty
        studios = {}
        for m in watched:
            comps = m.get("production_companies")
            if comps:
                for c in comps:
                    studios[c] = studios.get(c, 0) + 1
                    
        self._build_horizontal_card(
            charts_layout, 0, 0, "Studio Loyalty", studios, "#FF3366", "#FF6B8B"
        )
        
        # 3. Cinematic World Map (Languages)
        languages = {}
        for m in watched:
            lang = m.get("original_language")
            if lang:
                languages[lang] = languages.get(lang, 0) + 1
                
        self._build_horizontal_card(
            charts_layout, 0, 1, "Cinematic World Map", languages, "#00C6FF", "#0072FF"
        )
        
        # 4. Top Countries
        countries = {}
        for m in watched:
            prod_countries = m.get("production_countries")
            if prod_countries:
                for c in prod_countries:
                    countries[c] = countries.get(c, 0) + 1
                    
        # Will place at bottom (Row 3, Col 0)
        
        # 5. Top Actors
        actors = {}
        for m in watched:
            cast = m.get("cast")
            if cast:
                for a in cast:
                    actors[a] = actors.get(a, 0) + 1
                    
        self._build_horizontal_card(
            charts_layout, 1, 0, "Top Actors", actors, "#FF512F", "#F09819"
        )
        
        # 6. Top Directors
        directors = {}
        for m in watched:
            d = m.get("director")
            if d and d != "Unknown":
                directors[d] = directors.get(d, 0) + 1
                
        self._build_horizontal_card(
            charts_layout, 1, 1, "Top Directors", directors, "#8E2DE2", "#4A00E0"
        )
        
        # 7. Top Genres
        genres = {}
        for m in watched:
            g_list = m.get("genres")
            if g_list:
                for g in g_list:
                    genres[g] = genres.get(g, 0) + 1
                    
        self._build_horizontal_card(
            charts_layout, 2, 0, "Top Genres", genres, "#11998E", "#38EF7D"
        )
        
        # 8. Rating Distribution
        ratings = {i: 0 for i in range(11)}
        for m in watched:
            r = m.get("vote_average")
            if r is not None:
                r_rounded = int(round(r))
                if 0 <= r_rounded <= 10:
                    ratings[r_rounded] += 1
                    
        self._build_rating_card(charts_layout, 2, 1, ratings)
        
        # Finally, place Top Countries at the bottom
        self._build_horizontal_card(
            charts_layout, 3, 0, "Top Countries", countries, "#FF0099", "#493240"
        )
        
        # 9. Release Decade Breakdown
        decades = {}
        for m in watched:
            release_date = m.get("release_date")
            if release_date and len(release_date) >= 4:
                try:
                    year = int(release_date[:4])
                    decade = year - (year % 10)
                    decade_str = f"{decade}s"
                    decades[decade_str] = decades.get(decade_str, 0) + 1
                except ValueError:
                    pass
                    
        self._build_horizontal_card(
            charts_layout, 3, 1, "Time Traveler (Decades)", decades, "#F5AF19", "#F12711"
        )
        
        from ui.theme_manager import ThemeManager
        ThemeManager.apply_theme_to_widget(self)

    def _build_horizontal_card(self, grid, row, col, title, data_dict, grad_start, grad_end):
        all_items = sorted(data_dict.items(), key=lambda x: x[1], reverse=True)
        card, layout = self.create_card(title)

        if all_items:
            max_val = all_items[0][1]
            chunk_size = 30
            state = {"next_idx": 0}

            def _append_batch():
                if not shiboken6.isValid(card):
                    return
                start = state["next_idx"]
                end = min(start + chunk_size, len(all_items))
                if start >= end:
                    return
                for name, count in all_items[start:end]:
                    bar = ClickableBarItem(title, name, count, max_val, grad_start, grad_end)
                    bar.clicked.connect(self.on_chart_clicked)
                    layout.addWidget(bar)
                state["next_idx"] = end
                if start > 0:
                    content = layout.parentWidget()
                    layout.invalidate()
                    layout.activate()
                    if content is not None:
                        content.adjustSize()
                        content.updateGeometry()

            _append_batch()

            if len(all_items) > chunk_size:
                sb = card._scroll_area.verticalScrollBar()

                def _on_scroll(val):
                    if state["next_idx"] < len(all_items) and val >= max(0, sb.maximum() - 120):
                        _append_batch()

                sb.valueChanged.connect(_on_scroll)
        else:
            self._add_empty_label(layout)

        grid.addWidget(card, row, col)
        
    def _build_rating_card(self, grid, row, col, ratings):
        card, layout = self.create_card("Rating Distribution")
        
        h_layout = QHBoxLayout()
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(4)
        h_layout.setAlignment(Qt.AlignCenter)
        
        max_rtg = max(ratings.values()) if ratings else 0
        if max_rtg > 0:
            for i in range(11):
                count = ratings[i]
                bar = VerticalBarItem("Rating Distribution", str(i), count, max_rtg, "#F2C94C", "#F2994A")
                h_layout.addWidget(bar)
            layout.addLayout(h_layout)
        else:
            self._add_empty_label(layout)
            
        grid.addWidget(card, row, col)

    def _add_empty_label(self, layout):
        lbl = QLabel("Not enough data collected yet.")
        lbl.setStyleSheet("color: #4A5070; font-size: 14px; font-style: italic; background: transparent; border: none;")
        lbl.setAlignment(Qt.AlignCenter)
        layout.addWidget(lbl)

    def create_card(self, title_text):
        card = QFrame()
        card.setFixedHeight(473)  # Fits top 10 rows cleanly (396px inside ~398px viewport); >10 rows scroll smoothly
        card.setStyleSheet("""
            QFrame {
                background: transparent;
                border: none;
            }
        """)
        
        wrapper = QVBoxLayout(card)
        wrapper.setContentsMargins(20, 20, 20, 20)
        wrapper.setSpacing(12)
        
        title = QLabel(title_text)
        title.setStyleSheet("color: #FFFFFF; font-size: 17px; font-weight: 700; background: transparent; border: none;")
        wrapper.addWidget(title)
        
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        card._scroll_area = scroll
        scroll.setStyleSheet("""
            QScrollArea {
                background: transparent; 
                border: none;
            }
            QScrollBar:vertical {
                border: none;
                background: #11131A;
                width: 6px;
                border-radius: 3px;
            }
            QScrollBar::handle:vertical {
                background: #2A2D3E;
                min-height: 20px;
                border-radius: 3px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                border: none;
                background: none;
            }
        """)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        
        content = QWidget()
        content.setStyleSheet("background: transparent; border: none;")
        scroll.setWidget(content)
        
        wrapper.addWidget(scroll)
        
        # Use content as the parent for the returned layout
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 12, 0) # Gutter prevents vertical scrollbar from touching pills
        layout.setSpacing(4)
        layout.setAlignment(Qt.AlignTop)
        
        return card, layout

    def _render_empty_state(self, message=None):
        if message is None:
            message = "Your collection is empty.\nWatch some movies to generate beautiful analytics!"
        empty = QLabel(message)
        empty.setAlignment(Qt.AlignCenter)
        empty.setWordWrap(True)
        empty.setStyleSheet("color: #A0AEC0; font-size: 16px; font-weight: 500; margin: 20px; background: transparent;")
        self.content_layout.addWidget(empty, 1)


    def on_chart_clicked(self, category, value):
        from ui.main_window import MainWindow
        win = self.window()
        if isinstance(win, MainWindow):
            win.show_analytics_discovery(category, value)
