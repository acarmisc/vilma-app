"""ffprobe/ffmpeg helpers — no config/store dependency."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

SUPPORTED_EXTENSIONS = {
    ".mp4",
    ".mov",
    ".mkv",
    ".webm",
    ".avi",
    ".mp3",
    ".m4a",
    ".wav",
    ".ogg",
    ".flac",
    ".aac",
    ".wma",
    ".opus",
}


def is_supported_extension(filename: str) -> bool:
    return Path(filename).suffix.lower() in SUPPORTED_EXTENSIONS


class MediaError(Exception):
    """User-facing media error (i18n-ready, English)."""


def probe(path_or_url: str) -> dict:
    """Probe media via ffprobe.

    Returns {"duration_seconds": float, "format_name": str, "has_audio": bool,
             "has_video": bool, "width": int|None, "height": int|None}
    """
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise MediaError("ffprobe not installed")

    try:
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration,format_name:stream=codec_type,codec_name,width,height",
                "-of",
                "json",
                path_or_url,
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise MediaError("timeout reading media") from None
    except FileNotFoundError:
        raise MediaError("ffprobe not installed") from None

    if result.returncode != 0:
        raise MediaError("unreadable or unreachable media")

    try:
        payload = json.loads(result.stdout or "{}")
        fmt = payload["format"]
        duration = float(fmt["duration"])
        format_name = fmt.get("format_name", "")
        if not isinstance(format_name, str):
            format_name = str(format_name)
        streams = payload.get("streams", [])
        if not isinstance(streams, list):
            raise ValueError("streams not a list")
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        raise MediaError("incomplete media metadata") from None

    has_audio = any(s.get("codec_type") == "audio" for s in streams if isinstance(s, dict))
    has_video = any(s.get("codec_type") == "video" for s in streams if isinstance(s, dict))

    if not has_audio:
        raise MediaError("no audio track")

    width: int | None = None
    height: int | None = None
    for s in streams:
        if not isinstance(s, dict):
            continue
        if s.get("codec_type") == "video":
            w = s.get("width")
            h = s.get("height")
            # width/height may be int or stringified int
            try:
                if w is not None:
                    width = int(w)
                if h is not None:
                    height = int(h)
            except (TypeError, ValueError):
                continue
            break

    return {
        "duration_seconds": round(duration, 3),
        "format_name": format_name,
        "has_audio": has_audio,
        "has_video": has_video,
        "width": width,
        "height": height,
    }


def extract_audio(input_path: str, *, bitrate: str = "24k", tmp_dir: Path | None = None) -> bytes:
    """Extract audio to mono 16kHz MP3 bytes via ffmpeg."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise MediaError("ffmpeg not installed")

    if tmp_dir is not None:
        base_dir = Path(tmp_dir)
    else:
        env_dir = os.environ.get("VILMA_DATA_DIR")
        base_dir = Path(env_dir) if env_dir else Path(tempfile.gettempdir())

    # ensure dir exists (no-op for system tmp)
    try:
        base_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        # fallback to system tmp if custom dir not creatable
        base_dir = Path(tempfile.gettempdir())

    target = base_dir / f".vilma-extract-{os.getpid()}-{uuid.uuid4().hex}.mp3"

    try:
        try:
            result = subprocess.run(
                [
                    ffmpeg,
                    "-v",
                    "error",
                    "-y",
                    "-i",
                    input_path,
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-b:a",
                    bitrate,
                    "-f",
                    "mp3",
                    str(target),
                ],
                capture_output=True,
                timeout=900,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise MediaError("timeout extracting audio") from None
        except FileNotFoundError:
            raise MediaError("ffmpeg not installed") from None

        if result.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
            raise MediaError("audio extraction failed")

        return target.read_bytes()
    finally:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
