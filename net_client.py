"""Lightweight thread-safe HTTP/HTTPS client with keep-alive connection pooling."""

import http.client
import json
import random
import ssl
import threading
import urllib.parse
import zlib

_local = threading.local()
_ssl_lock = threading.Lock()
_ssl_ctx = None


class RequestConnectionError(OSError):
    """Raised when a network/socket failure occurs before an HTTP response."""


class HTTPError(Exception):
    """Raised when an HTTP response returns status >= 400."""

    def __init__(self, status: int, url: str, body: bytes = b"", retry_after: float | None = None):
        super().__init__(f"HTTP {status} for {url}")
        self.status = status
        self.url = url
        self.body = body
        self.retry_after = retry_after


def _parse_retry_after(raw_value: str | None) -> float | None:
    if not raw_value:
        return None
    try:
        delay = float(str(raw_value).strip())
        return max(0.0, delay)
    except (TypeError, ValueError):
        return None


def compute_retry_delay(
    attempt: int,
    retry_after: float | None = None,
    base: float = 1.0,
    cap: float = 15.0,
) -> float:
    """Compute bounded exponential backoff with small jitter, honoring Retry-After."""
    if retry_after is not None and retry_after > 0:
        return min(retry_after + random.uniform(0.05, 0.25), cap)
    exp = min(base * (2 ** attempt), cap)
    return min(exp + random.uniform(0.05, 0.35), cap)


def _get_ssl_context() -> ssl.SSLContext:
    global _ssl_ctx
    if _ssl_ctx is None:
        with _ssl_lock:
            if _ssl_ctx is None:
                _ssl_ctx = ssl.create_default_context()
    return _ssl_ctx


def _get_pool() -> dict:
    pool = getattr(_local, "conns", None)
    if pool is None:
        pool = {}
        _local.conns = pool
    return pool


def _get_connection(scheme: str, netloc: str, timeout: float):
    pool = _get_pool()
    key = (scheme, netloc)
    conn = pool.get(key)
    if conn is not None:
        conn.timeout = timeout
        return conn, True

    if scheme == "https":
        conn = http.client.HTTPSConnection(netloc, timeout=timeout, context=_get_ssl_context())
    else:
        conn = http.client.HTTPConnection(netloc, timeout=timeout)
    pool[key] = conn
    return conn, False


def _drop_connection(scheme: str, netloc: str) -> None:
    pool = _get_pool()
    conn = pool.pop((scheme, netloc), None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass


def _decode_body(raw: bytes, encoding: str) -> bytes:
    enc = (encoding or "").lower().strip()
    if not raw or not enc:
        return raw
    if "gzip" in enc:
        return zlib.decompress(raw, 16 + zlib.MAX_WBITS)
    if "deflate" in enc:
        try:
            return zlib.decompress(raw)
        except zlib.error:
            return zlib.decompress(raw, -zlib.MAX_WBITS)
    return raw


def _build_target(parsed: urllib.parse.SplitResult, params: dict | None) -> str:
    query = parsed.query
    if params:
        pairs = []
        for k, v in params.items():
            if v is None:
                continue
            if isinstance(v, (list, tuple)):
                for item in v:
                    if item is not None:
                        pairs.append((k, str(item)))
            else:
                pairs.append((k, str(v)))
        extra = urllib.parse.urlencode(pairs)
        query = f"{query}&{extra}" if query and extra else (extra or query)
    path = parsed.path or "/"
    return f"{path}?{query}" if query else path


def request_bytes(
    method: str,
    url: str,
    params: dict | None = None,
    headers: dict | None = None,
    json_body: dict | list | None = None,
    timeout: float = 10.0,
    max_redirects: int = 5,
    return_retry_meta: bool = False,
) -> tuple[int, bytes] | tuple[int, bytes, float | None]:
    """Perform an HTTP(S) request and return (status_code, decoded_body)."""
    current_url = url
    current_params = params
    current_method = method.upper()
    payload = None
    req_headers = {"Accept-Encoding": "gzip, deflate"}
    if headers:
        req_headers.update(headers)
    if json_body is not None:
        payload = json.dumps(json_body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json;charset=utf-8")
        req_headers.setdefault("Accept", "application/json")
        req_headers["Content-Length"] = str(len(payload))

    for _ in range(max_redirects + 1):
        parsed = urllib.parse.urlsplit(current_url)
        scheme = parsed.scheme.lower()
        netloc = parsed.netloc
        target = _build_target(parsed, current_params)

        last_exc = None
        resp = None
        raw_body = b""
        content_encoding = ""
        location = None
        retry_after = None
        status = 0

        # Retry once immediately if a pooled keep-alive socket was closed by the peer.
        for attempt in range(2):
            conn, was_reused = _get_connection(scheme, netloc, timeout)
            try:
                conn.request(current_method, target, body=payload, headers=req_headers)
                resp = conn.getresponse()
                raw_body = resp.read()
                status = resp.status
                content_encoding = resp.getheader("Content-Encoding", "")
                location = resp.getheader("Location")
                retry_after = _parse_retry_after(resp.getheader("Retry-After"))
                if resp.will_close:
                    _drop_connection(scheme, netloc)
                last_exc = None
                break
            except (http.client.HTTPException, OSError, ssl.SSLError) as exc:
                _drop_connection(scheme, netloc)
                last_exc = exc
                if attempt == 0 and was_reused:
                    continue
                raise RequestConnectionError(str(exc)) from exc

        if last_exc is not None:
            raise RequestConnectionError(str(last_exc)) from last_exc

        if status in (301, 302, 303, 307, 308) and location:
            current_url = urllib.parse.urljoin(current_url, location)
            current_params = None
            if status == 303:
                current_method = "GET"
                payload = None
                req_headers.pop("Content-Length", None)
            continue

        decoded = _decode_body(raw_body, content_encoding)
        if return_retry_meta:
            return status, decoded, retry_after
        return status, decoded

    raise RequestConnectionError(f"Exceeded max redirects ({max_redirects}) for {url}")


def request_bytes_ex(method: str, url: str, params: dict | None = None, headers: dict | None = None, json_body: dict | list | None = None, timeout: float = 10.0, max_redirects: int = 5) -> tuple[int, bytes, float | None]:
    """Perform an HTTP(S) request and return (status_code, decoded_body, retry_after)."""
    return request_bytes(
        method, url, params=params, headers=headers, json_body=json_body,
        timeout=timeout, max_redirects=max_redirects, return_retry_meta=True
    )


def get_bytes(url: str, params: dict | None = None, headers: dict | None = None, timeout: float = 10.0, max_redirects: int = 5) -> tuple[int, bytes]:
    """Perform an HTTP(S) GET request and return (status_code, decoded_body)."""
    return request_bytes("GET", url, params=params, headers=headers, timeout=timeout, max_redirects=max_redirects)


def get_json(url: str, params: dict | None = None, headers: dict | None = None, timeout: float = 10.0):
    """Perform an HTTP(S) GET and decode JSON; raise HTTPError on status >= 400."""
    status, body, retry_after = request_bytes_ex("GET", url, params=params, headers=headers, timeout=timeout)
    if status >= 400:
        raise HTTPError(status, url, body, retry_after=retry_after)
    return json.loads(body.decode("utf-8"))


def post_json(url: str, params: dict | None = None, headers: dict | None = None, json_body: dict | list | None = None, timeout: float = 10.0):
    """Perform an HTTP(S) POST with a JSON payload and decode JSON."""
    status, body, retry_after = request_bytes_ex("POST", url, params=params, headers=headers, json_body=json_body, timeout=timeout)
    if status >= 400:
        raise HTTPError(status, url, body, retry_after=retry_after)
    return json.loads(body.decode("utf-8")) if body else {}


def delete_json(url: str, params: dict | None = None, headers: dict | None = None, json_body: dict | list | None = None, timeout: float = 10.0):
    """Perform an HTTP(S) DELETE with an optional JSON payload and decode JSON."""
    status, body, retry_after = request_bytes_ex("DELETE", url, params=params, headers=headers, json_body=json_body, timeout=timeout)
    if status >= 400:
        raise HTTPError(status, url, body, retry_after=retry_after)
    return json.loads(body.decode("utf-8")) if body else {}
