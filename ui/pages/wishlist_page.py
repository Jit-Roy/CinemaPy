from ui.movie_grid_view import BaseLibraryPage


class WishlistPage(BaseLibraryPage):
    def __init__(self, change_status_callback, on_movie_click_callback):
        super().__init__(
            list_status="watch_later",
            default_title="My Wishlist",
            series_prefix="Wishlist",
            noun="Wishlist",
            empty_verb="Add {media} to watch them later!",
            change_status_callback=change_status_callback,
            on_movie_click_callback=on_movie_click_callback,
        )

