import asyncio
import base64
import hashlib
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse

import config_store
import net_client
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QComboBox, 
    QLabel, QWidget
)
from PySide6.QtCore import Qt, Signal, QThread, QEvent

def force_foreground_chrome(target_pid=None):
    import ctypes
    try:
        def enum_windows_callback(hwnd, lParam):
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buff = ctypes.create_unicode_buffer(length + 1)
                ctypes.windll.user32.GetWindowTextW(hwnd, buff, length + 1)
                title = buff.value
                
                if "Google Chrome" in title or "Stream Preview" in title:
                    is_match = False
                    
                    if target_pid is not None:
                        # Check if this window belongs to the exact Chrome process we launched
                        window_pid = ctypes.c_ulong()
                        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(window_pid))
                        if window_pid.value == target_pid:
                            is_match = True
                    else:
                        # Fallback for "Stream Preview" which has a highly unique title
                        if "Stream Preview" in title:
                            is_match = True
                            
                    if is_match:
                        if ctypes.windll.user32.IsIconic(hwnd):
                            ctypes.windll.user32.ShowWindow(hwnd, 9) # SW_RESTORE
                        ctypes.windll.user32.SetForegroundWindow(hwnd)
                        return False # Stop enumerating
            return True
        
        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int))
        ctypes.windll.user32.EnumWindows(EnumWindowsProc(enum_windows_callback), 0)
    except:
        pass

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_CHROME_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _find_chrome_executable() -> str | None:
    for path in _CHROME_PATHS:
        if path and os.path.exists(path):
            return path
    return None


def _xor_mask(data: bytes, mask: bytes) -> bytes:
    return bytes(b ^ mask[i & 3] for i, b in enumerate(data))


class _CDPWebSocket:
    """Minimal stdlib asyncio RFC 6455 WebSocket + flattened-session CDP JSON-RPC client."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self._reader = reader
        self._writer = writer
        self._write_lock = asyncio.Lock()
        self._next_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._event_handler = None
        self._recv_task: asyncio.Task | None = None
        self.closed = asyncio.Event()

    @classmethod
    async def connect(cls, ws_url: str, event_handler=None) -> "_CDPWebSocket":
        parsed = urllib.parse.urlparse(ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "wss" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        reader, writer = await asyncio.open_connection(host, port, limit=16 * 1024 * 1024)
        sec_key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {sec_key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        writer.write(req.encode("ascii"))
        await writer.drain()

        raw_headers = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10.0)
        header_lines = raw_headers.decode("latin1").split("\r\n")
        if "101" not in header_lines[0]:
            writer.close()
            raise RuntimeError(f"WebSocket handshake failed: {header_lines[0]}")

        headers = {}
        for line in header_lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        expected_accept = base64.b64encode(
            hashlib.sha1((sec_key + _WS_GUID).encode("ascii")).digest()
        ).decode("ascii")
        if headers.get("sec-websocket-accept") != expected_accept:
            writer.close()
            raise RuntimeError("WebSocket Sec-WebSocket-Accept mismatch")

        client = cls(reader, writer)
        client._event_handler = event_handler
        client._recv_task = asyncio.create_task(client._recv_loop())
        return client

    async def _send_frame(self, opcode: int, payload: bytes) -> None:
        length = len(payload)
        b1 = 0x80 | (opcode & 0x0F)
        header = bytearray([b1])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        mask = os.urandom(4)
        header.extend(mask)
        masked_payload = _xor_mask(payload, mask) if payload else b""

        async with self._write_lock:
            self._writer.write(bytes(header) + masked_payload)
            await self._writer.drain()

    async def _read_frame(self) -> tuple[bool, int, bytes] | None:
        try:
            head = await self._reader.readexactly(2)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            return None
        b1, b2 = head[0], head[1]
        fin = bool(b1 & 0x80)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F

        if length == 126:
            length = struct.unpack("!H", await self._reader.readexactly(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", await self._reader.readexactly(8))[0]

        mask_key = await self._reader.readexactly(4) if masked else None
        payload = await self._reader.readexactly(length) if length else b""
        if mask_key is not None and payload:
            payload = _xor_mask(payload, mask_key)
        return fin, opcode, payload

    async def _recv_loop(self) -> None:
        fragments: list[bytes] = []
        try:
            while True:
                frame = await self._read_frame()
                if frame is None:
                    break
                fin, opcode, payload = frame
                if opcode == 0x8:  # Close
                    try:
                        await self._send_frame(0x8, b"")
                    except Exception:
                        pass
                    break
                if opcode == 0x9:  # Ping
                    await self._send_frame(0xA, payload)
                    continue
                if opcode == 0xA:  # Pong
                    continue

                if opcode in (0x1, 0x2, 0x0):
                    fragments.append(payload)
                    if not fin:
                        continue
                    full_payload = b"".join(fragments)
                    fragments.clear()
                    if opcode == 0x2:
                        continue
                    msg = json.loads(full_payload.decode("utf-8"))
                    if "id" in msg:
                        fut = self._pending.pop(msg["id"], None)
                        if fut and not fut.done():
                            if "error" in msg:
                                fut.set_exception(RuntimeError(str(msg["error"])))
                            else:
                                fut.set_result(msg.get("result", {}))
                    elif self._event_handler is not None:
                        self._event_handler(msg)
        except Exception:
            pass
        finally:
            self.closed.set()
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("CDP WebSocket closed"))
            self._pending.clear()

    async def call(self, method: str, params: dict | None = None, session_id: str | None = None, timeout: float = 15.0) -> dict:
        if self.closed.is_set():
            raise ConnectionError("CDP WebSocket is closed")
        self._next_id += 1
        cid = self._next_id
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._pending[cid] = fut
        payload = {"id": cid, "method": method, "params": params or {}}
        if session_id:
            payload["sessionId"] = session_id
        await self._send_frame(0x1, json.dumps(payload).encode("utf-8"))
        return await asyncio.wait_for(fut, timeout=timeout)

    async def close(self) -> None:
        if not self.closed.is_set():
            try:
                await self._send_frame(0x8, b"")
            except Exception:
                pass
        try:
            self._writer.close()
        except Exception:
            pass
        if self._recv_task and not self._recv_task.done():
            self._recv_task.cancel()
        self.closed.set()


def _build_preview_html(actual_stream_url: str, is_mp4: bool) -> str:
    if is_mp4:
        script_logic = f"""
            video.src = '{actual_stream_url}';
            video.addEventListener('loadedmetadata', function() {{ player.play(); }});
        """
    else:
        script_logic = f"""
            if (Hls.isSupported()) {{
                const hls = new Hls({{
                    debug: false,
                    enableWorker: true
                }});
                hls.loadSource('{actual_stream_url}');
                hls.attachMedia(video);
                hls.on(Hls.Events.MANIFEST_PARSED, function() {{
                    player.play();
                }});
            }} else if (video.canPlayType('application/vnd.apple.mpegurl')) {{
                video.src = '{actual_stream_url}';
                video.addEventListener('loadedmetadata', function() {{ player.play(); }});
            }}
        """

    return f'''<!DOCTYPE html>
<html>
<head>
    <title>Stream Preview</title>
    <link rel="stylesheet" href="https://cdn.plyr.io/3.7.8/plyr.css" />
    <script src="https://cdn.jsdelivr.net/npm/hls.js@1"></script>
    <script src="https://cdn.plyr.io/3.7.8/plyr.polyfilled.js"></script>
    <style>
        body {{ background: black; margin: 0; padding: 0; overflow: hidden; display: flex; align-items: center; justify-content: center; height: 100vh; width: 100vw; }}
        video {{ width: 100%; height: 100%; }}
        :root {{ --plyr-color-main: #1AE0A1; }}
    </style>
</head>
<body>
    <video id="player" controls playsinline></video>
    <script>
      const video = document.getElementById('player');

      const defaultOptions = {{
          controls: ['play-large', 'play', 'progress', 'current-time', 'duration', 'mute', 'volume', 'captions', 'settings', 'pip', 'airplay', 'fullscreen'],
          seekTime: 10,
          keyboard: {{ focused: true, global: true }}
      }};

        const player = new Plyr(video, defaultOptions);

        {script_logic}
    </script>
</body>
</html>'''


class ChromeSnifferThread(QThread):
    stream_found = Signal(str, dict)
    log_msg = Signal(str)

    preview_requested = Signal(str, dict)
    cookies_fetched = Signal(list)

    def __init__(self, movie_url):
        super().__init__()
        self.movie_url = movie_url
        self.is_running = True
        self.chrome_proc = None
        self.loop = None
        self._cdp: _CDPWebSocket | None = None
        self._primary_target_id: str | None = None
        self._primary_session_id: str | None = None
        self._requests_by_session: dict[str, dict[str, dict]] = {}
        self._preview_routes: dict[tuple[str, str], str] = {}
        self._primary_closed: asyncio.Event | None = None

    def run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.preview_requested.connect(self._handle_preview_request)
        try:
            self.loop.run_until_complete(self._sniff_loop())
        finally:
            self.loop.close()

    def _handle_preview_request(self, stream_url, headers):
        if self.loop and self._cdp and not self._cdp.closed.is_set():
            asyncio.run_coroutine_threadsafe(self._open_preview_tab(stream_url, headers), self.loop)

    def fetch_cookies(self):
        if self.loop and self._cdp and not self._cdp.closed.is_set():
            asyncio.run_coroutine_threadsafe(self._do_fetch_cookies(), self.loop)
        else:
            self.cookies_fetched.emit([])

    async def _do_fetch_cookies(self):
        try:
            cdp = self._cdp
            if cdp is None or cdp.closed.is_set():
                self.cookies_fetched.emit([])
                return
            if self._primary_session_id:
                res = await cdp.call("Network.getAllCookies", session_id=self._primary_session_id)
            else:
                res = await cdp.call("Storage.getCookies")
            self.cookies_fetched.emit(res.get("cookies", []))
        except Exception as e:
            self.log_msg.emit(f"Cookie fetch error: {e}")
            self.cookies_fetched.emit([])

    async def _open_preview_tab(self, stream_url, headers):
        try:
            cdp = self._cdp
            if cdp is None or cdp.closed.is_set():
                return
            self.log_msg.emit("Opening preview tab in Chrome...")

            created = await cdp.call("Target.createTarget", {"url": "about:blank"})
            target_id = created["targetId"]
            attached = await cdp.call(
                "Target.attachToTarget", {"targetId": target_id, "flatten": True}
            )
            session_id = attached["sessionId"]

            await cdp.call("Network.enable", session_id=session_id)
            orig_referer = headers.get("referer", headers.get("Referer", "https://vidsrc.sbs/"))
            await cdp.call(
                "Network.setExtraHTTPHeaders",
                {"headers": {"Referer": orig_referer}},
                session_id=session_id,
            )

            parsed_stream = urllib.parse.urlparse(stream_url)
            base_url = f"{parsed_stream.scheme}://{parsed_stream.netloc}"
            fake_url = f"{base_url}/__local_preview_player__"
            html = _build_preview_html(stream_url, ".mp4" in stream_url.lower())
            self._preview_routes[(session_id, fake_url)] = html

            await cdp.call(
                "Fetch.enable",
                {"patterns": [{"urlPattern": fake_url, "requestStage": "Request"}]},
                session_id=session_id,
            )
            await cdp.call("Page.enable", session_id=session_id)
            await cdp.call("Page.bringToFront", session_id=session_id)
            if self.chrome_proc is not None:
                try:
                    force_foreground_chrome(self.chrome_proc.pid)
                except Exception as e:
                    print(f"Foreground Error: {e}")

            await cdp.call("Page.navigate", {"url": fake_url}, session_id=session_id)
        except Exception as e:
            self.log_msg.emit(f"Preview Error: {str(e)}")

    def _handle_cdp_event(self, msg: dict) -> None:
        method = msg.get("method")
        params = msg.get("params") or {}
        session_id = msg.get("sessionId")

        if method == "Target.attachedToTarget":
            sid = params.get("sessionId")
            info = params.get("targetInfo") or {}
            t_type = info.get("type")
            if sid and t_type in ("page", "iframe"):
                if t_type == "page" and self._primary_target_id is None:
                    self._primary_target_id = info.get("targetId")
                    self._primary_session_id = sid
                self._requests_by_session.setdefault(sid, {})
                asyncio.create_task(self._enable_session_network(sid, t_type))
        elif method == "Target.detachedFromTarget":
            sid = params.get("sessionId")
            if sid:
                self._requests_by_session.pop(sid, None)
        elif method == "Target.targetDestroyed":
            if params.get("targetId") == self._primary_target_id and self._primary_closed is not None:
                self._primary_closed.set()
        elif method == "Network.requestWillBeSent" and session_id:
            req_id = params.get("requestId")
            if req_id:
                req_headers = (params.get("request") or {}).get("headers") or {}
                sess_reqs = self._requests_by_session.setdefault(session_id, {})
                if len(sess_reqs) > 500:
                    sess_reqs.pop(next(iter(sess_reqs)), None)
                sess_reqs[req_id] = req_headers
        elif method == "Network.responseReceived" and session_id:
            req_id = params.get("requestId")
            req_headers = (self._requests_by_session.get(session_id) or {}).pop(req_id, {})
            resp = params.get("response") or {}
            status = int(resp.get("status") or 0)
            if status < 200 or status >= 300:
                return
            url = resp.get("url") or ""
            resp_headers = {k.lower(): v for k, v in (resp.get("headers") or {}).items()}
            ct = str(resp_headers.get("content-type", "")).lower()
            is_hls = "mpegurl" in ct or "application/x-mpegurl" in ct
            is_mp4 = "video/mp4" in ct
            if is_hls or is_mp4 or ".m3u8" in url:
                filtered_headers = {
                    k: v for k, v in req_headers.items()
                    if k.lower() not in ("if-none-match", "if-modified-since")
                }
                self.stream_found.emit(url, filtered_headers)
        elif method == "Fetch.requestPaused" and session_id:
            req_id = params.get("requestId")
            req_url = (params.get("request") or {}).get("url")
            html = self._preview_routes.get((session_id, req_url))
            if html is not None:
                asyncio.create_task(self._fulfill_preview_request(session_id, req_id, html))
            else:
                asyncio.create_task(self._continue_paused_request(session_id, req_id))

    async def _enable_session_network(self, session_id: str, target_type: str) -> None:
        if self._cdp is None or self._cdp.closed.is_set():
            return
        try:
            await self._cdp.call("Network.enable", session_id=session_id)
            if target_type == "page":
                await self._cdp.call("Page.enable", session_id=session_id)
        except Exception:
            pass

    async def _fulfill_preview_request(self, session_id: str, request_id: str, html: str) -> None:
        if self._cdp is None or self._cdp.closed.is_set():
            return
        try:
            body_b64 = base64.b64encode(html.encode("utf-8")).decode("ascii")
            await self._cdp.call(
                "Fetch.fulfillRequest",
                {
                    "requestId": request_id,
                    "responseCode": 200,
                    "responseHeaders": [{"name": "Content-Type", "value": "text/html; charset=utf-8"}],
                    "body": body_b64,
                },
                session_id=session_id,
            )
        except Exception:
            pass

    async def _continue_paused_request(self, session_id: str, request_id: str) -> None:
        if self._cdp is None or self._cdp.closed.is_set():
            return
        try:
            await self._cdp.call("Fetch.continueRequest", {"requestId": request_id}, session_id=session_id)
        except Exception:
            pass

    async def _wait_for_cdp_ws_url(self, port: int) -> str | None:
        deadline = time.monotonic() + 15.0
        version_url = f"http://127.0.0.1:{port}/json/version"
        while self.is_running and time.monotonic() < deadline:
            if self.chrome_proc is not None and self.chrome_proc.poll() is not None:
                return None
            try:
                info = await asyncio.to_thread(net_client.get_json, version_url, timeout=1.5)
                ws_url = info.get("webSocketDebuggerUrl")
                if ws_url:
                    return ws_url
            except Exception:
                pass
            await asyncio.sleep(0.25)
        return None

    async def _sniff_loop(self):
        chrome_path = _find_chrome_executable()
        if not chrome_path:
            self.log_msg.emit("Error: Could not find Google Chrome installed.")
            return

        port = _find_free_port()
        user_data_dir = os.path.join(config_store.APP_DATA_DIR, "chrome_debug_profile")
        os.makedirs(user_data_dir, exist_ok=True)
        self.chrome_proc = subprocess.Popen([
            chrome_path,
            f"--remote-debugging-port={port}",
            "--remote-allow-origins=*",
            f"--user-data-dir={user_data_dir}",
            "--no-default-browser-check",
            "--no-first-run",
            self.movie_url,
        ])

        self._primary_closed = asyncio.Event()
        ws_url = await self._wait_for_cdp_ws_url(port)
        if not self.is_running or not ws_url:
            if self.chrome_proc:
                self.chrome_proc.terminate()
            if self.is_running and not ws_url:
                self.log_msg.emit("Error: Timed out connecting to Chrome DevTools.")
            return

        try:
            force_foreground_chrome(self.chrome_proc.pid)
        except Exception:
            pass

        try:
            self._cdp = await _CDPWebSocket.connect(ws_url, event_handler=self._handle_cdp_event)
            await self._cdp.call("Target.setDiscoverTargets", {"discover": True})

            targets_resp = await self._cdp.call("Target.getTargets")
            page_targets = [
                t for t in targets_resp.get("targetInfos", [])
                if t.get("type") == "page"
            ]
            if not page_targets:
                await asyncio.sleep(1.0)
                targets_resp = await self._cdp.call("Target.getTargets")
                page_targets = [
                    t for t in targets_resp.get("targetInfos", [])
                    if t.get("type") == "page"
                ]

            for t in page_targets:
                tid = t["targetId"]
                attached = await self._cdp.call(
                    "Target.attachToTarget", {"targetId": tid, "flatten": True}
                )
                sid = attached["sessionId"]
                self._requests_by_session.setdefault(sid, {})
                await self._enable_session_network(sid, "page")
                if self._primary_target_id is None:
                    self._primary_target_id = tid
                    self._primary_session_id = sid

            await self._cdp.call(
                "Target.setAutoAttach",
                {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True},
            )

            # Auto-refresh the primary page once after 2 seconds to fix the iframe timeout glitch
            async def auto_refresh():
                await asyncio.sleep(2)
                try:
                    if self._cdp and not self._cdp.closed.is_set() and self._primary_session_id:
                        await self._cdp.call("Page.reload", session_id=self._primary_session_id)
                except Exception:
                    pass

            asyncio.create_task(auto_refresh())

            while self.is_running:
                if self._cdp.closed.is_set() or self._primary_closed.is_set():
                    break
                if self.chrome_proc is not None and self.chrome_proc.poll() is not None:
                    break
                await asyncio.sleep(0.4)

            await self._cdp.close()
        except Exception as e:
            if self.is_running:
                self.log_msg.emit(f"CDP Error: {e}")
        finally:
            self._cdp = None
            if self.chrome_proc:
                try:
                    self.chrome_proc.terminate()
                except Exception:
                    pass

    def stop(self):
        self.is_running = False
        if self.loop and self._cdp and not self._cdp.closed.is_set():
            try:
                asyncio.run_coroutine_threadsafe(self._cdp.close(), self.loop)
            except Exception:
                pass
        if self.chrome_proc:
            try:
                self.chrome_proc.terminate()
            except Exception:
                pass

class ChromeSnifferDialog(QDialog):
    def __init__(self, movie_id, parent=None, media_type="movie", season_number=1, episode_number=1):
        super().__init__(parent.window() if parent else None)
        self.movie_id = movie_id
        self.media_type = media_type
        self.selected_m3u8 = None
        self.embed_url = f"https://vidsrc.sbs/embed/tv/{self.movie_id}/{season_number}/{episode_number}" if self.media_type == "tv" else f"https://vidsrc.sbs/embed/movie/{self.movie_id}"
        self.stream_headers = {}
        self.setWindowTitle("Chrome Stream Sniffer")
        self.resize(500, 300)
        flags = self.windowFlags()
        flags &= ~Qt.WindowContextHelpButtonHint
        flags |= Qt.WindowMinimizeButtonHint
        flags |= Qt.WindowCloseButtonHint
        self.setWindowFlags(flags)
        self.setModal(True)
        
        from ui.theme_manager import ThemeManager
        primary = ThemeManager.get_color("primary")
        complementary = ThemeManager.get_color("complementary")
        
        self.setStyleSheet(f"""
            QDialog {{ 
                background-color: #1A1C23; 
                color: white;
            }}
            QLabel {{ 
                font-size: 14px; 
                color: #E2E8F0;
                font-weight: bold;
            }}
            QComboBox {{ 
                background-color: #2D3748; 
                color: white; 
                border: 1px solid #4A5568; 
                border-radius: 4px; 
                padding: 6px 10px; 
                font-size: 13px;
                combobox-popup: 0;
            }}
            QComboBox::drop-down {{
                border: none;
                width: 35px;
            }}
            QComboBox::down-arrow {{
                image: url(assets/icons/down_arrow.svg);
                width: 16px;
                height: 16px;
            }}
            QComboBox QAbstractItemView {{
                background-color: #2D3748;
                color: white;
                selection-background-color: {primary};
                selection-color: #0F172A;
                border: 1px solid #4A5568;
                outline: none;
            }}
            QPushButton {{ 
                background-color: {primary}; 
                color: #0F172A; 
                border: none; 
                border-radius: 6px; 
                padding: 10px 16px; 
                font-weight: bold; 
                font-size: 14px;
                margin: 2px;
            }}
            QPushButton:hover {{
                margin: 0px;
            }}
            QPushButton:disabled {{ 
                background-color: #334155; 
                color: #94A3B8; 
            }}
            QPushButton#btnPreview {{ 
                background-color: {complementary}; 
                color: white; 
            }}
            QPushButton#btnPreview:hover {{
                margin: 0px;
            }}
            #statusLabel {{ 
                color: {primary}; 
                font-style: italic; 
                font-weight: normal;
                margin-top: 10px;
                margin-bottom: 20px;
            }}
        """)

        layout = QVBoxLayout(self)
        layout.setSpacing(15)
        layout.setContentsMargins(25, 25, 25, 25)
        
        lbl_inst = QLabel("Chrome is opening. Please play the video to capture the stream.")
        lbl_inst.setWordWrap(True)
        layout.addWidget(lbl_inst)
        
        self.lbl_status = QLabel("Status: Starting...")
        self.lbl_status.setObjectName("statusLabel")
        layout.addWidget(self.lbl_status)
        
        layout.addWidget(QLabel("Detected Streams:"))
        self.combo_streams = QComboBox()
        self.combo_streams.setMaxVisibleItems(8)
        self.combo_streams.currentIndexChanged.connect(self._on_combo_changed)
        layout.addWidget(self.combo_streams)
        
        layout.addStretch()
        
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(15)
        self.btn_preview = QPushButton("▶ Preview")
        self.btn_preview.setObjectName("btnPreview")
        self.btn_preview.setEnabled(False)
        self.btn_preview.clicked.connect(self._on_preview)
        
        self.btn_proceed = QPushButton("Download")
        self.btn_proceed.setEnabled(False)
        self.btn_proceed.clicked.connect(self._on_proceed)
        
        btn_layout.addWidget(self.btn_preview)
        btn_layout.addWidget(self.btn_proceed)
        layout.addLayout(btn_layout)
        
        self.thread = ChromeSnifferThread(self.embed_url)
        self.thread.stream_found.connect(self._on_stream_found)
        self.thread.log_msg.connect(self._on_log)
        self.thread.cookies_fetched.connect(self._on_cookies_fetched)
        self.thread.start()

    def changeEvent(self, event):
        if event.type() == QEvent.Type.WindowStateChange:
            if self.isMinimized():
                if self.parentWidget():
                    self.parentWidget().showMinimized()
            elif self.windowState() == Qt.WindowNoState:
                if self.parentWidget() and self.parentWidget().isMinimized():
                    self.parentWidget().showNormal()
        super().changeEvent(event)

    def _on_log(self, msg):
        self.lbl_status.setText(f"Status: {msg}")

    def _on_stream_found(self, url, headers):
        for i in range(self.combo_streams.count()):
            if self.combo_streams.itemText(i) == url:
                return
                
        self.stream_headers[url] = headers
        self.combo_streams.addItem(url)
        self.lbl_status.setText(f"Status: Sniffed {self.combo_streams.count()} streams!")

    def _on_combo_changed(self, index):
        if index >= 0:
            self.btn_proceed.setEnabled(True)
            self.btn_preview.setEnabled(True)
        else:
            self.btn_proceed.setEnabled(False)
            self.btn_preview.setEnabled(False)

    def _on_preview(self):
        current_text = self.combo_streams.currentText()
        if not current_text: return
        
        headers = self.stream_headers.get(current_text, {})
        # Tell the CDP sniffer thread to open a new tab with our hls.js player,
        # completely bypassing CORS natively!
        self.thread.preview_requested.emit(current_text, headers)

    def _on_proceed(self):
        current_text = self.combo_streams.currentText()
        if current_text:
            self.selected_m3u8 = current_text
            self.btn_proceed.setText("Fetching cookies...")
            self.btn_proceed.setEnabled(False)
            self.thread.fetch_cookies()

    def _on_cookies_fetched(self, cookies):
        self.sniffed_cookies = cookies
        self.accept()

    def get_selection(self):
        return {
            'm3u8_url': self.selected_m3u8,
            'embed_url': self.embed_url,
            'cookies': getattr(self, 'sniffed_cookies', []),
            'headers': self.stream_headers.get(self.selected_m3u8, {})
        }

    def closeEvent(self, event):
        self.thread.stop()
        self.thread.wait(2000)
        super().closeEvent(event)

    def reject(self):
        self.thread.stop()
        self.thread.wait(2000)
        super().reject()
