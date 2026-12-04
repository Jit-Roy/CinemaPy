from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QScrollArea
from PySide6.QtCore import Qt, QTimer, QRunnable, QThreadPool, Signal, QObject
from ui.movie_card import MovieCard
from ui.components import FlowLayout, ResizableScrollArea
from ui.movie_grid_view import VirtualizedCardGrid

class _GridFetchWorkerSignals(QObject):
    finished = Signal(list)

class _GridFetchWorker(QRunnable):
    def __init__(self, fetch_func, current_page):
        super().__init__()
        self.fetch_func = fetch_func
        self.current_page = current_page
        self.signals = _GridFetchWorkerSignals()

    def run(self):
        try:
            movies = self.fetch_func(self.current_page)
            self.signals.finished.emit(movies if movies else [])
        except Exception:
            self.signals.finished.emit([])

class GridPage(QWidget):
    def __init__(self, go_back_callback, change_status_callback, on_click_callback):
        super().__init__()
        self.go_back = go_back_callback
        self.change_status = change_status_callback
        self.on_click = on_click_callback
        
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        
        # Header with back button
        back_btn = QPushButton("←")
        back_btn.setFixedSize(40, 40)
        back_btn.setCursor(Qt.PointingHandCursor)
        from ui.theme_manager import ThemeManager
        primary = ThemeManager.get_color("primary")
        back_btn.setStyleSheet(f"""
            QPushButton {{ background-color: transparent; color: white; font-weight: bold; font-size: 28px; border: none; }}
            QPushButton:hover {{ color: {primary}; }}
        """)
        back_btn.clicked.connect(self.go_back)

        from ui.components import create_page_header, primary_cta_style
        header_layout, self.title_label = create_page_header("", left_widget=back_btn)
        self.layout.addLayout(header_layout)
        
        # ── Filter bar slot ──────────────────────────────────────────────────────
        # We DON'T create a filter bar here. Instead, load_grid() creates a brand
        # new DiscoverFilterBar for every grid context, so there is zero shared
        # state between different grid views.
        self.filter_bar = None          # holds the current bar (or None)
        self._filter_bar_index = 1      # layout index where the bar is inserted
        
        self.content_widget = QWidget()
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(0,0,0,0)
        
        self.flow_container = QWidget()
        self.flow_layout = FlowLayout()
        self.flow_container.setLayout(self.flow_layout)
        self.content_layout.addWidget(self.flow_container)
        
        def _make_load_more_btn(margin_v: int) -> QPushButton:
            btn = QPushButton("Load More")
            btn.setStyleSheet(
                primary_cta_style(
                    primary,
                    radius=15,
                    pad_v=10,
                    pad_h=30,
                    font_size="16px",
                    font_weight="bold",
                    margin_v=margin_v,
                )
            )
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(self.load_next_page)
            btn.hide()
            return btn

        self.load_more_btn = _make_load_more_btn(20)
        self.content_layout.addWidget(self.load_more_btn, 0, Qt.AlignCenter)
        self.content_layout.addStretch()
        
        self.scroll = ResizableScrollArea(self.flow_layout)
        self.scroll.setWidget(self.content_widget)
        self.layout.addWidget(self.scroll)

        self.virtual_grid = VirtualizedCardGrid(self.change_status, self.on_click)
        self.virtual_grid.hide()
        self.layout.addWidget(self.virtual_grid)

        self.virtual_load_more_btn = _make_load_more_btn(10)
        self.layout.addWidget(self.virtual_load_more_btn, 0, Qt.AlignCenter)

        self._use_virtual = True
        
        self.current_page = 1
        self.fetch_func = None
        
        from ui.theme_manager import ThemeManager
        ThemeManager.apply_theme_to_widget(self)
        
    def _replace_filter_bar(self, show_filter_bar, initial_params):
        """Destroy the old filter bar (if any) and create a fresh one for this grid context."""
        # Remove and delete the old filter bar
        if self.filter_bar is not None:
            self.layout.removeWidget(self.filter_bar)
            self.filter_bar.hide()
            self.filter_bar.deleteLater()
            self.filter_bar = None

        if not show_filter_bar:
            return

        from ui.components import DiscoverFilterBar
        import tmdb_api

        # Brand new instance — zero memory of any previous search
        bar = DiscoverFilterBar(track_global_state=False)
        
        m_type = getattr(self, "current_media_type", "movie")
        if m_type not in ["movie", "tv"]:
            m_type = "movie"
            
        bar.populate_genres(tmdb_api.get_genres(m_type))
        bar.populate_languages(tmdb_api.get_languages())
        bar.populate_countries(tmdb_api.get_countries())
        bar.set_params(initial_params if initial_params else {})
        bar.signals.filters_applied.connect(self.apply_new_filters)

        # Insert at position 1 (after the header layout)
        self.layout.insertWidget(self._filter_bar_index, bar)
        self.filter_bar = bar

    def clear_grid(self):
        self.flow_layout.clear()
        self.virtual_grid.clear_items()

    def _active_load_more_btn(self):
        return self.virtual_load_more_btn if getattr(self, "_use_virtual", False) else self.load_more_btn

    def load_grid(self, title, fetch_func, initial_params=None, card_renderer=None, show_filter_bar=True, media_type="movie"):
        self.current_title = title
        self.initial_params = initial_params
        self.show_filter_bar = show_filter_bar
        self._grid_media_type = media_type          # needed for rebuilding advanced_discover
        self.title_label.setText(title)
        self.clear_grid()
        self.seen_movie_ids = set()
        self.current_page = 1
        self.fetch_func = fetch_func
        self._original_fetch_func = fetch_func  # ── Save original source of truth
        self._current_show_me = None             # ── No filter initially
        self.card_renderer = card_renderer
        self._use_virtual = card_renderer is None

        if self._use_virtual:
            self.scroll.hide()
            self.load_more_btn.hide()
            self.virtual_grid.show()
            self.virtual_load_more_btn.show()
        else:
            self.virtual_grid.hide()
            self.virtual_load_more_btn.hide()
            self.scroll.show()
            self.load_more_btn.show()

        # Create a fresh, isolated filter bar for this grid context
        self._replace_filter_bar(show_filter_bar, initial_params)

        self.load_next_page()
        
    def apply_new_filters(self, params):
        """
        Two modes:

        1. Discover-based grids (initial_params is set — A24, Marvel, filmography, etc.)
           Rebuild fetch_func using advanced_discover with the FULL new params so that
           date-range, genre, rating AND show_me all work correctly.

        2. Custom-fetch grids (initial_params is None — Similar Movies, Recommendations)
           The underlying API doesn't support generic discover params, so only wrap
           _original_fetch_func with a stateful show_me filter.
        """
        import tmdb_api
        show_me = params.get("show_me")
        if show_me in ("unseen", "unseen_unwishlisted") and not tmdb_api.is_account_connected():
            show_me = None
        self._current_show_me = show_me

        if self.initial_params is not None:
            # ── Discover-based grid ─────────────────────────────────────────
            # advanced_discover handles all three show_me values internally
            # (via its accumulator loop for unseen/unseen_unwishlisted),
            # so we just rebuild with the full emitted params.
            import tmdb_api
            fetch_params   = params.copy()
            media_type     = self._grid_media_type
            self.fetch_func = lambda page, _fp=fetch_params, _mt=media_type: \
                tmdb_api.advanced_discover(_fp, page=page, media_type=_mt)
            # Update _original_fetch_func so subsequent filter changes also work
            self._original_fetch_func = self.fetch_func

        elif getattr(self, "_grid_media_type", "") == "mixed":
            # ── Mixed-Media Grid (Local Filtering Engine) ───────────────────
            original = self._original_fetch_func
            
            show_me = show_me or "all"
            with_genres = params.get("with_genres", "")
            genre_set = {int(x) for x in with_genres.split(",") if x.isdigit()} if with_genres else set()
            without_genres = params.get("without_genres", "")
            excluded_genre_set = {int(x) for x in without_genres.split(",") if x.isdigit()} if without_genres else set()
                
            min_year = params.get("primary_release_date.gte")
            max_year = params.get("primary_release_date.lte")
            min_rating = params.get("vote_average.gte")
            sort_by = params.get("sort_by", "popularity.desc")
            target_lang = params.get("with_original_language")
            target_country = params.get("with_origin_country")
            
            # Fetch all items from the original fetch_func (fast from cache)
            all_items = []
            page = 1
            while True:
                raw = original(page)
                if not raw: break
                all_items.extend(raw)
                page += 1
                if page > 50: break # Safety limit
                    
            filtered = []
            for m in all_items:
                st = m.get("status")
                if show_me == "unseen" and st == "watched": continue
                if show_me == "unseen_unwishlisted" and st in ("watched", "watch_later"): continue
                
                if genre_set:
                    m_genres = set(m.get("genre_ids") or [])
                    if not m_genres.intersection(genre_set): continue
                if excluded_genre_set:
                    m_genres = set(m.get("genre_ids") or [])
                    if m_genres.intersection(excluded_genre_set): continue
                        
                if target_lang and m.get("original_language") != target_lang:
                    continue
                    
                if target_country:
                    m_countries = m.get("origin_country") or []
                    if isinstance(m_countries, str):
                        m_countries = [m_countries]
                    if target_country not in m_countries:
                        continue
                        
                date_str = m.get("release_date") or m.get("first_air_date") or ""
                if min_year and date_str < min_year: continue
                if max_year and date_str > max_year: continue
                
                if min_rating is not None:
                    try:
                        val = m.get("vote_average")
                        if float(val if val is not None else 0) < float(min_rating): continue
                    except (ValueError, TypeError):
                        pass
                        
                filtered.append(m)
                
            rev = sort_by.endswith(".desc")
            if sort_by.startswith("vote_average"):
                filtered.sort(key=lambda x: float(x.get("vote_average") or 0), reverse=rev)
            elif sort_by.startswith("primary_release_date"):
                filtered.sort(key=lambda x: x.get("release_date") or x.get("first_air_date") or "", reverse=rev)
            else:
                filtered.sort(key=lambda x: float(x.get("popularity") or 0), reverse=rev)
                
            def local_fetch(p, items=filtered):
                start = (p - 1) * 20
                return items[start:start+20]
                
            self.fetch_func = local_fetch

        else:
            # ── Custom-fetch grid ────────────────────────────────────────────
            # Restore the original fetch_func, then optionally wrap with
            # stateful local filters unsupported by the source endpoint.
            self.fetch_func = self._original_fetch_func

            with_genres = params.get("with_genres", "")
            genre_set = {int(x) for x in str(with_genres).split(",") if x.isdigit()} if with_genres else set()
            without_genres = params.get("without_genres", "")
            excluded_genre_set = {int(x) for x in str(without_genres).split(",") if x.isdigit()} if without_genres else set()
            min_year = params.get("primary_release_date.gte")
            max_year = params.get("primary_release_date.lte")
            min_rating = params.get("vote_average.gte")
            sort_by = params.get("sort_by", "popularity.desc")
            target_lang = params.get("with_original_language")
            target_country = params.get("with_origin_country")

            if (
                (show_me and show_me != "all")
                or genre_set
                or excluded_genre_set
                or min_year
                or max_year
                or min_rating is not None
                or target_lang
                or target_country
                or sort_by != "popularity.desc"
            ):
                original    = self._original_fetch_func
                PAGE_SIZE   = 20
                MAX_FETCHES = 15
                # Fresh state dict per filter application — never shared between closures
                state = {"api_page": 1, "buffer": [], "done": False}

                def filtered_fetch(
                    page,
                    _show_me=show_me,
                    _orig=original,
                    _s=state,
                    _genres=genre_set,
                    _excluded=excluded_genre_set,
                    _lang=target_lang,
                    _country=target_country,
                    _date_gte=min_year,
                    _date_lte=max_year,
                    _rating=min_rating,
                ):
                    # Always reset on page 1 (filter was just re-applied)
                    if page == 1:
                        _s["api_page"] = 1
                        _s["buffer"]   = []
                        _s["done"]     = False

                    fetches = 0
                    while len(_s["buffer"]) < PAGE_SIZE and not _s["done"] and fetches < MAX_FETCHES:
                        raw = _orig(_s["api_page"])
                        _s["api_page"] += 1
                        fetches += 1

                        if not raw:
                            _s["done"] = True
                            break
                        if len(raw) < PAGE_SIZE:
                            _s["done"] = True

                        kept = []
                        for item in raw:
                            if _show_me == "unseen" and item.get("status") == "watched":
                                continue
                            if _show_me == "unseen_unwishlisted" and item.get("status") in ("watched", "watch_later"):
                                continue

                            item_genres = {int(x) for x in (item.get("genre_ids") or []) if str(x).isdigit()}
                            if _genres and not item_genres.intersection(_genres):
                                continue
                            if _excluded and item_genres.intersection(_excluded):
                                continue

                            if _lang and item.get("original_language") != _lang:
                                continue

                            item_countries = item.get("origin_country") or []
                            if isinstance(item_countries, str):
                                item_countries = [item_countries]
                            if _country and _country not in item_countries:
                                continue

                            item_date = item.get("release_date") or item.get("first_air_date") or ""
                            if _date_gte and item_date < _date_gte:
                                continue
                            if _date_lte and item_date > _date_lte:
                                continue

                            if _rating is not None:
                                try:
                                    if float(item.get("vote_average") or 0) < float(_rating):
                                        continue
                                except (ValueError, TypeError):
                                    continue
                            kept.append(item)

                        _s["buffer"].extend(kept)

                    out          = _s["buffer"][:PAGE_SIZE]
                    _s["buffer"] = _s["buffer"][PAGE_SIZE:]
                    return out

                filtered_items = filtered_fetch(1)
                while filtered_items:
                    next_items = filtered_fetch(2)
                    if not next_items:
                        break
                    filtered_items.extend(next_items)

                reverse = sort_by.endswith(".desc")
                if sort_by.startswith("vote_average"):
                    filtered_items.sort(key=lambda x: float(x.get("vote_average") or 0), reverse=reverse)
                elif sort_by.startswith("primary_release_date"):
                    filtered_items.sort(
                        key=lambda x: x.get("release_date") or x.get("first_air_date") or "",
                        reverse=reverse,
                    )
                else:
                    filtered_items.sort(key=lambda x: float(x.get("popularity") or 0), reverse=reverse)

                def local_fetch(page, items=filtered_items):
                    start = (page - 1) * PAGE_SIZE
                    return items[start:start + PAGE_SIZE]

                self.fetch_func = local_fetch

        query = params.get("query")
        if query:
            self.current_title = f"Search Results: '{query}'"
        elif self.current_title.startswith("Search Results"):
            # Query was cleared — title is stale, reset to neutral
            self.current_title = "Discover Results"
        self.title_label.setText(self.current_title)
        self.clear_grid()
        self.seen_movie_ids = set()
        self.current_page = 1
        self._active_load_more_btn().show()
        self.load_next_page()

    def load_next_page(self):
        if not self.fetch_func: return
        btn = self._active_load_more_btn()
        btn.setText("Loading...")
        btn.setEnabled(False)

        worker = _GridFetchWorker(self.fetch_func, self.current_page)
        worker.signals.finished.connect(self._on_page_loaded)
        QThreadPool.globalInstance().start(worker)

    def _on_page_loaded(self, movies):
        btn = self._active_load_more_btn()
        btn.setText("Load More")
        btn.setEnabled(True)

        if not movies:
            btn.hide()
            return

        self._last_batch_size = len(movies)
        if getattr(self, "_use_virtual", False):
            new_items = []
            for movie in movies:
                movie_id = movie.get("id")
                if movie_id in getattr(self, "seen_movie_ids", set()):
                    continue
                if hasattr(self, "seen_movie_ids"):
                    self.seen_movie_ids.add(movie_id)
                new_items.append({"kind": "movie", "data": movie})
            self.virtual_grid.append_items(new_items)
            self.current_page += 1
            if self._last_batch_size < 20:
                btn.hide()
            return

        self._pending_grid_items = movies
        self._render_chunk()
        
    def _render_chunk(self):
        if not hasattr(self, '_pending_grid_items') or not self._pending_grid_items:
            self.current_page += 1
            self.flow_layout.reflow(self.scroll.viewport().width())
            return
            
        chunk = self._pending_grid_items[:4]
        self._pending_grid_items = self._pending_grid_items[4:]
        
        for movie in chunk:
            movie_id = movie.get("id")
            if movie_id in getattr(self, "seen_movie_ids", set()):
                continue
            if hasattr(self, "seen_movie_ids"):
                self.seen_movie_ids.add(movie_id)
                
            if getattr(self, 'card_renderer', None):
                self.flow_layout.add_widget(self.card_renderer(movie))
            else:
                self.flow_layout.add_widget(MovieCard(movie, self.change_status, self.on_click))
            
        if self._pending_grid_items:
            QTimer.singleShot(5, self._render_chunk)
        else:
            self.current_page += 1
            self.flow_layout.reflow(self.scroll.viewport().width())
            if getattr(self, '_last_batch_size', 20) < 20:
                self.load_more_btn.hide()

    def refresh_status(self):
        # Update UI of all MovieCards in the grid to reflect fresh DB status
        import tmdb_api
        from ui.movie_card import MovieCard

        # We need to fetch the latest db status
        db_cache = tmdb_api._get_db_status_map()

        if getattr(self, "_use_virtual", False):
            self.virtual_grid.refresh_status(db_cache)
            return

        # Iterate over widgets in flow_layout
        for i in range(self.flow_layout.count()):
            item = self.flow_layout.itemAt(i)
            if item and item.widget():
                widget = item.widget()
                if isinstance(widget, MovieCard):
                    # Inject the latest status
                    movie_id = widget.movie_data.get("id")
                    m_type = widget.movie_data.get("media_type", "movie")
                    widget.movie_data["status"] = db_cache.get(f"{m_type}_{movie_id}")
                    widget.update_buttons()
