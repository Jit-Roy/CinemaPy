from PySide6.QtWidgets import QWidget, QVBoxLayout, QScrollArea, QLabel, QPushButton
from PySide6.QtCore import Qt, QRunnable, QThreadPool, Signal, QObject
from PySide6.QtGui import QCursor
import tmdb_api
from ui.movie_card import MovieCard, RoundedImage, ImageLoader, get_cached_pixmap, put_cached_pixmap, get_image_pool
from ui.components import HorizontalCarousel

POPULAR_STUDIOS = [
    {"id": 41077, "title": "A24", "logo_path": "https://image.tmdb.org/t/p/w500/1ZXsGaFPgrgS6ZZGS37AqD5uU12.png", "media_type": "category", "type": "studio"},
    {"id": 3, "title": "Pixar", "logo_path": "https://image.tmdb.org/t/p/w500/1TjvGVDMYsj6JBxOAkUHpPEwLf7.png", "media_type": "category", "type": "studio"},
    {"id": 10342, "title": "Studio Ghibli", "logo_path": "https://image.tmdb.org/t/p/w500/uFuxPEZRUcBTEiYIxjHJq62Vr77.png", "media_type": "category", "type": "studio"},
    {"id": 420, "title": "Marvel Studios", "logo_path": "https://image.tmdb.org/t/p/w500/hUzeosd33nzE5MCNsZxCGEKTXaQ.png", "media_type": "category", "type": "studio"},
    {"id": 508, "title": "Regency Enterprises", "logo_path": "https://image.tmdb.org/t/p/w500/4sGWXoboEkWPphI6es6rTmqkCBh.png", "media_type": "category", "type": "studio"},
    {"id": 33, "title": "Universal Pictures", "logo_path": "https://image.tmdb.org/t/p/w500/8lvHyhjr8oUKOOy2dKXoALWKdp0.png", "media_type": "category", "type": "studio"},
    {"id": 174, "title": "Warner Bros. Pictures", "logo_path": "https://image.tmdb.org/t/p/w500/zhD3hhtKB5qyv7ZeL4uLpNxgMVU.png", "media_type": "category", "type": "studio"},
    {"id": 4, "title": "Paramount", "logo_path": "https://image.tmdb.org/t/p/w500/jay6WcMgagAklUt7i9Euwj1pzTF.png", "media_type": "category", "type": "studio"},
    {"id": 127928, "title": "20th Century Studios", "logo_path": "https://image.tmdb.org/t/p/w500/h0rjX5vjW5r8yEnUBStFarjcLT4.png", "media_type": "category", "type": "studio"},
    {"id": 2, "title": "Walt Disney Pictures", "logo_path": "https://image.tmdb.org/t/p/w500/wdrCwmRnLFJhEoH8GSfymY85KHT.png", "media_type": "category", "type": "studio"},
    {"id": 5, "title": "Columbia Pictures", "logo_path": "https://image.tmdb.org/t/p/w500/71BqEFAF4V3qjjMPCpLuyJFB9A.png", "media_type": "category", "type": "studio"},
    {"id": 12, "title": "New Line Cinema", "logo_path": "https://image.tmdb.org/t/p/w500/2ycs64eqV5rqKYHyQK0GVoKGvfX.png", "media_type": "category", "type": "studio"},
    {"id": 521, "title": "DreamWorks Animation", "logo_path": "https://image.tmdb.org/t/p/w500/3BPX5VGBov8SDqTV7wC1L1xShAS.png", "media_type": "category", "type": "studio"},
    {"id": 1632, "title": "Lionsgate", "logo_path": "https://image.tmdb.org/t/p/w500/cisLn1YAUuptXVBa0xjq7ST9cH0.png", "media_type": "category", "type": "studio"},
    {"id": 54629, "title": "Legendary Entertainment", "logo_path": "https://image.tmdb.org/t/p/w500/nygX645auQxOiiAH1mrPxIuQRj0.png", "media_type": "category", "type": "studio"},
    {"id": 3172, "title": "Blumhouse Productions", "logo_path": "https://image.tmdb.org/t/p/w500/rzKluDcRkIwHZK2pHsiT667A2Kw.png", "media_type": "category", "type": "studio"},
    {"id": 1, "title": "Lucasfilm", "logo_path": "https://image.tmdb.org/t/p/w500/tlVSws0RvvtPBwViUyOFAO0vcQS.png", "media_type": "category", "type": "studio"},
    {"id": 6704, "title": "Illumination", "logo_path": "https://image.tmdb.org/t/p/w500/fOG2oY4m1YuYTQh4bMqqZkmgOAI.png", "media_type": "category", "type": "studio"},
    {"id": 2251, "title": "Sony Pictures Animation", "logo_path": "https://image.tmdb.org/t/p/w500/5ilV5mH3gxTEU7p5wjxptHvXkyr.png", "media_type": "category", "type": "studio"},
    {"id": 21, "title": "Metro-Goldwyn-Mayer", "logo_path": "https://image.tmdb.org/t/p/w500/usUnaYV6hQnlVAXP6r4HwrlLFPG.png", "media_type": "category", "type": "studio"},
    {"id": 10146, "title": "Focus Features", "logo_path": "https://image.tmdb.org/t/p/w500/xnFIOeq5cKw09kCWqV7foWDe4AA.png", "media_type": "category", "type": "studio"},
    {"id": 14, "title": "Miramax", "logo_path": "https://image.tmdb.org/t/p/w500/m6AHu84oZQxvq7n1rsvMNJIAsMu.png", "media_type": "category", "type": "studio"},
    {"id": 127929, "title": "Searchlight Pictures", "logo_path": "https://image.tmdb.org/t/p/w500/7DLKyL15ETI9645XSr9JcbMV79c.png", "media_type": "category", "type": "studio"},
    {"id": 56, "title": "Amblin Entertainment", "logo_path": "https://image.tmdb.org/t/p/w500/cEaxANEisCqeEoRvODv2dO1I0iI.png", "media_type": "category", "type": "studio"}
]

POPULAR_KEYWORDS = [
    {"id": 310, "title": "Cyberpunk", "poster_path": "https://image.tmdb.org/t/p/w500/gajva2L0rPYkEWjzgFlBXCAVBE5.jpg", "media_type": "category", "type": "keyword"},
    {"id": 4379, "title": "Time Travel", "poster_path": "https://image.tmdb.org/t/p/w500/vN5B5WgYscRGcQpVhHl6p9DDTP0.jpg", "media_type": "category", "type": "keyword"},
    {"id": 161176, "title": "Space Opera", "poster_path": "https://image.tmdb.org/t/p/w500/6FfCtAuVAW8XJjZ7eWeLibRLWTw.jpg", "media_type": "category", "type": "keyword"},
    {"id": 10683, "title": "Coming of Age", "poster_path": "https://image.tmdb.org/t/p/w500/gl66K7zRdtNYGrxyS2YDUP5ASZd.jpg", "media_type": "category", "type": "keyword"},
    {"id": 9715, "title": "Superhero", "poster_path": "https://image.tmdb.org/t/p/w500/kjdJntyBeEvqm9w97QGBdxPptzj.jpg", "media_type": "category", "type": "keyword"},
    {"id": 359337, "title": "Post-Apocalyptic", "poster_path": "https://image.tmdb.org/t/p/w500/hA2ple9q4qnwxp3hKVNhroipsir.jpg", "media_type": "category", "type": "keyword"},
    {"id": 10714, "title": "Serial Killer", "poster_path": "https://image.tmdb.org/t/p/w500/191nKfP0ehp3uIvWqgPbFmI4lv9.jpg", "media_type": "category", "type": "keyword"},
    {"id": 779, "title": "Martial Arts", "poster_path": "https://image.tmdb.org/t/p/w500/m3Low6jJrKXHSYFpXNkmYsG1Q6I.jpg", "media_type": "category", "type": "keyword"},
    {"id": 12377, "title": "Zombies", "poster_path": "https://image.tmdb.org/t/p/w500/vNVFt6dtcqnI7hqa6LFBUibuFiw.jpg", "media_type": "category", "type": "keyword"},
    {"id": 3133, "title": "Vampires", "poster_path": "https://image.tmdb.org/t/p/w500/2162lAT2MP36MyJd2sttmj5du5T.jpg", "media_type": "category", "type": "keyword"},
]

class CategoryCard(QWidget):
    def __init__(self, data, on_click):
        super().__init__()
        self.data = data
        self.on_click = on_click
        self.setFixedSize(160, 240)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        
        self.img = RoundedImage()
        self.img.setFixedSize(160, 240)
        
        from ui.theme_manager import ThemeManager
        colors = [theme["primary"] for theme in ThemeManager.THEMES.values()]
        # Use a stable injected index to prevent timer interleaving from messing up sequences
        idx = data.get("_color_index", hash(data.get("title", "")) % len(colors))
        c = colors[idx % len(colors)]
        
        self.img.setStyleSheet(f"/* NOTHEME */ background-color: {c}; border-radius: 12px;")
        self._poster_cache_info = None
        self._logo_cache_info = None
        
        if data.get("poster_path"):
            url = data["poster_path"]
            dpr = self.devicePixelRatioF()
            target_size = (int(160 * dpr), int(240 * dpr))
            self._poster_cache_info = (url, target_size[0], target_size[1], dpr)
            cached_pix = get_cached_pixmap(url, target_size[0], target_size[1])
            if cached_pix is not None:
                self.img.setPixmap(cached_pix)
            else:
                loader = ImageLoader(url, target_size=target_size)
                loader.signals.finished_img.connect(self._apply_image)
                get_image_pool().start(loader)
                
        elif data.get("logo_path"):
            url = data["logo_path"]
            dpr = self.devicePixelRatioF()
            target_size = (int(160 * dpr), int(240 * dpr))
            logo_key = f"logo:{url}"
            self._logo_cache_info = (logo_key, target_size[0], target_size[1], dpr)
            cached_logo = get_cached_pixmap(logo_key, target_size[0], target_size[1])
            if cached_logo is not None:
                self.img.setPixmap(cached_logo)
            else:
                loader = ImageLoader(
                    url,
                    logo_compose_spec=(
                        target_size[0],
                        target_size[1],
                        int(120 * dpr),
                        int(120 * dpr),
                        int(-20 * dpr),
                    ),
                )
                loader.signals.finished_img.connect(self._apply_logo)
                get_image_pool().start(loader)
                
        # Overlay gradient for text readability
        self.overlay = QWidget(self.img)
        self.overlay.setFixedSize(160, 240)
        self.overlay.setStyleSheet("""
            QWidget {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(0,0,0,0), stop:0.5 rgba(0,0,0,0.3), stop:1 rgba(0,0,0,0.8));
                border-radius: 12px;
            }
        """)
        
        # Add Title text inside overlay
        lbl = QLabel(data["title"], self.overlay)
        lbl.setStyleSheet("color: white; font-weight: bold; font-size: 16px; background: transparent;")
        lbl.setAlignment(Qt.AlignBottom | Qt.AlignCenter)
        lbl.setWordWrap(True)
        lbl.setGeometry(10, 10, 140, 210) # X, Y, Width, Height

        # Hover highlight overlay (hidden by default)
        self.hover_overlay = QWidget(self.img)
        self.hover_overlay.setFixedSize(160, 240)
        from ui.theme_manager import ThemeManager
        primary = ThemeManager.get_color("primary")
        self.hover_overlay.setStyleSheet(f"""
            QWidget {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(0,0,0,0.6), stop:0.25 rgba(0,0,0,0), stop:0.75 rgba(0,0,0,0), stop:1 rgba(0,0,0,0.6));
                border-radius: 12px;
                border: 2px solid {primary};
            }}
        """)
        self.hover_overlay.hide()
        self.hover_overlay.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hover_overlay.raise_()

        layout.addWidget(self.img)

    def _apply_image(self, img):
        if not img: return
        from PySide6.QtGui import QPixmap
        dpr = self.devicePixelRatioF()
        pixmap = QPixmap.fromImage(img)
        pixmap.setDevicePixelRatio(dpr)
        if self._poster_cache_info:
            url, tw, th, _ = self._poster_cache_info
            put_cached_pixmap(url, tw, th, pixmap)
        self.img.setPixmap(pixmap)
            
    def _apply_logo(self, img):
        if not img or img.isNull(): return
        from PySide6.QtGui import QPixmap
        dpr = self.devicePixelRatioF()
        final_pix = QPixmap.fromImage(img)
        final_pix.setDevicePixelRatio(dpr)
        if self._logo_cache_info:
            logo_key, tw, th, _ = self._logo_cache_info
            put_cached_pixmap(logo_key, tw, th, final_pix)
        self.img.setPixmap(final_pix)

    def enterEvent(self, event):
        self.hover_overlay.show()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hover_overlay.hide()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.on_click(self.data)


class PersonCard(QWidget):
    def __init__(self, data, on_click, card_width=120, card_height=230, img_width=120, img_height=180):
        super().__init__()
        self.data = data
        self.on_click = on_click
        self.img_width = img_width
        self.img_height = img_height
        self.setFixedSize(card_width, card_height)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setAlignment(Qt.AlignCenter)
        
        self.img = RoundedImage()
        self.img.setFixedSize(img_width, img_height)
        self.img.setStyleSheet("background-color: #1A1C23; border-radius: 8px;")
        self._profile_cache_info = None
        if data.get("profile_path"):
            url = data["profile_path"]
            dpr = self.devicePixelRatioF()
            target_size = (int(self.img_width * dpr), int(self.img_height * dpr))
            self._profile_cache_info = (url, target_size[0], target_size[1], dpr)
            cached_pix = get_cached_pixmap(url, target_size[0], target_size[1])
            if cached_pix is not None:
                self.img.setPixmap(cached_pix)
            else:
                loader = ImageLoader(url, target_size=target_size)
                loader.signals.finished_img.connect(self._apply_image)
                get_image_pool().start(loader)

        # Hover highlight overlay on the photo (hidden by default)
        self.hover_overlay = QWidget(self.img)
        self.hover_overlay.setFixedSize(img_width, img_height)
        from ui.theme_manager import ThemeManager
        primary = ThemeManager.get_color("primary")
        self.hover_overlay.setStyleSheet(f"""
            QWidget {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(0,0,0,0.6), stop:0.25 rgba(0,0,0,0), stop:0.75 rgba(0,0,0,0), stop:1 rgba(0,0,0,0.6));
                border-radius: 8px;
                border: 2px solid {primary};
            }}
        """)
        self.hover_overlay.hide()
        self.hover_overlay.setAttribute(Qt.WA_TransparentForMouseEvents)
            
        name = QLabel(data["name"])
        name.setStyleSheet("color: white; font-weight: bold; font-size: 12px;")
        name.setWordWrap(True)
        name.setAlignment(Qt.AlignCenter)
        
        layout.addWidget(self.img)
        layout.addWidget(name)
        layout.addStretch()

    def _apply_image(self, img):
        if not img: return
        from PySide6.QtGui import QPixmap
        dpr = self.devicePixelRatioF()
        pixmap = QPixmap.fromImage(img)
        pixmap.setDevicePixelRatio(dpr)
        if self._profile_cache_info:
            url, tw, th, _ = self._profile_cache_info
            put_cached_pixmap(url, tw, th, pixmap)
        self.img.setPixmap(pixmap)

    def enterEvent(self, event):
        self.hover_overlay.show()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hover_overlay.hide()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.on_click(self.data)


class _DiscoverSectionSignals(QObject):
    finished = Signal(str, list)

class _DiscoverSectionWorker(QRunnable):
    def __init__(self, key: str, fetch_fn):
        super().__init__()
        self.key = key
        self.fetch_fn = fetch_fn
        self.signals = _DiscoverSectionSignals()

    def run(self):
        try:
            results = self.fetch_fn()
        except Exception as e:
            print(f"DiscoverSectionWorker ({self.key}) error: {e}")
            results = []
        try:
            self.signals.finished.emit(self.key, results)
        except RuntimeError:
            pass


class DiscoverPage(QWidget):
    def __init__(self, change_status_callback, on_movie_click_callback, on_person_click_callback, on_view_all_callback):
        super().__init__()
        self.change_status = change_status_callback
        self.on_movie_click = on_movie_click_callback
        self.on_person_click = on_person_click_callback
        self.on_view_all = on_view_all_callback

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)

        # Main Content Scroll Area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none; background: transparent;")
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.content_widget = QWidget()
        self.content_widget.setStyleSheet("background: transparent;")
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(0, 20, 0, 0)

        scroll.setWidget(self.content_widget)
        self.layout.addWidget(scroll)

        self.load_discover_content()

    def clear_layout(self):
        while self.content_layout.count():
            item = self.content_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def on_category_clicked(self, category):
        # We trigger a grid view using on_view_all
        title = category["title"]
        cat_type = category["type"]
        cat_id = category["id"]
        
        if cat_type == "studio":
            params = {"with_companies": str(cat_id), "sort_by": "popularity.desc"}
            fetch_fn = lambda page: tmdb_api.advanced_discover(params, page=page, media_type="movie")
            self.on_view_all(f"{title} Movies", fetch_fn, params)
        elif cat_type == "keyword":
            params = {"with_keywords": str(cat_id), "sort_by": "popularity.desc"}
            fetch_fn = lambda page: tmdb_api.advanced_discover(params, page=page, media_type="movie")
            self.on_view_all(f"'{title}' Movies", fetch_fn, params)

    def _build_hardcoded_carousel(self, title, data, renderer):
        from ui.components import HorizontalCarousel
        def fetch_all(page=1):
            return data if page == 1 else []
            
        # Inject stable color index to prevent async rendering clashes
        for i, item in enumerate(data):
            item["_color_index"] = i
            
        car = HorizontalCarousel(
            title,
            data[:10],
            renderer,
            lambda: self.on_view_all(title, fetch_all, None, renderer, False)
        )
        return car

    def load_discover_content(self):
        self.clear_layout()
        
        # 1. Studios
        studios_car = self._build_hardcoded_carousel("Iconic Studios", POPULAR_STUDIOS, lambda d: CategoryCard(d, self.on_category_clicked))
        self.content_layout.addWidget(studios_car)
        
        # 2. Keywords
        keywords_car = self._build_hardcoded_carousel("Trending Themes", POPULAR_KEYWORDS, lambda d: CategoryCard(d, self.on_category_clicked))
        self.content_layout.addWidget(keywords_car)

        # 3. Trending People Placeholder
        self.people_placeholder = QWidget()
        self.content_layout.addWidget(self.people_placeholder)
        
        self.content_layout.addStretch()

        # Fetch trending people
        worker = _DiscoverSectionWorker("people", tmdb_api.get_trending_people)
        worker.signals.finished.connect(self._on_people_loaded)
        QThreadPool.globalInstance().start(worker)

    def _on_people_loaded(self, key, data):
        if not data:
            return
            
        from ui.components import HorizontalCarousel
        import tmdb_api
        
        renderer = lambda d: PersonCard(d, lambda p: self.on_person_click(p["id"]))
        
        people_car = HorizontalCarousel(
            "Trending People",
            data[:10],
            renderer,
            lambda: self.on_view_all("Trending People", tmdb_api.get_trending_people, None, renderer, False)
        )
            
        idx = self.content_layout.indexOf(self.people_placeholder)
        if idx != -1:
            self.content_layout.removeWidget(self.people_placeholder)
            self.people_placeholder.deleteLater()
            self.content_layout.insertWidget(idx, people_car)

    def refresh_carousels(self):
        # Category cards don't have status, but if we add anything, we can refresh it here
        pass
