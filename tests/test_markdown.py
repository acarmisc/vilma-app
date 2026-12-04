from vilma.markdown import render_markdown, render_srt, render_vtt, render_txt, _md_cell, _format_time_hms
from vilma.schemas import Minutes


def test_md_cell():
    assert _md_cell("a|b") == "a\\|b"
    assert _md_cell("a\nb") == "a<br>b"

def test_format_time_hms():
    assert _format_time_hms(0) == "00:00"
    assert _format_time_hms(3661) == "01:01:01"

def test_render_markdown():
    m = Minutes(summary="hello", decisions=[], actions=[], open_questions=[])
    md = render_markdown({"title": "Test", "duration_seconds": 60}, m, None)
    assert "# Minuta" in md
    assert "hello" in md

def test_render_srt():
    segs = [{"start": 0, "end": 1.5, "text": "hi"}]
    srt = render_srt(segs)
    assert "00:00:00,000 --> 00:00:01,500" in srt
    assert "hi" in srt

def test_render_vtt():
    segs = [{"start": 0, "end": 1, "text": "hi"}]
    vtt = render_vtt(segs)
    assert vtt.startswith("WEBVTT")
    assert "00:00:00.000" in vtt

def test_render_txt():
    segs = [{"text": "a"}, {"text": "b"}]
    assert render_txt(segs) == "a\nb"
