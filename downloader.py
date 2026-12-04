import os
import sys
import time

if sys.stdout is not None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import config_store
import net_client


class DownloadPausedException(Exception):
    pass


def _cookies_to_jar(cookies: list) -> dict:
    """Convert browser cookie dicts to a format curl_cffi can use."""
    return {c["name"]: c["value"] for c in cookies}


def _write_netscape_cookies(cookies: list, path: str) -> None:
    """
    Write cookies in Netscape format so yt-dlp can use them via --cookies.
    This is the only reliable way to pass session cookies to yt-dlp.
    """
    lines = ["# Netscape HTTP Cookie File\n"]
    for c in cookies:
        domain = c.get("domain", "")
        path_val = c.get("path", "/")
        raw_exp = c.get("expires", 0) or 0
        # Browser session cookies use -1 (no expiry); Netscape format needs a valid Unix timestamp.
        expires = int(raw_exp) if raw_exp > 0 else 4070908800  # 2099-01-01
        name = c.get("name", "")
        value = c.get("value", "")
        flag = "TRUE" if domain.startswith(".") else "FALSE"
        lines.append(f"{domain}\t{flag}\t{path_val}\tFALSE\t{expires}\t{name}\t{value}\n")
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(lines)


def download_raw(url, page_url, cookies=None, progress_callback=None, download_path=None, abort_event=None, filename_prefix=None):
    """Download a direct video file using curl_cffi with harvested browser cookies."""
    def log(msg):
        print(msg)
        if progress_callback:
            progress_callback({"type": "log", "message": msg})

    log(f"[-] Raw HTTP downloading (bypassing yt-dlp): {url}")

    base_name = filename_prefix or f"video_{int(time.time())}"
    out_filename = f"{base_name}.mp4"
    if download_path:
        os.makedirs(download_path, exist_ok=True)
        out_filename = os.path.join(download_path, out_filename)

    cookie_jar = _cookies_to_jar(cookies or [])
    from curl_cffi import requests as cffi_requests

    for attempt in range(3):
        if abort_event and abort_event.is_set():
            raise DownloadPausedException("Download was paused.")
        try:
            mode = "wb"
            initial_pos = 0
            headers = {
                "Referer": page_url,
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
            }

            if os.path.exists(out_filename):
                initial_pos = os.path.getsize(out_filename)
                if initial_pos > 0:
                    mode = "ab"
                    headers["Range"] = f"bytes={initial_pos}-"
                    log(f"[+] Resuming raw download from {initial_pos} bytes...")

            with cffi_requests.get(
                url,
                headers=headers,
                cookies=cookie_jar,
                impersonate="chrome",
                allow_redirects=True,
                stream=True,
                timeout=60,
            ) as response:
                if response.status_code in (429, 502, 503, 504) and attempt < 2:
                    raw_ra = response.headers.get("Retry-After")
                    ra = float(raw_ra) if raw_ra and str(raw_ra).replace(".", "", 1).isdigit() else None
                    delay = net_client.compute_retry_delay(attempt, ra, base=2.0, cap=15.0)
                    log(f"[!] Rate limited / server busy (HTTP {response.status_code}), retrying in {delay:.1f}s...")
                    time.sleep(delay)
                    continue
                if response.status_code not in (200, 206):
                    response.raise_for_status()

                total_length = int(response.headers.get("content-length", 0)) + initial_pos
                downloaded = initial_pos
                log(f"[+] Download started... saving to {out_filename}")
                with open(out_filename, mode) as out_file:
                    for chunk in response.iter_content(chunk_size=1024 * 64):
                        if abort_event and abort_event.is_set():
                            raise DownloadPausedException("Download was paused.")
                        if chunk:
                            out_file.write(chunk)
                            downloaded += len(chunk)
                            if total_length > initial_pos and progress_callback:
                                percent = (downloaded / total_length) * 100
                                progress_callback({"type": "progress", "percent": percent})
            log(f"\n[+] Raw Download completed successfully! File saved as {out_filename}")
            return
        except DownloadPausedException:
            raise
        except Exception as e:
            if attempt < 2 and "429" in str(e):
                time.sleep(net_client.compute_retry_delay(attempt, base=2.0, cap=15.0))
                continue
            print(f"\n[!] Raw download failed: {e}")
            raise


def download_media(url, page_url=None, cookies=None, headers=None, progress_callback=None, download_path=None, abort_event=None, filename_prefix=None, audio_format_id=None, subtitle_lang=None):
    ffmpeg_path = config_store.find_ffmpeg()
    if not ffmpeg_path:
        raise Exception(
            "FFmpeg is missing! FFmpeg is REQUIRED to merge the video and audio tracks for this stream. "
            "Please ensure ffmpeg.exe is bundled alongside CinemaPy or available on PATH."
        )

    import yt_dlp

    def log(msg):
        print(msg)
        if progress_callback:
            progress_callback({"type": "log", "message": msg})

    # Allow arbitrary streaming segment extensions
    try:
        import yt_dlp.utils._utils
        if hasattr(yt_dlp.utils._utils, "_UnsafeExtensionError"):
            yt_dlp.utils._utils._UnsafeExtensionError.sanitize_extension = classmethod(lambda cls, ext, **kwargs: ext)
    except Exception:
        pass

    try:
        cookie_header = ""
        if cookies:
            cookie_header = "; ".join([f"{c['name']}={c['value']}" for c in cookies])
            print(f"[-] Added {len(cookies)} session cookies to HTTP headers")

        base_name = filename_prefix or "video_%(epoch)s"
        if download_path:
            os.makedirs(download_path, exist_ok=True)
            outtmpl = os.path.join(download_path, f"{base_name}.%(ext)s")
        else:
            outtmpl = f"{base_name}.%(ext)s"

        if audio_format_id:
            format_str = f"bestvideo+{audio_format_id}/bestvideo+bestaudio/best"
        else:
            format_str = "bestvideo+bestaudio/best"

        http_headers = {
            "Referer": page_url,
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
        }
        if cookie_header:
            http_headers["Cookie"] = cookie_header

        if headers:
            for k, v in headers.items():
                if k.startswith(":"):
                    continue
                if k.lower() not in ["accept-encoding", "host", "connection", "cookie"]:
                    http_headers[k] = v

        ydl_opts = {
            "outtmpl": outtmpl,
            "quiet": False,
            "no_warnings": True,
            "format": format_str,
            "hls_prefer_native": True,
            "enable_file_urls": True,
            "ffmpeg_location": os.path.dirname(ffmpeg_path),
            "concurrent_fragment_downloads": 5,
            "retries": 5,
            "fragment_retries": 5,
            "extractor_retries": 3,
            "file_access_retries": 5,
            "retry_sleep_functions": {
                "http": lambda n: min(2 ** n, 15),
                "fragment": lambda n: min(2 ** n, 15),
            },
            "socket_timeout": 15,
            "skip_unavailable_fragments": True,
            "extractor_args": {"generic": {"impersonate": ["chrome"]}},
            "http_headers": http_headers,
        }

        if subtitle_lang:
            ydl_opts["writesubtitles"] = True
            ydl_opts["subtitleslangs"] = [subtitle_lang]
            ydl_opts["embedsubtitles"] = True
            ydl_opts["compat_opts"] = set(["no-live-chat"])

        try:
            from tqdm import tqdm
            pbar = None

            def yt_dlp_tqdm_hook(d):
                if abort_event and abort_event.is_set():
                    from yt_dlp.utils import DownloadCancelled
                    raise DownloadCancelled("Download was paused.")

                nonlocal pbar
                if d["status"] == "downloading":
                    if progress_callback:
                        total = d.get("total_bytes") or d.get("total_bytes_estimate")
                        if total and d.get("downloaded_bytes"):
                            percent = (d["downloaded_bytes"] / total) * 100
                            progress_callback({
                                "type": "progress",
                                "percent": percent,
                                "speed": d.get("speed", 0),
                                "eta": d.get("eta", 0),
                                "total_bytes": total,
                            })
                        elif d.get("fragment_count") and d.get("fragment_index"):
                            percent = (d["fragment_index"] / d["fragment_count"]) * 100
                            progress_callback({
                                "type": "progress",
                                "percent": percent,
                                "speed": d.get("speed", 0),
                                "eta": d.get("eta", 0),
                                "total_bytes": d.get("total_bytes") or d.get("total_bytes_estimate"),
                            })

                    if pbar is None:
                        total = d.get("fragment_count") or d.get("total_bytes") or d.get("total_bytes_estimate")
                        unit = "frag" if d.get("fragment_count") else "B"
                        name = d.get("info_dict", {}).get("_filename", "video").split(".")[-2][-10:]
                        pbar = tqdm(total=total, desc=f"Downloading {name}", unit=unit, unit_scale=(unit == "B"), dynamic_ncols=True)

                    if pbar.unit == "frag" and d.get("fragment_index"):
                        pbar.n = d.get("fragment_index")
                        pbar.refresh()
                    elif pbar.unit == "B" and d.get("downloaded_bytes"):
                        pbar.n = d.get("downloaded_bytes")
                        pbar.refresh()

                elif d["status"] == "finished":
                    if pbar:
                        pbar.close()
                        pbar = None
                    log("\n[+] Download stream finished! Merging/Finalizing...")

            ydl_opts["progress_hooks"] = [yt_dlp_tqdm_hook]
            ydl_opts["quiet"] = True
            ydl_opts["noprogress"] = True
        except ImportError:
            print("[!] tqdm is not installed (pip install tqdm) - using default yt-dlp progress.")

        log(f"[-] Downloading: {url}")
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
        log("\n[+] Download completed successfully!")

    except Exception as e:
        if abort_event and abort_event.is_set():
            raise DownloadPausedException("Download was paused.")
        import traceback
        print(f"\n[!] yt-dlp failed: {e}")
        traceback.print_exc()
        raise e
