from ui.movie_grid_view import BaseLibraryPage


class CollectionPage(BaseLibraryPage):
    def __init__(self, change_status_callback, on_movie_click_callback):
        super().__init__(
            list_status="watched",
            default_title="My Collection",
            series_prefix="Collection",
            noun="Collection",
            empty_verb="Discover {media} and mark them as watched!",
            change_status_callback=change_status_callback,
            on_movie_click_callback=on_movie_click_callback,
        )

