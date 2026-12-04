from concurrent.futures import ThreadPoolExecutor
import json
import os
import threading
import time
import config_store
import net_client

TMDB_API_KEY = (config_store.get_setting("tmdb_api_key") or "").strip() or None
TMDB_SESSION_ID = (config_store.get_setting("tmdb_session_id") or "").strip() or None
TMDB_ACCOUNT_ID = config_store.get_setting("tmdb_account_id")
TMDB_USERNAME = config_store.get_setting("tmdb_username")
BASE_URL = "https://api.tmdb.org/3"
IMAGE_BASE_URL = "https://image.tmdb.org/t/p/w500"
BACKDROP_BASE_URL = "https://image.tmdb.org/t/p/w1280"

def get_api_key():
    return TMDB_API_KEY

def is_account_connected() -> bool:
    return bool(TMDB_API_KEY and TMDB_SESSION_ID and TMDB_ACCOUNT_ID)

def is_session_expired() -> bool:
    return _session_expired

def get_account_username() -> str | None:
    return TMDB_USERNAME

def set_api_key(new_key):
    global TMDB_API_KEY, TMDB_SESSION_ID, TMDB_ACCOUNT_ID, TMDB_USERNAME, _session_expired
    new_key = (new_key or "").strip()
    old_key = TMDB_API_KEY
    TMDB_API_KEY = new_key
    config_store.set_setting("tmdb_api_key", new_key)

    if old_key and new_key != old_key:
        # TMDB sessions are bound to the API key that created them.
        TMDB_SESSION_ID = None
        TMDB_ACCOUNT_ID = None
        TMDB_USERNAME = None
        _session_expired = False
        config_store.update_settings({
            "tmdb_session_id": None,
            "tmdb_account_id": None,
            "tmdb_username": None,
        })

    _search_cache.clear()
    _details_cache.clear()
    invalidate_db_cache(clear_account_items=True)

# ---------------------------------------------------------------------------
# Per-session caches, 7-day metadata disk cache & TMDB Account State
# ---------------------------------------------------------------------------
_META_TTL_SECONDS = 7 * 24 * 60 * 60
_META_DETAILS_MAX = 1000
_search_cache = {}
_details_cache = {}          # movie_id / tv_{id} -> full details dict
_person_credits_cache = {}
_db_status_cache = None      # None means "dirty / needs sync"
_account_items = None        # {"watched": [...], "watch_later": [...]}
_series_cache = {}           # ("movie"|"tv", id) -> series_name
_meta_mem_cache = {}         # key -> (ts, data) for genres/languages/countries
_session_expired = False
_meta_disk_cache = None      # lazy-loaded {"details": {}, "meta": {}}
_meta_disk_dirty = False
_cache_lock = threading.Lock()
_meta_lock = threading.Lock()
_meta_disk_lock = threading.Lock()
_account_lock = threading.Lock()


def _meta_cache_path() -> str:
    return os.path.join(config_store.APP_DATA_DIR, "meta_cache.json")


def _load_meta_disk_cache() -> dict:
    """Lazily read 7-day metadata cache on first use (never during app startup)."""
    global _meta_disk_cache, _meta_disk_dirty
    with _meta_disk_lock:
        if _meta_disk_cache is not None:
            return _meta_disk_cache
        cache = {"details": {}, "meta": {}}
        path = _meta_cache_path()
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    if isinstance(loaded.get("details"), dict):
                        cache["details"] = loaded["details"]
                    if isinstance(loaded.get("meta"), dict):
                        cache["meta"] = loaded["meta"]
            except (OSError, ValueError, TypeError):
                pass
        _meta_disk_cache = cache
        _meta_disk_dirty = False
        return _meta_disk_cache


def _flush_meta_disk_cache(force: bool = False) -> None:
    global _meta_disk_dirty
    with _meta_disk_lock:
        if _meta_disk_cache is None or (not force and not _meta_disk_dirty):
            return
        details = _meta_disk_cache.setdefault("details", {})
        now = time.time()
        # Prune expired entries first, then enforce size cap
        expired_keys = [
            k for k, v in details.items()
            if not isinstance(v, dict) or (now - float(v.get("ts", 0))) >= _META_TTL_SECONDS
        ]
        for k in expired_keys:
            details.pop(k, None)
        while len(details) > _META_DETAILS_MAX:
            try:
                details.pop(next(iter(details)))
            except (RuntimeError, StopIteration, KeyError):
                break
        path = _meta_cache_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp_path = f"{path}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(_meta_disk_cache, f)
            os.replace(tmp_path, path)
            _meta_disk_dirty = False
        except OSError:
            pass


def _get_disk_detail(cache_key: str) -> dict | None:
    global _meta_disk_dirty
    cache = _load_meta_disk_cache()
    with _meta_disk_lock:
        entry = cache["details"].get(cache_key)
        if not isinstance(entry, dict):
            return None
        ts = float(entry.get("ts", 0))
        if (time.time() - ts) >= _META_TTL_SECONDS:
            cache["details"].pop(cache_key, None)
            _meta_disk_dirty = True
            return None
        data = entry.get("data")
        if not isinstance(data, dict):
            return None
        # LRU touch within disk dict
        cache["details"].pop(cache_key, None)
        cache["details"][cache_key] = entry
        return dict(data)


def _put_disk_detail(cache_key: str, data: dict, persist: bool = True) -> None:
    global _meta_disk_dirty
    cache = _load_meta_disk_cache()
    clean = dict(data)
    clean.pop("status", None)
    with _meta_disk_lock:
        details = cache["details"]
        if cache_key in details:
            details.pop(cache_key)
        details[cache_key] = {"ts": time.time(), "data": clean}
        while len(details) > _META_DETAILS_MAX:
            try:
                details.pop(next(iter(details)))
            except (RuntimeError, StopIteration, KeyError):
                break
        _meta_disk_dirty = True
    if persist:
        _flush_meta_disk_cache()


def _get_disk_meta(meta_key: str):
    global _meta_disk_dirty
    cache = _load_meta_disk_cache()
    with _meta_disk_lock:
        entry = cache["meta"].get(meta_key)
        if not isinstance(entry, dict):
            return None
        if (time.time() - float(entry.get("ts", 0))) >= _META_TTL_SECONDS:
            cache["meta"].pop(meta_key, None)
            _meta_disk_dirty = True
            return None
        return entry.get("data")


def _put_disk_meta(meta_key: str, data) -> None:
    global _meta_disk_dirty
    cache = _load_meta_disk_cache()
    with _meta_disk_lock:
        cache["meta"][meta_key] = {"ts": time.time(), "data": data}
        _meta_disk_dirty = True
    _flush_meta_disk_cache()


_SESSION_AUTH_STATUS_CODES = {3, 14, 17, 36}


def _extract_tmdb_status_code(body: bytes | None) -> int | None:
    if not body:
        return None
    try:
        parsed = json.loads(body.decode("utf-8", errors="ignore"))
        if isinstance(parsed, dict) and parsed.get("status_code") is not None:
            return int(parsed["status_code"])
    except Exception:
        pass
    return None


def _confirm_session_expired(exc: net_client.HTTPError) -> bool:
    """Verify via TMDB error code and GET /account before wiping saved session credentials."""
    if not TMDB_API_KEY or not TMDB_SESSION_ID:
        return False

    code = _extract_tmdb_status_code(getattr(exc, "body", b""))
    if code == 7:
        # Invalid API key is not a revoked user session; keep saved session intact.
        return False
    if code is not None and code not in _SESSION_AUTH_STATUS_CODES:
        return False

    try:
        acct = net_client.get_json(
            f"{BASE_URL}/account",
            params={"api_key": TMDB_API_KEY, "session_id": TMDB_SESSION_ID},
            headers=_tmdb_headers(),
            timeout=8,
        )
        # If /account returns a valid profile id, the saved session is still active.
        if isinstance(acct, dict) and acct.get("id"):
            return False
        # Empty dict without id (e.g. unit-test mock returning {}) confirms invalid profile.
        return True
    except net_client.HTTPError as probe_exc:
        if probe_exc.status == 401:
            probe_code = _extract_tmdb_status_code(getattr(probe_exc, "body", b""))
            if probe_code == 7:
                return False
            return probe_code is None or probe_code in _SESSION_AUTH_STATUS_CODES
        return False
    except Exception:
        # Network/timeout errors must never wipe the persisted user session.
        return False


def _handle_expired_session() -> None:
    global TMDB_SESSION_ID, TMDB_ACCOUNT_ID, TMDB_USERNAME, _session_expired
    global _db_status_cache, _account_items
    TMDB_SESSION_ID = None
    TMDB_ACCOUNT_ID = None
    TMDB_USERNAME = None
    _session_expired = True
    config_store.update_settings({
        "tmdb_session_id": None,
        "tmdb_account_id": None,
        "tmdb_username": None,
    })
    _account_items = {"watched": [], "watch_later": []}
    _db_status_cache = {}
    _person_credits_cache.clear()


def _tmdb_headers():
    return {
        "User-Agent": "WorldsIveWatched/1.0",
        "Accept": "application/json",
    }


_TRANSIENT_HTTP_STATUSES = (429, 500, 502, 503, 504)


def _make_request(endpoint, params=None, retries=4, use_cache=True, raise_on_status=()):
    if not TMDB_API_KEY:
        print("Error: TMDB_API_KEY is not set.")
        return {}
    if params is None:
        params = {}

    cache_key = (endpoint, frozenset((k, v) for k, v in params.items() if k != "api_key"))
    if use_cache:
        with _cache_lock:
            if cache_key in _search_cache:
                timestamp, data = _search_cache[cache_key]
                if time.time() - timestamp < 300:  # 5 minutes cache
                    return data

    req_params = dict(params)
    req_params["api_key"] = TMDB_API_KEY
    headers = _tmdb_headers()
    for attempt in range(retries):
        try:
            data = net_client.get_json(
                f"{BASE_URL}{endpoint}", params=req_params, headers=headers, timeout=10
            )
            if use_cache:
                with _cache_lock:
                    _enforce_cache_limit(_search_cache)
                    _search_cache[cache_key] = (time.time(), data)
            return data
        except net_client.RequestConnectionError:
            if attempt + 1 < retries:
                delay = net_client.compute_retry_delay(attempt, base=0.5, cap=8.0)
                print(f"Connection error on {endpoint}, retrying in {delay:.2f}s ({attempt+1}/{retries})...")
                time.sleep(delay)
                continue
        except net_client.HTTPError as exc:
            if exc.status in _TRANSIENT_HTTP_STATUSES and attempt + 1 < retries:
                delay = net_client.compute_retry_delay(attempt, getattr(exc, "retry_after", None), base=1.0, cap=15.0)
                time.sleep(delay)
                continue
            if exc.status in raise_on_status:
                raise
            print(f"API HTTP Error ({endpoint}): {exc}")
            break
        except Exception as e:
            print(f"API Error ({endpoint}): {e}")
            break

    return {}


def _make_post_request(endpoint, json_body, params=None, retries=3):
    if not TMDB_API_KEY:
        raise RuntimeError("TMDB API Key is not set.")
    req_params = dict(params or {})
    req_params["api_key"] = TMDB_API_KEY
    headers = _tmdb_headers()
    for attempt in range(retries):
        try:
            return net_client.post_json(
                f"{BASE_URL}{endpoint}",
                params=req_params,
                headers=headers,
                json_body=json_body,
                timeout=12,
            )
        except net_client.RequestConnectionError:
            if attempt + 1 >= retries:
                raise
            time.sleep(net_client.compute_retry_delay(attempt, base=0.5, cap=8.0))
        except net_client.HTTPError as exc:
            if exc.status in _TRANSIENT_HTTP_STATUSES and attempt + 1 < retries:
                time.sleep(net_client.compute_retry_delay(attempt, getattr(exc, "retry_after", None), base=1.0, cap=15.0))
                continue
            raise
    return {}


def start_auth_flow() -> tuple[str, str]:
    """Create a TMDB request token and return (request_token, approval_url)."""
    if not TMDB_API_KEY:
        raise RuntimeError("Please save your TMDB API Key first.")
    data = _make_request("/authentication/token/new", use_cache=False)
    token = data.get("request_token")
    if not token:
        raise RuntimeError("Could not obtain a TMDB request token. Check your API key.")
    return token, f"https://www.themoviedb.org/authenticate/{token}"


def complete_auth_flow(request_token: str) -> dict | None:
    """Exchange an approved request token for a session_id; returns None if not yet approved."""
    global TMDB_SESSION_ID, TMDB_ACCOUNT_ID, TMDB_USERNAME, _session_expired
    if not TMDB_API_KEY:
        raise RuntimeError("TMDB API Key is not set.")
    try:
        sess_data = _make_post_request(
            "/authentication/session/new",
            {"request_token": request_token},
            retries=1,
        )
    except net_client.HTTPError as exc:
        if exc.status == 401:
            return None
        raise

    session_id = sess_data.get("session_id")
    if not session_id:
        return None

    acct = _make_request(
        "/account",
        params={"session_id": session_id},
        use_cache=False,
        raise_on_status=(401,),
    )
    account_id = acct.get("id")
    if not account_id:
        raise RuntimeError("Failed to fetch TMDB account profile.")
    username = acct.get("username") or acct.get("name") or str(account_id)

    TMDB_SESSION_ID = session_id
    TMDB_ACCOUNT_ID = int(account_id)
    TMDB_USERNAME = username
    _session_expired = False
    config_store.update_settings({
        "tmdb_session_id": TMDB_SESSION_ID,
        "tmdb_account_id": TMDB_ACCOUNT_ID,
        "tmdb_username": TMDB_USERNAME,
    })
    invalidate_db_cache(clear_account_items=True)
    return {"account_id": TMDB_ACCOUNT_ID, "username": TMDB_USERNAME}


def disconnect_account() -> None:
    """Disconnect the current TMDB session from AppData settings."""
    global TMDB_SESSION_ID, TMDB_ACCOUNT_ID, TMDB_USERNAME, _session_expired
    if TMDB_API_KEY and TMDB_SESSION_ID:
        try:
            net_client.delete_json(
                f"{BASE_URL}/authentication/session",
                params={"api_key": TMDB_API_KEY},
                headers=_tmdb_headers(),
                json_body={"session_id": TMDB_SESSION_ID},
                timeout=5,
            )
        except Exception:
            pass
    TMDB_SESSION_ID = None
    TMDB_ACCOUNT_ID = None
    TMDB_USERNAME = None
    _session_expired = False
    config_store.update_settings({
        "tmdb_session_id": None,
        "tmdb_account_id": None,
        "tmdb_username": None,
    })
    invalidate_db_cache(clear_account_items=True)


def _fetch_all_account_pages(list_kind: str, media_type: str) -> list[dict]:
    plural = "movies" if media_type == "movie" else "tv"
    endpoint = f"/account/{TMDB_ACCOUNT_ID}/{list_kind}/{plural}"
    base_params = {"session_id": TMDB_SESSION_ID, "language": "en-US", "sort_by": "created_at.desc"}

    first = _make_request(
        endpoint, {**base_params, "page": 1}, use_cache=False, raise_on_status=(401,)
    )
    raw_items = list(first.get("results", []))
    total_pages = min(int(first.get("total_pages") or 1), 50)

    if total_pages > 1:
        def _fetch_page(p: int):
            return _make_request(
                endpoint, {**base_params, "page": p}, use_cache=False, raise_on_status=(401,)
            ).get("results", [])

        with ThreadPoolExecutor(max_workers=min(8, total_pages - 1)) as pool:
            for page_results in pool.map(_fetch_page, range(2, total_pages + 1)):
                raw_items.extend(page_results)

    status_val = "watched" if list_kind == "favorite" else "watch_later"
    formatter = _format_tv if media_type == "tv" else _format_movie
    formatted = []
    for raw in raw_items:
        item = formatter(raw)
        item["status"] = status_val
        key = (media_type, item["id"])
        if media_type == "tv":
            item["series_name"] = item.get("title")
        elif key in _series_cache:
            item["series_name"] = _series_cache[key]
        formatted.append(item)
    return formatted


def _sync_account_cache(force: bool = False):
    global _db_status_cache, _account_items, _session_expired
    with _account_lock:
        if not force and _db_status_cache is not None and _account_items is not None:
            return

        if not is_account_connected():
            _account_items = {"watched": [], "watch_later": []}
            _db_status_cache = {}
            return

        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                fut_fav_m = pool.submit(_fetch_all_account_pages, "favorite", "movie")
                fut_fav_tv = pool.submit(_fetch_all_account_pages, "favorite", "tv")
                fut_wl_m = pool.submit(_fetch_all_account_pages, "watchlist", "movie")
                fut_wl_tv = pool.submit(_fetch_all_account_pages, "watchlist", "tv")

                watched = fut_fav_m.result() + fut_fav_tv.result()
                watch_later = fut_wl_m.result() + fut_wl_tv.result()
        except net_client.HTTPError as exc:
            if exc.status == 401 and _confirm_session_expired(exc):
                _handle_expired_session()
                return
            raise

        _session_expired = False

        status_map = {}
        for m in watch_later:
            status_map[f"{m.get('media_type', 'movie')}_{m['id']}"] = "watch_later"
        for m in watched:
            status_map[f"{m.get('media_type', 'movie')}_{m['id']}"] = "watched"

        # Keep single-status parity if an item exists in both TMDB lists
        watched_keys = {f"{m.get('media_type', 'movie')}_{m['id']}" for m in watched}
        watch_later = [m for m in watch_later if f"{m.get('media_type', 'movie')}_{m['id']}" not in watched_keys]

        _account_items = {"watched": watched, "watch_later": watch_later}
        _db_status_cache = status_map


def _get_db_status_map():
    """Return the cached TMDB account status map, syncing once per session or after writes."""
    if _db_status_cache is None:
        _sync_account_cache()
    return _db_status_cache or {}


def _enforce_cache_limit(cache_dict, max_size=300):
    """Prevent unbounded memory growth using simple LRU-ish eviction."""
    if len(cache_dict) > max_size:
        try:
            cache_dict.pop(next(iter(cache_dict)))
        except Exception:
            pass


def invalidate_db_cache(clear_account_items: bool = False):
    """Invalidate cached status/person credits; preserve detail cache unless account changed."""
    global _db_status_cache, _account_items
    _db_status_cache = None
    if clear_account_items:
        _account_items = None
    _person_credits_cache.clear()


def _upsert_account_list(target_status: str, item_copy: dict) -> None:
    if _account_items is None:
        return
    m_type = item_copy.get("media_type", "movie")
    m_id = item_copy.get("id")
    for bucket in ("watched", "watch_later"):
        _account_items[bucket] = [
            x for x in _account_items[bucket]
            if not (x.get("id") == m_id and x.get("media_type", "movie") == m_type)
        ]
    if target_status in ("watched", "watch_later"):
        item_copy["status"] = target_status
        _account_items[target_status].insert(0, item_copy)


def set_media_status(movie_data: dict, new_status: str) -> None:
    """Persist Watched (Favorite) or Watch Later (Watchlist) state via TMDB POST API."""
    if not is_account_connected():
        raise RuntimeError("Connect your TMDB account in Settings first to save movies.")

    media_type = movie_data.get("media_type", "movie")
    tmdb_id = int(movie_data["id"])
    status_key = f"{media_type}_{tmdb_id}"

    _sync_account_cache()
    if not is_account_connected():
        if _session_expired:
            raise RuntimeError("Your TMDB session expired or was revoked. Please reconnect in Settings.")
        raise RuntimeError("Connect your TMDB account in Settings first to save movies.")
    prev_status = (_db_status_cache or {}).get(status_key)

    try:
        if new_status == "watched":
            _make_post_request(
                f"/account/{TMDB_ACCOUNT_ID}/favorite",
                {"media_type": media_type, "media_id": tmdb_id, "favorite": True},
                {"session_id": TMDB_SESSION_ID},
            )
            if prev_status == "watch_later":
                _make_post_request(
                    f"/account/{TMDB_ACCOUNT_ID}/watchlist",
                    {"media_type": media_type, "media_id": tmdb_id, "watchlist": False},
                    {"session_id": TMDB_SESSION_ID},
                )
        elif new_status == "watch_later":
            _make_post_request(
                f"/account/{TMDB_ACCOUNT_ID}/watchlist",
                {"media_type": media_type, "media_id": tmdb_id, "watchlist": True},
                {"session_id": TMDB_SESSION_ID},
            )
            if prev_status == "watched":
                _make_post_request(
                    f"/account/{TMDB_ACCOUNT_ID}/favorite",
                    {"media_type": media_type, "media_id": tmdb_id, "favorite": False},
                    {"session_id": TMDB_SESSION_ID},
                )
        elif new_status == "remove":
            if prev_status in ("watched", None):
                _make_post_request(
                    f"/account/{TMDB_ACCOUNT_ID}/favorite",
                    {"media_type": media_type, "media_id": tmdb_id, "favorite": False},
                    {"session_id": TMDB_SESSION_ID},
                )
            if prev_status in ("watch_later", None):
                _make_post_request(
                    f"/account/{TMDB_ACCOUNT_ID}/watchlist",
                    {"media_type": media_type, "media_id": tmdb_id, "watchlist": False},
                    {"session_id": TMDB_SESSION_ID},
                )
    except net_client.HTTPError as exc:
        if exc.status == 401:
            if _confirm_session_expired(exc):
                _handle_expired_session()
                raise RuntimeError("Your TMDB session expired or was revoked. Please reconnect in Settings.")
            raise RuntimeError("TMDB temporarily rejected the request (HTTP 401). Check your API key or try again.")
        raise

    with _account_lock:
        if _db_status_cache is not None:
            if new_status == "remove":
                _db_status_cache.pop(status_key, None)
            else:
                _db_status_cache[status_key] = new_status
        item_copy = dict(movie_data)
        if media_type == "tv":
            item_copy["series_name"] = item_copy.get("title") or item_copy.get("name")
        elif ("movie", tmdb_id) in _series_cache:
            item_copy["series_name"] = _series_cache[("movie", tmdb_id)]
        _upsert_account_list(new_status, item_copy)

    _person_credits_cache.clear()


def get_account_movies_summary(status: str, refresh: bool = False) -> list[dict]:
    """Return Collection ('watched') or Wishlist ('watch_later') items synced from TMDB."""
    _sync_account_cache(force=refresh)
    if _account_items is None:
        return []
    return list(_account_items.get(status, []))


def enrich_series_names(items: list[dict]) -> bool:
    """Resolve TMDB belongs_to_collection series_name for movies concurrently."""
    pending = [
        m for m in items
        if m.get("media_type", "movie") == "movie" and ("movie", m["id"]) not in _series_cache
    ]
    if not pending:
        changed = False
        for m in items:
            if m.get("media_type", "movie") == "movie" and "series_name" not in m:
                m["series_name"] = _series_cache.get(("movie", m["id"]))
                if m["series_name"]:
                    changed = True
        return changed

    def _resolve(m: dict):
        det = get_movie_details(m["id"], _persist=False)
        s_name = det.get("series_name") if det else None
        _series_cache[("movie", m["id"])] = s_name
        return m, s_name

    changed = False
    with ThreadPoolExecutor(max_workers=min(16, len(pending))) as pool:
        for m, s_name in pool.map(_resolve, pending):
            m["series_name"] = s_name
            if s_name:
                changed = True
    _flush_meta_disk_cache()
    return changed


def get_analytics_data() -> dict:
    """Fetch & enrich watched/wishlist TMDB items concurrently for AnalyticsPage."""
    _sync_account_cache()
    watched = list((_account_items or {}).get("watched", []))
    watch_later = list((_account_items or {}).get("watch_later", []))

    wishlist_movies_count = sum(1 for m in watch_later if m.get("media_type", "movie") == "movie")
    wishlist_tv_count = sum(1 for m in watch_later if m.get("media_type") == "tv")

    def _enrich_one(m: dict) -> dict:
        m_type = m.get("media_type", "movie")
        det = get_tv_details(m["id"], _persist=False) if m_type == "tv" else get_movie_details(m["id"], _persist=False)
        if not det:
            return m
        enriched = dict(m)
        for field in (
            "runtime",
            "genres",
            "director",
            "cast",
            "production_companies",
            "original_language",
            "production_countries",
            "series_name",
            "vote_average",
            "release_date",
        ):
            if field in det:
                enriched[field] = det[field]
        if m_type == "movie":
            _series_cache[("movie", m["id"])] = det.get("series_name")
            m["series_name"] = det.get("series_name")
        return enriched

    enriched_watched = []
    if watched:
        with ThreadPoolExecutor(max_workers=min(16, len(watched))) as pool:
            enriched_watched = list(pool.map(_enrich_one, watched))
        _flush_meta_disk_cache()

    return {
        "connected": is_account_connected(),
        "expired": is_session_expired(),
        "watched": enriched_watched,
        "wishlist_movies_count": wishlist_movies_count,
        "wishlist_tv_count": wishlist_tv_count,
    }


def inject_db_status(movies_list):
    if not movies_list:
        return movies_list
    db_cache = _get_db_status_map()
    for m in movies_list:
        m_type = m.get("media_type", "movie")
        m["status"] = db_cache.get(f"{m_type}_{m['id']}")
    return movies_list


def _format_movie(item):
    poster = item.get("poster_path")
    backdrop = item.get("backdrop_path")
    return {
        "id": item.get("id"),
        "title": item.get("title") or item.get("name"),
        "poster_path": f"{IMAGE_BASE_URL}{poster}" if poster else None,
        "backdrop_path": f"{BACKDROP_BASE_URL}{backdrop}" if backdrop else None,
        "release_date": item.get("release_date"),
        "vote_average": item.get("vote_average"),
        "genre_ids": item.get("genre_ids", []),
        "original_language": item.get("original_language", ""),
        "origin_country": item.get("origin_country", []),
        "media_type": "movie"
    }

def _format_tv(item):
    poster = item.get("poster_path")
    backdrop = item.get("backdrop_path")
    return {
        "id": item.get("id"),
        "title": item.get("name") or item.get("title"),
        "poster_path": f"{IMAGE_BASE_URL}{poster}" if poster else None,
        "backdrop_path": f"{BACKDROP_BASE_URL}{backdrop}" if backdrop else None,
        "release_date": item.get("first_air_date"),
        "vote_average": item.get("vote_average"),
        "genre_ids": item.get("genre_ids", []),
        "original_language": item.get("original_language", ""),
        "origin_country": item.get("origin_country", []),
        "media_type": "tv"
    }


def search_movies(query, page=1):
    data = _make_request("/search/movie", {"query": query, "language": "en-US", "page": page, "include_adult": False})
    return inject_db_status([_format_movie(m) for m in data.get("results", [])])


def get_trending(page=1, time_window="day"):
    data = _make_request(f"/trending/movie/{time_window}", {"page": page})
    return inject_db_status([_format_movie(m) for m in data.get("results", [])])


def get_upcoming(page=1):
    data = _make_request("/movie/upcoming", {"language": "en-US", "page": page})
    return inject_db_status([_format_movie(m) for m in data.get("results", [])])


def get_top_rated(page=1):
    data = _make_request("/movie/top_rated", {"language": "en-US", "page": page})
    return inject_db_status([_format_movie(m) for m in data.get("results", [])])

def get_popular(page=1):
    data = _make_request("/movie/popular", {"language": "en-US", "page": page})
    return inject_db_status([_format_movie(m) for m in data.get("results", [])])


def search_tv(query, page=1):
    data = _make_request("/search/tv", {"query": query, "language": "en-US", "page": page, "include_adult": False})
    return inject_db_status([_format_tv(m) for m in data.get("results", [])])

def get_trending_tv(page=1, time_window="day"):
    data = _make_request(f"/trending/tv/{time_window}", {"page": page})
    return inject_db_status([_format_tv(m) for m in data.get("results", [])])

def get_upcoming_tv(page=1):
    data = _make_request("/tv/on_the_air", {"language": "en-US", "page": page})
    return inject_db_status([_format_tv(m) for m in data.get("results", [])])

def get_top_rated_tv(page=1):
    data = _make_request("/tv/top_rated", {"language": "en-US", "page": page})
    return inject_db_status([_format_tv(m) for m in data.get("results", [])])

def get_popular_tv(page=1):
    data = _make_request("/tv/popular", {"language": "en-US", "page": page})
    return inject_db_status([_format_tv(m) for m in data.get("results", [])])

def search_multi(query, page=1):
    data = _make_request("/search/multi", {"query": query, "language": "en-US", "page": page, "include_adult": False})
    results = []
    for m in data.get("results", []):
        if m.get("media_type") == "movie":
            results.append(_format_movie(m))
        elif m.get("media_type") == "tv":
            results.append(_format_tv(m))
        elif m.get("media_type") == "person":
            profile = m.get("profile_path")
            results.append({
                "id": m.get("id"),
                "name": m.get("name"),
                "profile_path": f"{IMAGE_BASE_URL}{profile}" if profile else None,
                "media_type": "person"
            })
    return inject_db_status(results)

def get_trending_people(page=1):
    data = _make_request("/trending/person/week", {"page": page})
    results = []
    for p in data.get("results", []):
        profile = p.get("profile_path")
        results.append({
            "id": p.get("id"),
            "name": p.get("name"),
            "profile_path": f"{IMAGE_BASE_URL}{profile}" if profile else None,
            "media_type": "person"
        })
    return results




def get_movie_details(movie_id, _persist: bool = True):
    """Fetch full movie details using RAM LRU + 7-day disk TTL cache."""
    with _cache_lock:
        cached = _details_cache.get(movie_id)
    if cached is not None:
        return inject_db_status([dict(cached)])[0]

    disk_key = f"movie_{movie_id}"
    disk_cached = _get_disk_detail(disk_key)
    if disk_cached is not None:
        with _cache_lock:
            _enforce_cache_limit(_details_cache, max_size=_META_DETAILS_MAX)
            _details_cache[movie_id] = disk_cached
        return inject_db_status([dict(disk_cached)])[0]

    data = _make_request(f"/movie/{movie_id}", {"append_to_response": "credits,videos,similar,recommendations"})
    if not data:
        return None

    movie = _format_movie(data)
    collection = data.get("belongs_to_collection")
    movie["series_name"] = collection.get("name") if isinstance(collection, dict) else None
    movie["genres"] = [g["name"] for g in data.get("genres", [])]
    movie["overview"] = data.get("overview")
    movie["runtime"] = data.get("runtime")
    movie["tagline"] = data.get("tagline", "")

    # Extended Facts
    movie["tmdb_status"] = data.get("status", "Unknown")
    movie["budget"] = data.get("budget", 0)
    movie["revenue"] = data.get("revenue", 0)
    movie["original_language"] = data.get("original_language", "").upper()
    movie["homepage"] = data.get("homepage", "")
    movie["production_companies"] = [c["name"] for c in data.get("production_companies", [])]
    movie["production_countries"] = [c["iso_3166_1"] for c in data.get("production_countries", [])]

    credits = data.get("credits", {})
    crew = credits.get("crew", [])
    cast = credits.get("cast", [])

    movie["director"] = next((member["name"] for member in crew if member.get("job") == "Director"), "Unknown")
    movie["cast"] = [member["name"] for member in cast[:10]]
    movie["cast_details"] = [{"id": c["id"], "name": c["name"], "profile_path": c.get("profile_path"), "character": c.get("character")} for c in cast[:15]]

    # Videos
    videos = data.get("videos", {}).get("results", [])
    movie["trailers"] = [v for v in videos if v.get("site") == "YouTube" and v.get("type") in ["Trailer", "Teaser"]]

    # Similar
    similar_data = data.get("similar", {}).get("results", [])
    movie["similar"] = [_format_movie(m) for m in similar_data]

    # Recommendations
    rec_data = data.get("recommendations", {}).get("results", [])
    movie["recommendations"] = [_format_movie(m) for m in rec_data]

    _put_disk_detail(disk_key, movie, persist=_persist)
    result = inject_db_status([movie])[0]
    with _cache_lock:
        _enforce_cache_limit(_details_cache, max_size=_META_DETAILS_MAX)
        _details_cache[movie_id] = result
    return dict(result)

def get_tv_details(tv_id, _persist: bool = True):
    mem_key = f"tv_{tv_id}"
    with _cache_lock:
        cached = _details_cache.get(mem_key)
    if cached is not None:
        return inject_db_status([dict(cached)])[0]

    disk_cached = _get_disk_detail(mem_key)
    if disk_cached is not None:
        with _cache_lock:
            _enforce_cache_limit(_details_cache, max_size=_META_DETAILS_MAX)
            _details_cache[mem_key] = disk_cached
        return inject_db_status([dict(disk_cached)])[0]

    data = _make_request(f"/tv/{tv_id}", {"append_to_response": "credits,videos,similar,recommendations"})
    if not data:
        return None

    tv = _format_tv(data)
    tv["series_name"] = data.get("name")
    tv["genres"] = [g["name"] for g in data.get("genres", [])]
    tv["seasons"] = data.get("seasons", [])
    tv["overview"] = data.get("overview")
    ep_run = data.get("episode_run_time", [])
    num_episodes = data.get("number_of_episodes", 1)
    tv["runtime"] = (ep_run[0] * num_episodes) if ep_run else None
    tv["tagline"] = data.get("tagline", "")

    tv["tmdb_status"] = data.get("status", "Unknown")
    tv["budget"] = 0
    tv["revenue"] = 0
    tv["original_language"] = data.get("original_language", "").upper()
    tv["homepage"] = data.get("homepage", "")
    tv["production_companies"] = [c["name"] for c in data.get("production_companies", [])]
    tv["production_countries"] = [c["iso_3166_1"] for c in data.get("production_countries", [])]

    credits = data.get("credits", {})
    crew = credits.get("crew", [])
    cast = credits.get("cast", [])

    tv["director"] = next((member["name"] for member in crew if member.get("job") in ["Executive Producer", "Creator"]), "Unknown")
    tv["cast"] = [member["name"] for member in cast[:10]]
    tv["cast_details"] = [{"id": c["id"], "name": c["name"], "profile_path": c.get("profile_path"), "character": c.get("character")} for c in cast[:15]]

    videos = data.get("videos", {}).get("results", [])
    tv["trailers"] = [v for v in videos if v.get("site") == "YouTube" and v.get("type") in ["Trailer", "Teaser"]]

    similar_data = data.get("similar", {}).get("results", [])
    tv["similar"] = [_format_tv(m) for m in similar_data]

    rec_data = data.get("recommendations", {}).get("results", [])
    tv["recommendations"] = [_format_tv(m) for m in rec_data]

    _put_disk_detail(mem_key, tv, persist=_persist)
    result = inject_db_status([tv])[0]
    with _cache_lock:
        _enforce_cache_limit(_details_cache, max_size=_META_DETAILS_MAX)
        _details_cache[mem_key] = result
    return dict(result)

def get_similar_movies(movie_id, page=1):
    data = _make_request(f"/movie/{movie_id}/similar", {"language": "en-US", "page": page})
    return inject_db_status([_format_movie(m) for m in data.get("results", [])])

def get_similar_tv(tv_id, page=1):
    data = _make_request(f"/tv/{tv_id}/similar", {"language": "en-US", "page": page})
    return inject_db_status([_format_tv(m) for m in data.get("results", [])])

def get_recommended_movies(movie_id, page=1):
    data = _make_request(f"/movie/{movie_id}/recommendations", {"language": "en-US", "page": page})
    return inject_db_status([_format_movie(m) for m in data.get("results", [])])

def get_recommended_tv(tv_id, page=1):
    data = _make_request(f"/tv/{tv_id}/recommendations", {"language": "en-US", "page": page})
    return inject_db_status([_format_tv(m) for m in data.get("results", [])])

def get_tv_season_details(tv_id, season_number):
    data = _make_request(f"/tv/{tv_id}/season/{season_number}")
    return data

def get_age_rating(media_id, media_type="movie"):
    if media_type == "movie":
        data = _make_request(f"/movie/{media_id}/release_dates")
        results = data.get("results", [])
        us_release = next((r for r in results if r["iso_3166_1"] == "US"), None)
        if us_release:
            dates = us_release.get("release_dates", [])
            for d in dates:
                if d.get("certification"):
                    return d["certification"]
    else:
        data = _make_request(f"/tv/{media_id}/content_ratings")
        results = data.get("results", [])
        us_release = next((r for r in results if r["iso_3166_1"] == "US"), None)
        if us_release:
            return us_release.get("rating")
    return None


def get_person_details(person_id):
    data = _make_request(f"/person/{person_id}", {"append_to_response": "combined_credits"})
    if not data:
        return None
    credits = data.get("combined_credits", {})
    cast_credits = credits.get("cast", [])
    
    # Sort by popularity
    cast_credits = sorted(cast_credits, key=lambda x: x.get("popularity", 0), reverse=True)
    
    formatted_credits = []
    seen_ids = set()
    for c in cast_credits:
        cid = c.get("id")
        if cid in seen_ids:
            continue
        seen_ids.add(cid)
        
        if c.get("media_type") == "tv":
            formatted_credits.append(_format_tv(c))
        else:
            formatted_credits.append(_format_movie(c))
            
    return {
        "id": data.get("id"),
        "name": data.get("name"),
        "biography": data.get("biography"),
        "profile_path": f"{IMAGE_BASE_URL}{data.get('profile_path')}" if data.get("profile_path") else None,
        "birthday": data.get("birthday"),
        "place_of_birth": data.get("place_of_birth"),
        "known_for_department": data.get("known_for_department"),
        "credits": inject_db_status(formatted_credits[:20]) # Top 20 credits
    }

_person_credits_cache = {}   # person_id -> sorted, deduped formatted credits list

def get_person_full_credits(person_id, page=1):
    if person_id not in _person_credits_cache:
        data = _make_request(f"/person/{person_id}", {"append_to_response": "combined_credits"})
        if not data:
            _person_credits_cache[person_id] = []
        else:
            credits = data.get("combined_credits", {})
            cast_credits = credits.get("cast", [])
            
            # Sort by popularity
            cast_credits = sorted(cast_credits, key=lambda x: x.get("popularity", 0), reverse=True)
            
            formatted_credits = []
            seen_ids = set()
            for c in cast_credits:
                cid = c.get("id")
                if cid in seen_ids:
                    continue
                seen_ids.add(cid)
                
                if c.get("media_type") == "tv":
                    formatted_credits.append(_format_tv(c))
                else:
                    formatted_credits.append(_format_movie(c))
            
            _enforce_cache_limit(_person_credits_cache)
            _person_credits_cache[person_id] = formatted_credits
            
    # Use .get() to prevent KeyError if invalidate_db_cache clears the dict concurrently
    all_credits = _person_credits_cache.get(person_id, [])
        
    # Manually paginate (20 items per page)
    start_idx = (page - 1) * 20
    end_idx = start_idx + 20
    page_items = all_credits[start_idx:end_idx]
    
    return inject_db_status(list(page_items))


def _get_or_fetch_meta(meta_key: str, fetcher):
    with _meta_lock:
        mem = _meta_mem_cache.get(meta_key)
        if mem is not None:
            ts, data = mem
            if (time.time() - ts) < _META_TTL_SECONDS:
                return data
            _meta_mem_cache.pop(meta_key, None)

        disk = _get_disk_meta(meta_key)
        if disk is not None:
            _meta_mem_cache[meta_key] = (time.time(), disk)
            return disk

        fresh = fetcher()
        if fresh:
            _meta_mem_cache[meta_key] = (time.time(), fresh)
            _put_disk_meta(meta_key, fresh)
        return fresh


def get_genres(media_type="movie"):
    return _get_or_fetch_meta(
        f"genres_{media_type}",
        lambda: _make_request(f"/genre/{media_type}/list", {"language": "en-US"}).get("genres", []),
    )


def get_languages():
    def _fetch():
        data = _make_request("/configuration/languages")
        if data and isinstance(data, list):
            return sorted(data, key=lambda x: x.get("english_name", ""))
        return []
    return _get_or_fetch_meta("languages", _fetch)


def get_countries():
    def _fetch():
        data = _make_request("/configuration/countries")
        if data and isinstance(data, list):
            return sorted(data, key=lambda x: x.get("english_name", ""))
        return []
    return _get_or_fetch_meta("countries", _fetch)




def get_collection_poster(series_name, media_type="movie"):
    if media_type == "tv":
        data_tv = _make_request("/search/tv", {"query": series_name, "language": "en-US", "page": 1})
        results_tv = data_tv.get("results", [])
        if results_tv and results_tv[0].get("poster_path"):
            return f"{IMAGE_BASE_URL}{results_tv[0]['poster_path']}"
        return None
        
    data = _make_request("/search/collection", {"query": series_name, "language": "en-US", "page": 1})
    results = data.get("results", [])
    if results and results[0].get("poster_path"):
        return f"{IMAGE_BASE_URL}{results[0]['poster_path']}"
        
    return None


def _genre_ids(value):
    """Normalize a genre filter value from UI/API params to integer IDs."""
    if value is None:
        return set()
    if isinstance(value, (list, tuple, set)):
        values = value
    else:
        values = str(value).split(",")
    return {int(item) for item in values if str(item).strip().isdigit()}


def _matches_genre_filters(item, params):
    required = _genre_ids(params.get("with_genres"))
    excluded = _genre_ids(params.get("without_genres"))
    item_genres = _genre_ids(item.get("genre_ids", []))

    return (
        (not required or item_genres.intersection(required))
        and not item_genres.intersection(excluded)
    )


def advanced_discover(params, page=1, media_type="movie"):
    params = params.copy()
    show_me = params.pop("show_me", None)
    if show_me in ("unseen", "unseen_unwishlisted") and not is_account_connected():
        show_me = None
    query = params.pop("query", None)
    endpoint_search = f"/search/{media_type}"
    # /discover/multi does not exist on TMDB — fall back to movie when no query
    _discover_type = media_type if media_type != "multi" else "movie"
    endpoint_discover = f"/discover/{_discover_type}"
    
    def get_formatter():
        if media_type == "multi":
            def _multi_fmt(item):
                mt = item.get("media_type", "movie")  # /discover/movie results don't carry media_type
                if mt == "tv": return _format_tv(item)
                if mt == "person":
                    profile = item.get("profile_path")
                    return {
                        "id": item.get("id"),
                        "name": item.get("name"),
                        "profile_path": f"{IMAGE_BASE_URL}{profile}" if profile else None,
                        "media_type": "person"
                    }
                return _format_movie(item)  # default: movie
            return _multi_fmt
        return _format_tv if media_type == "tv" else _format_movie

    formatter = get_formatter()

    PAGE_SIZE = 20
    MAX_PAGES_PER_CALL = 10

    if query:
        params_key = f"{query}_{str(sorted(params.items()))}_{show_me}"
        cursor_key   = f"__search_cursor_{params_key}_{media_type}"
        overflow_key = f"__search_overflow_{params_key}_{media_type}"

        if page == 1:
            _search_cache[cursor_key] = 1
            _search_cache[overflow_key] = []

        tmdb_page = _search_cache.get(cursor_key, 1)
        collected = list(_search_cache.get(overflow_key, []))
        pages_fetched = 0
        
        while len(collected) < PAGE_SIZE and pages_fetched < MAX_PAGES_PER_CALL:
            search_params = {"query": query, "language": "en-US", "page": tmdb_page}
            data = _make_request(endpoint_search, search_params)
            raw_movies = data.get("results", [])
            total_tmdb_pages = data.get("total_pages", 1)

            filtered = []
            for m in raw_movies:
                m_type = m.get("media_type", media_type)
                
                if m_type == "person":
                    filtered.append(m)
                    continue
                    
                if not _matches_genre_filters(m, params):
                    continue

                min_rating = params.get("vote_average.gte")
                if min_rating and m.get("vote_average", 0) < float(min_rating):
                    continue

                req_lang = params.get("with_original_language")
                if req_lang and m.get("original_language") != req_lang:
                    continue

                # Filter dates
                date_field = "first_air_date" if m_type == "tv" else "release_date"
                date_gte = params.get(f"{date_field}.gte") or params.get("primary_release_date.gte")
                date_lte = params.get(f"{date_field}.lte") or params.get("primary_release_date.lte")
                
                if date_gte or date_lte:
                    rel_date = m.get(date_field)
                    if not rel_date:
                        continue
                    if date_gte and rel_date < date_gte:
                        continue
                    if date_lte and rel_date > date_lte:
                        continue

                filtered.append(m)

            formatted = inject_db_status([formatter(m) for m in filtered])
            
            if show_me == "unseen":
                formatted = [m for m in formatted if m.get("media_type") == "person" or m.get("status") != "watched"]
            elif show_me == "unseen_unwishlisted":
                formatted = [m for m in formatted if m.get("media_type") == "person" or m.get("status") not in ("watched", "watch_later")]

            collected.extend(formatted)
            tmdb_page += 1
            pages_fetched += 1

            if tmdb_page > total_tmdb_pages:
                break

        _enforce_cache_limit(_search_cache)
        _search_cache[cursor_key] = tmdb_page
        out = collected[:PAGE_SIZE]
        _search_cache[overflow_key] = collected[PAGE_SIZE:]

        return out

    # ── Discover (no query) ──────────────────────────────────────────────────

    if show_me not in ("unseen", "unseen_unwishlisted"):
        api_params = {"language": "en-US", "page": page}
        
        # fix param translation for tv
        if media_type == "tv":
            if "primary_release_date.gte" in params:
                params["first_air_date.gte"] = params.pop("primary_release_date.gte")
            if "primary_release_date.lte" in params:
                params["first_air_date.lte"] = params.pop("primary_release_date.lte")
                
        api_params.update(params)
        data = _make_request(endpoint_discover, api_params)
        results = inject_db_status([
            formatter(m)
            for m in data.get("results", [])
            if _matches_genre_filters(m, params)
        ])
        return results

    params_key = str(sorted(params.items()))
    cursor_key   = f"__unseen_cursor_{params_key}_{media_type}"
    overflow_key = f"__unseen_overflow_{params_key}_{media_type}"

    if page == 1:
        _search_cache[cursor_key] = 1
        _search_cache[overflow_key] = []

    tmdb_page = _search_cache.get(cursor_key, 1)
    # Start with any leftover items from the previous logical page
    collected = list(_search_cache.get(overflow_key, []))
    pages_fetched = 0

    while len(collected) < PAGE_SIZE and pages_fetched < MAX_PAGES_PER_CALL:
        api_params = {"language": "en-US", "page": tmdb_page}
        if media_type == "tv":
            if "primary_release_date.gte" in params:
                params["first_air_date.gte"] = params.pop("primary_release_date.gte")
            if "primary_release_date.lte" in params:
                params["first_air_date.lte"] = params.pop("primary_release_date.lte")
        api_params.update(params)
        data = _make_request(endpoint_discover, api_params)
        raw = data.get("results", [])
        total_tmdb_pages = data.get("total_pages", 1)

        if not raw:
            break

        batch = inject_db_status([
            formatter(m)
            for m in raw
            if _matches_genre_filters(m, params)
        ])
        if show_me == "unseen":
            unseen = [m for m in batch if m.get("status") != "watched"]
        elif show_me == "unseen_unwishlisted":
            unseen = [m for m in batch if m.get("status") not in ("watched", "watch_later")]
        else:
            unseen = batch
        collected.extend(unseen)

        tmdb_page += 1
        pages_fetched += 1

        if tmdb_page > total_tmdb_pages:
            break

    # Save overflow for the next logical page instead of discarding
    _enforce_cache_limit(_search_cache)
    _search_cache[cursor_key]   = tmdb_page
    _search_cache[overflow_key] = collected[PAGE_SIZE:]
    return collected[:PAGE_SIZE]
# ---------------------------------------------------------------------------
# Discovery for Analytics
# ---------------------------------------------------------------------------
def discover_by_person(name, is_director=False, page=1):
    search = _make_request("/search/person", {"query": name})
    if not search or not search.get("results"):
        return []
    person_id = search["results"][0]["id"]
    
    params = {"sort_by": "popularity.desc", "page": page}
    if is_director:
        params["with_crew"] = person_id
    else:
        params["with_cast"] = person_id
        
    res = _make_request("/discover/movie", params)
    movies = res.get("results", []) if res else []
    return inject_db_status([_format_movie(m) for m in movies])

def discover_by_studio(name, page=1):
    search = _make_request("/search/company", {"query": name})
    if not search or not search.get("results"):
        return []
    company_id = search["results"][0]["id"]
    
    res = _make_request("/discover/movie", {"with_companies": company_id, "sort_by": "popularity.desc", "page": page})
    movies = res.get("results", []) if res else []
    return inject_db_status([_format_movie(m) for m in movies])

def discover_by_language(lang_code, page=1):
    res = _make_request("/discover/movie", {"with_original_language": lang_code.lower(), "sort_by": "popularity.desc", "page": page})
    movies = res.get("results", []) if res else []
    return inject_db_status([_format_movie(m) for m in movies])

def discover_by_era(decade_str, page=1):
    # decade_str is something like "2010s"
    try:
        start_year = int(decade_str[:4])
        end_year = start_year + 9
        res = _make_request("/discover/movie", {
            "primary_release_date.gte": f"{start_year}-01-01",
            "primary_release_date.lte": f"{end_year}-12-31",
            "sort_by": "popularity.desc",
            "page": page
        })
        movies = res.get("results", []) if res else []
        return inject_db_status([_format_movie(m) for m in movies])
    except:
        return []
        
def discover_by_genre(genre_name, page=1):
    # Fetch genres list to map name to ID
    genres_data = get_genres()
    genre_id = None
    for g in genres_data:
        if g["name"].lower() == genre_name.lower():
            genre_id = g["id"]
            break
            
    if not genre_id:
        return []
        
    res = _make_request("/discover/movie", {"with_genres": genre_id, "sort_by": "popularity.desc", "page": page})
    movies = res.get("results", []) if res else []
    return inject_db_status([_format_movie(m) for m in movies])
