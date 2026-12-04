"""AppData JSON configuration cache (replaces SQLite settings/movies.db)."""

import json
import os
import shutil
import sys
import threading
import time

APP_DATA_DIR = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "CinemaPy")
os.makedirs(APP_DATA_DIR, exist_ok=True)

SETTINGS_PATH = os.path.join(APP_DATA_DIR, "settings.json")
APPDATA_ENV_PATH = os.path.join(APP_DATA_DIR, ".env")

_lock = threading.Lock()
_cache: dict | None = None
_load_unreadable: bool = False


def reset_cache() -> None:
    global _cache, _load_unreadable
    with _lock:
        _cache = None
        _load_unreadable = False


def _read_appdata_env_key(key: str) -> str | None:
    if not os.path.exists(APPDATA_ENV_PATH):
        return None
    try:
        with open(APPDATA_ENV_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == key:
                    val = v.strip().strip("'\"")
                    return val or None
    except OSError:
        pass
    return None


def _read_settings_from_disk() -> tuple[dict, bool]:
    """Read settings.json with brief retries for transient Windows sharing locks.

    Returns (data_dict, readable_ok).
    """
    if not os.path.exists(SETTINGS_PATH):
        return {}, True

    last_os_err = None
    for attempt in range(5):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            return (loaded if isinstance(loaded, dict) else {}), True
        except OSError as exc:
            last_os_err = exc
            time.sleep(0.02 * (attempt + 1))
        except json.JSONDecodeError:
            # Preserve corrupt settings file once for recovery instead of discarding silently.
            try:
                if os.path.getsize(SETTINGS_PATH) > 0:
                    shutil.copy2(SETTINGS_PATH, SETTINGS_PATH + ".bak")
            except OSError:
                pass
            return {}, True
        except Exception:
            return {}, False

    if last_os_err is not None:
        print(f"Warning: could not read {SETTINGS_PATH}: {last_os_err}")
    return {}, False


def _load_unlocked() -> dict:
    global _cache, _load_unreadable
    if _cache is not None and not _load_unreadable:
        return _cache

    data, readable_ok = _read_settings_from_disk()
    if not readable_ok:
        _load_unreadable = True
        return {}

    _load_unreadable = False

    # One-time migration from AppData .env if present
    if not data.get("tmdb_api_key"):
        legacy_key = _read_appdata_env_key("TMDB_API_KEY")
        if legacy_key:
            data["tmdb_api_key"] = legacy_key
            _cache = data
            _save_unlocked(data)
            return _cache

    _cache = data
    return _cache


def _save_unlocked(data: dict) -> None:
    global _cache, _load_unreadable
    os.makedirs(APP_DATA_DIR, exist_ok=True)
    if _load_unreadable and os.path.exists(SETTINGS_PATH):
        disk_data, readable_ok = _read_settings_from_disk()
        if not readable_ok:
            # Never clobber an existing settings file that could not be read.
            return
        merged = dict(disk_data)
        merged.update(data)
        data = merged
        _cache = data
        _load_unreadable = False

    tmp_path = f"{SETTINGS_PATH}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(5):
            try:
                os.replace(tmp_path, SETTINGS_PATH)
                return
            except OSError:
                if attempt == 4:
                    raise
                time.sleep(0.02 * (attempt + 1))
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def get_setting(key: str, default=None):
    with _lock:
        data = _load_unlocked()
        return data.get(key, default)


def set_setting(key: str, value) -> None:
    with _lock:
        data = _load_unlocked()
        data[key] = value
        _save_unlocked(data)


def delete_setting(key: str) -> None:
    with _lock:
        data = _load_unlocked()
        if key in data:
            del data[key]
            _save_unlocked(data)


def update_settings(mapping: dict) -> None:
    with _lock:
        data = _load_unlocked()
        data.update(mapping)
        _save_unlocked(data)


def find_ffmpeg() -> str | None:
    """Locate ffmpeg binary (bundled PyInstaller dir first, then app dirs, then PATH)."""
    exe_names = ("ffmpeg.exe", "ffmpeg") if os.name == "nt" else ("ffmpeg",)
    candidate_dirs: list[str] = []

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate_dirs.extend([meipass, os.path.join(meipass, "bin")])

    exe_dir = os.path.dirname(sys.executable) if sys.executable else ""
    if exe_dir:
        candidate_dirs.extend([exe_dir, os.path.join(exe_dir, "bin"), os.path.join(exe_dir, "ffmpeg")])

    proj_dir = os.path.dirname(os.path.abspath(__file__))
    candidate_dirs.extend([
        proj_dir,
        os.path.join(proj_dir, "bin"),
        os.path.join(proj_dir, "vendor", "ffmpeg"),
        os.path.join(proj_dir, "vendor", "ffmpeg", "bin"),
        os.getcwd(),
    ])

    for directory in candidate_dirs:
        if not directory:
            continue
        for name in exe_names:
            candidate = os.path.join(directory, name)
            if os.path.isfile(candidate):
                return candidate

    return shutil.which("ffmpeg")
