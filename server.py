"""
Rippr backend.

Local run:
    python server.py

Production run:
    gunicorn server:app
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.utils import secure_filename

try:
    import yt_dlp
except Exception as exc:  # pragma: no cover - exercised indirectly by health checks
    yt_dlp = None
    YTDLP_IMPORT_ERROR = str(exc)
else:
    YTDLP_IMPORT_ERROR = ""


APP_NAME = "Rippr"
APP_VERSION = "1.1.0"
BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = Path(os.getenv("RIPPR_DOWNLOAD_DIR", str(BASE_DIR / "downloads"))).resolve()
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "5000"))
DEBUG = os.getenv("FLASK_DEBUG", "0") == "1"
MAX_URL_LENGTH = int(os.getenv("RIPPR_MAX_URL_LENGTH", "2048"))
FILE_TTL_SECONDS = int(os.getenv("RIPPR_MAX_FILE_AGE_SECONDS", "3600"))
CLEANUP_INTERVAL_SECONDS = int(os.getenv("RIPPR_CLEANUP_INTERVAL_SECONDS", "600"))

ALLOWED_FORMATS = {"mp3", "mp4", "webm"}
ALLOWED_QUALITIES = {"best", "1080", "720", "480"}
IGNORED_DOWNLOAD_SUFFIXES = {".part", ".ytdl", ".temp"}

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config["JSON_SORT_KEYS"] = False


def _resolve_ffmpeg() -> tuple[Path | None, str, str]:
    system_path = shutil.which("ffmpeg")
    if system_path:
        return Path(system_path), "system", ""

    try:
        import imageio_ffmpeg
    except Exception as exc:
        return None, "missing", str(exc)

    try:
        bundled_path = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        return None, "missing", str(exc)

    if bundled_path:
        return Path(bundled_path), "bundled", ""
    return None, "missing", "imageio-ffmpeg did not return an executable path"


FFMPEG_PATH, FFMPEG_SOURCE, FFMPEG_ERROR = _resolve_ffmpeg()
FFMPEG_READY = FFMPEG_PATH is not None


def _cleanup_loop() -> None:
    while True:
        time.sleep(CLEANUP_INTERVAL_SECONDS)
        cutoff = time.time() - FILE_TTL_SECONDS
        for path in DOWNLOAD_DIR.iterdir():
            if not path.is_file():
                continue
            if path.stat().st_mtime < cutoff:
                try:
                    path.unlink()
                except OSError:
                    app.logger.debug("Skipping cleanup for %s", path, exc_info=True)


threading.Thread(target=_cleanup_loop, daemon=True).start()


@app.after_request
def add_response_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


@app.get("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/favicon.ico")
@app.get("/apple-touch-icon.png")
@app.get("/apple-touch-icon-precomposed.png")
def favicon():
    return send_from_directory(BASE_DIR, "favicon.svg")


@app.get("/favicon.svg")
def favicon_svg():
    return send_from_directory(BASE_DIR, "favicon.svg")


@app.get("/healthz")
@app.get("/api/health")
def healthcheck():
    yt_dlp_ready = yt_dlp is not None
    download_dir_writable = os.access(DOWNLOAD_DIR, os.W_OK)
    ready = yt_dlp_ready and download_dir_writable

    notes = []
    if not yt_dlp_ready:
        notes.append("Install Python dependencies before downloads will work.")
    if not FFMPEG_READY:
        notes.append("ffmpeg is unavailable, so MP3 is disabled and video may fall back to single-file formats.")
    elif FFMPEG_SOURCE == "bundled":
        notes.append("Rippr is using the bundled ffmpeg binary from imageio-ffmpeg.")
    if not download_dir_writable:
        notes.append("The download directory is not writable.")

    return jsonify(
        {
            "app": APP_NAME,
            "version": APP_VERSION,
            "status": "ok" if ready and FFMPEG_READY else "degraded",
            "ready": ready,
            "checks": {
                "yt_dlp": yt_dlp_ready,
                "ffmpeg": FFMPEG_READY,
                "ffmpeg_source": FFMPEG_SOURCE,
                "download_dir_writable": download_dir_writable,
            },
            "capabilities": {
                "video_downloads": yt_dlp_ready and download_dir_writable,
                "audio_downloads": yt_dlp_ready and download_dir_writable and FFMPEG_READY,
                "single_file_fallback": yt_dlp_ready and download_dir_writable and not FFMPEG_READY,
            },
            "runtime": {
                "download_dir": str(DOWNLOAD_DIR),
                "file_ttl_seconds": FILE_TTL_SECONDS,
                "cleanup_interval_seconds": CLEANUP_INTERVAL_SECONDS,
                "port": PORT,
            },
            "notes": notes,
            "errors": {
                "yt_dlp_import_error": YTDLP_IMPORT_ERROR,
                "ffmpeg_error": FFMPEG_ERROR,
            },
        }
    )


@app.get("/downloads/<path:filename>")
def serve_file(filename: str):
    return send_from_directory(DOWNLOAD_DIR, filename, as_attachment=True)


@app.post("/api/download")
def download_video():
    payload = request.get_json(silent=True) or {}
    url = str(payload.get("url", "")).strip()
    output_format = str(payload.get("format", "mp4")).strip().lower()
    quality = str(payload.get("quality", "best")).strip().lower()

    validation_error = _validate_request(url, output_format, quality)
    if validation_error:
        return jsonify({"error": validation_error}), 400

    if yt_dlp is None:
        return (
            jsonify(
                {
                    "error": "yt-dlp is not installed on this server. Install dependencies or use the Docker deployment path."
                }
            ),
            503,
        )

    if not os.access(DOWNLOAD_DIR, os.W_OK):
        return jsonify({"error": "The download directory is not writable on this server."}), 500

    if output_format == "mp3" and not FFMPEG_READY:
        return (
            jsonify(
                {
                    "error": "MP3 conversion requires ffmpeg. Deploy with Docker or install ffmpeg on the server first."
                }
            ),
            503,
        )

    download_id = uuid.uuid4().hex[:10]
    temp_output = str(DOWNLOAD_DIR / f"{download_id}.%(ext)s")
    ydl_opts = _build_ydl_options(temp_output, output_format, quality)

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as exc:
        message, status = _friendly_download_error(exc)
        return jsonify({"error": message}), status

    downloaded_path = _find_downloaded_file(download_id)
    if downloaded_path is None:
        return jsonify({"error": "Download completed, but Rippr could not locate the output file."}), 500

    title = str((info or {}).get("title") or "video")
    final_path = _rename_download(downloaded_path, title, download_id)
    platform = _detect_platform(url)
    warning = _download_warning(output_format)

    return jsonify(
        {
            "title": title[:120],
            "thumbnail": (info or {}).get("thumbnail", ""),
            "platform": platform,
            "format": final_path.suffix.lstrip(".").upper(),
            "filesize": _human_size(final_path.stat().st_size),
            "duration": _format_duration((info or {}).get("duration")),
            "filename": final_path.name,
            "download_url": f"/downloads/{final_path.name}",
            "warning": warning,
        }
    )


def _validate_request(url: str, output_format: str, quality: str) -> str:
    if not url:
        return "Paste a video URL first."
    if len(url) > MAX_URL_LENGTH:
        return "That URL is too long."

    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return "Enter a valid http:// or https:// URL."

    if output_format not in ALLOWED_FORMATS:
        return "Unsupported format requested."
    if quality not in ALLOWED_QUALITIES:
        return "Unsupported quality requested."
    return ""


def _build_ydl_options(output_template: str, output_format: str, quality: str) -> dict[str, Any]:
    base_options: dict[str, Any] = {
        "outtmpl": output_template,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 2,
    }
    if FFMPEG_PATH:
        base_options["ffmpeg_location"] = str(FFMPEG_PATH)

    if output_format == "mp3":
        base_options["format"] = "bestaudio/best"
        base_options["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ]
        return base_options

    base_options["format"] = _build_video_selector(output_format, quality)
    if FFMPEG_READY:
        base_options["merge_output_format"] = output_format
    return base_options


def _build_video_selector(output_format: str, quality: str) -> str:
    ext = output_format if output_format in {"mp4", "webm"} else "mp4"

    if FFMPEG_READY:
        if quality == "best":
            return f"bestvideo[ext={ext}]+bestaudio/best"
        return f"bestvideo[ext={ext}][height<={quality}]+bestaudio/best[height<={quality}]"

    if quality == "best":
        return f"best[ext={ext}]/best"
    return f"best[ext={ext}][height<={quality}]/best[height<={quality}]/best"


def _find_downloaded_file(download_id: str) -> Path | None:
    candidates = [
        path
        for path in DOWNLOAD_DIR.glob(f"{download_id}.*")
        if path.is_file() and path.suffix not in IGNORED_DOWNLOAD_SUFFIXES
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return candidates[0]


def _rename_download(path: Path, title: str, download_id: str) -> Path:
    safe_stem = secure_filename(title).strip("._")[:80] or "video"
    final_name = f"{safe_stem}-{download_id}{path.suffix.lower()}"
    final_path = DOWNLOAD_DIR / final_name
    if final_path == path:
        return path

    try:
        path.replace(final_path)
    except OSError:
        app.logger.warning("Could not rename %s to %s", path, final_path, exc_info=True)
        return path
    return final_path


def _download_warning(output_format: str) -> str:
    if output_format == "mp3":
        return ""
    if not FFMPEG_READY:
        return "ffmpeg is missing on this server, so Rippr used single-file formats when possible."
    if FFMPEG_SOURCE == "bundled":
        return "Rippr used its bundled ffmpeg binary for this download."
    return ""


def _friendly_download_error(exc: Exception) -> tuple[str, int]:
    message = str(exc).strip()
    lowered = message.lower()

    if "private video" in lowered:
        return "This video is private.", 400
    if "unsupported url" in lowered:
        return "This link is not supported by yt-dlp.", 400
    if "sign in" in lowered or "login" in lowered:
        return "This link requires a logged-in session and cannot be downloaded from this server.", 400
    if "not available" in lowered:
        return "This video is not available right now or is blocked in this region.", 400
    if "requested format is not available" in lowered:
        return "That quality or container is not available for this video.", 400
    if "ffmpeg" in lowered:
        return "ffmpeg is required for that download mode. Install it locally or deploy with Docker.", 503

    app.logger.exception("Unhandled download failure")
    return f"Download failed: {message[:180] or 'unknown error'}", 500


def _detect_platform(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if "youtube.com" in host or "youtu.be" in host:
        return "YouTube"
    if "instagram.com" in host:
        return "Instagram"
    if "twitter.com" in host or "x.com" in host:
        return "Twitter / X"
    return "Video"


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def _format_duration(seconds: Any) -> str:
    if not seconds:
        return ""
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


if __name__ == "__main__":
    print(f"\n  {APP_NAME} is running -> http://localhost:{PORT}\n")
    app.run(host=HOST, port=PORT, debug=DEBUG)
