import sys
import os
import ctypes

if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w')

from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon
from PySide6.QtCore import QThreadPool, QTimer
from ui.theme_manager import ThemeManager
from ui.main_window import MainWindow


def _sync_icon_if_needed(src: str, dst: str) -> bool:
    if not os.path.exists(src):
        return False
    if (
        os.path.exists(dst)
        and os.path.getsize(src) == os.path.getsize(dst)
        and abs(os.path.getmtime(src) - os.path.getmtime(dst)) < 1.0
    ):
        return False
    import shutil
    shutil.copy2(src, dst)
    return True


def main():
    if getattr(sys, 'frozen', False):
        base_dir = sys._MEIPASS
    else:
        base_dir = os.path.dirname(os.path.abspath(__file__))

    # Global AppData Setup
    app_data_dir = os.path.join(os.getenv('LOCALAPPDATA', os.path.expanduser('~')), 'CinemaPy')
    os.makedirs(app_data_dir, exist_ok=True)

    # Copy assets to AppData if they don't exist
    target_assets_dir = os.path.join(app_data_dir, 'assets')
    if not os.path.exists(target_assets_dir):
        source_assets_dir = os.path.join(base_dir, 'assets')
        if os.path.exists(source_assets_dir):
            import shutil
            shutil.copytree(source_assets_dir, target_assets_dir)

    # Ensure app icon files exist in AppData without rewriting on every launch
    try:
        icons_dst_dir = os.path.join(app_data_dir, 'assets', 'icons')
        os.makedirs(icons_dst_dir, exist_ok=True)
        ico_updated = False
        for icon_name in ('app_icon.svg', 'app_icon.ico', 'app_icon.png', 'cinemapy_title.svg'):
            updated = _sync_icon_if_needed(
                os.path.join(base_dir, 'assets', 'icons', icon_name),
                os.path.join(icons_dst_dir, icon_name),
            )
            if icon_name == 'app_icon.ico' and updated:
                ico_updated = True
        if ico_updated and sys.platform == 'win32':
            ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass

    # Set the working directory to AppData so SVGs and downloads_history map there
    os.chdir(app_data_dir)

    # Setting AppUserModelID globally BEFORE QApplication fixes the Windows 11
    # taskbar click-to-minimize bug by properly syncing the process HWND group,
    # while retaining the 0ms icon load because it happens before Qt initializes.
    myappid = 'CinemaPy.app.1.0'
    try:
        # Only set this manually if running from Python.
        # Setting it in a compiled .exe detaches it from the embedded executable icon!
        if not getattr(sys, 'frozen', False):
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
    except Exception:
        pass

    app = QApplication(sys.argv)

    basedir = Path(__file__).resolve().parent
    abs_icon = str(basedir / "assets" / "icons" / "app_icon.ico")
    app.setWindowIcon(QIcon(abs_icon))

    # Bound global API worker threads cleanly (images use dedicated 10-thread pool)
    QThreadPool.globalInstance().setMaxThreadCount(16)

    # Load theme (skips SVG disk rewriting when unchanged)
    ThemeManager.load_theme()

    # Base global styles
    app.setStyleSheet("""
        QMainWindow { background-color: #0A0B10; }
        QWidget { font-family: 'Inter', 'Segoe UI', Arial, sans-serif; font-size: 14px; color: #FFFFFF; }
    """)

    window = MainWindow()
    window.setWindowIcon(QIcon(abs_icon))
    window.show()

    # Defer non-visual warmups (Start Menu shortcut + metadata prefetch) until after first frame
    def _post_show_init():
        if sys.platform == 'win32':
            try:
                from ui.win32_utils import apply_big_taskbar_icon, hide_titlebar_icon, setup_windows_identity
                if not getattr(sys, 'frozen', False):
                    setup_windows_identity(window, myappid, abs_icon, display_name="CinemaPy")
                else:
                    hwnd = int(window.winId())
                    apply_big_taskbar_icon(hwnd, abs_icon)
                    hide_titlebar_icon(hwnd)
            except Exception as e:
                print(f"Failed to setup windows identity: {e}")

        from PySide6.QtCore import QRunnable
        class PrefetchWorker(QRunnable):
            def run(self):
                import tmdb_api
                try:
                    if tmdb_api.is_account_connected():
                        tmdb_api._get_db_status_map()
                except Exception:
                    pass
                for fn, kw in (
                    (tmdb_api.get_genres, {"media_type": "movie"}),
                    (tmdb_api.get_genres, {"media_type": "tv"}),
                    (tmdb_api.get_languages, {}),
                    (tmdb_api.get_countries, {}),
                ):
                    try:
                        fn(**kw)
                    except Exception:
                        pass
        QThreadPool.globalInstance().start(PrefetchWorker())

        def _prune_cache():
            from ui.movie_card import get_image_pool, prune_disk_cache
            class _PruneWorker(QRunnable):
                def run(self):
                    prune_disk_cache()
            get_image_pool().start(_PruneWorker())

        QTimer.singleShot(3000, _prune_cache)

    QTimer.singleShot(0, _post_show_init)

    sys.exit(app.exec())

if __name__ == "__main__":
    main()
