from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import vilma.media as media


def _probe_payload(duration="10.123", format_name="mov,mp4", streams=None):
    if streams is None:
        streams = [
            {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
            {"codec_type": "audio", "codec_name": "aac"},
        ]
    return json.dumps(
        {"format": {"duration": duration, "format_name": format_name}, "streams": streams}
    )


@patch("vilma.media.shutil.which", return_value="/usr/bin/ffprobe")
@patch("vilma.media.subprocess.run")
def test_probe_ok(mock_run, mock_which):
    mock_run.return_value = MagicMock(returncode=0, stdout=_probe_payload(), stderr="")
    out = media.probe("/tmp/a.mp4")
    assert out["duration_seconds"] == pytest.approx(10.123)
    assert out["format_name"] == "mov,mp4"
    assert out["has_audio"] is True
    assert out["has_video"] is True
    assert out["width"] == 1920
    assert out["height"] == 1080
    # ffprobe args check
    args = mock_run.call_args[0][0]
    assert "-show_entries" in args
    assert "format=duration,format_name:stream=codec_type,codec_name,width,height" in args
    assert args[-1] == "/tmp/a.mp4"


@patch("vilma.media.shutil.which", return_value="/usr/bin/ffprobe")
@patch("vilma.media.subprocess.run")
def test_probe_url_passthrough(mock_run, mock_which):
    mock_run.return_value = MagicMock(returncode=0, stdout=_probe_payload(), stderr="")
    media.probe("https://example.invalid/presigned?sig=abc")
    assert mock_run.call_args[0][0][-1].startswith("https://")


@patch("vilma.media.shutil.which", return_value="/usr/bin/ffprobe")
@patch("vilma.media.subprocess.run")
def test_probe_no_audio(mock_run, mock_which):
    payload = _probe_payload(
        streams=[{"codec_type": "video", "codec_name": "h264", "width": 640, "height": 480}]
    )
    mock_run.return_value = MagicMock(returncode=0, stdout=payload, stderr="")
    with pytest.raises(media.MediaError, match="no audio track"):
        media.probe("/tmp/noaudio.mp4")


@patch("vilma.media.shutil.which", return_value="/usr/bin/ffprobe")
@patch(
    "vilma.media.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="ffprobe", timeout=60)
)
def test_probe_timeout(mock_run, mock_which):
    with pytest.raises(media.MediaError, match="timeout reading media"):
        media.probe("/tmp/a.mp4")


@patch("vilma.media.shutil.which", return_value=None)
def test_probe_ffprobe_missing(mock_which):
    with pytest.raises(media.MediaError, match="ffprobe not installed"):
        media.probe("/tmp/a.mp4")


@patch("vilma.media.shutil.which", return_value="/usr/bin/ffprobe")
@patch("vilma.media.subprocess.run")
def test_probe_unreadable(mock_run, mock_which):
    mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="error")
    with pytest.raises(media.MediaError, match="unreadable or unreachable media"):
        media.probe("/nope.mp4")


@patch("vilma.media.shutil.which", return_value="/usr/bin/ffprobe")
@patch("vilma.media.subprocess.run")
def test_probe_incomplete_metadata(mock_run, mock_which):
    mock_run.return_value = MagicMock(returncode=0, stdout=json.dumps({"format": {}}), stderr="")
    with pytest.raises(media.MediaError, match="incomplete media metadata"):
        media.probe("/tmp/a.mp4")


@patch("vilma.media.shutil.which", return_value="/usr/bin/ffprobe")
@patch("vilma.media.subprocess.run")
def test_probe_incomplete_json(mock_run, mock_which):
    mock_run.return_value = MagicMock(returncode=0, stdout="not json", stderr="")
    with pytest.raises(media.MediaError, match="incomplete media metadata"):
        media.probe("/tmp/a.mp4")


@patch("vilma.media.shutil.which", return_value="/usr/bin/ffprobe")
@patch("vilma.media.subprocess.run")
def test_probe_audio_only_no_video_dimensions(mock_run, mock_which):
    payload = _probe_payload(streams=[{"codec_type": "audio", "codec_name": "aac"}])
    mock_run.return_value = MagicMock(returncode=0, stdout=payload, stderr="")
    out = media.probe("/tmp/audio.mp3")
    assert out["has_video"] is False
    assert out["width"] is None
    assert out["height"] is None


# extract_audio


@patch("vilma.media.shutil.which", return_value="/usr/bin/ffmpeg")
@patch("vilma.media.subprocess.run")
def test_extract_ok(mock_run, mock_which, tmp_path):
    # simulate ffmpeg creating output file
    def fake_run(args, **kwargs):
        target = Path(args[-1])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"fake-mp3-data")
        return MagicMock(returncode=0)

    mock_run.side_effect = fake_run
    data = media.extract_audio(str(tmp_path / "in.mp4"), bitrate="24k", tmp_dir=tmp_path)
    assert data == b"fake-mp3-data"
    # cleanup
    assert not any(tmp_path.glob(".vilma-extract-*.mp3"))
    args = mock_run.call_args[0][0]
    assert "-vn" in args and "-ac" in args and "1" in args
    assert "-ar" in args and "16000" in args
    assert "-b:a" in args and "24k" in args
    assert "-f" in args and "mp3" in args


@patch("vilma.media.shutil.which", return_value=None)
def test_extract_ffmpeg_missing(mock_which):
    with pytest.raises(media.MediaError, match="ffmpeg not installed"):
        media.extract_audio("/tmp/in.mp4")


@patch("vilma.media.shutil.which", return_value="/usr/bin/ffmpeg")
@patch(
    "vilma.media.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="ffmpeg", timeout=900)
)
def test_extract_timeout(mock_run, mock_which, tmp_path):
    with pytest.raises(media.MediaError, match="timeout extracting audio"):
        media.extract_audio("/tmp/in.mp4", tmp_dir=tmp_path)


@patch("vilma.media.shutil.which", return_value="/usr/bin/ffmpeg")
@patch("vilma.media.subprocess.run")
def test_extract_failed_returncode(mock_run, mock_which, tmp_path):
    mock_run.return_value = MagicMock(returncode=1)
    with pytest.raises(media.MediaError, match="audio extraction failed"):
        media.extract_audio("/tmp/in.mp4", tmp_dir=tmp_path)


@patch("vilma.media.shutil.which", return_value="/usr/bin/ffmpeg")
@patch("vilma.media.subprocess.run")
def test_extract_failed_empty_file(mock_run, mock_which, tmp_path):
    def fake_empty(args, **kwargs):
        Path(args[-1]).write_bytes(b"")
        return MagicMock(returncode=0)

    mock_run.side_effect = fake_empty
    with pytest.raises(media.MediaError, match="audio extraction failed"):
        media.extract_audio("/tmp/in.mp4", tmp_dir=tmp_path)


def test_is_supported_extension():
    assert media.is_supported_extension("video.MP4")
    assert media.is_supported_extension("/path/to/audio.m4a")
    assert not media.is_supported_extension("doc.pdf")
    assert not media.is_supported_extension("noext")


def test_supported_extensions_set():
    assert ".mp4" in media.SUPPORTED_EXTENSIONS
    assert ".wav" in media.SUPPORTED_EXTENSIONS
    assert ".opus" in media.SUPPORTED_EXTENSIONS
