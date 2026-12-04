from vilma.schemas import Minutes, ReviewUpdate, RunCreate, effective_segments, filter_evidence


def test_run_create_accepts_any_filename():
    r = RunCreate(filename="audio.m4a", content_type="audio/m4a", size_bytes=10, language="auto")
    assert r.filename == "audio.m4a"
    r2 = RunCreate(filename="clip.webm", content_type="video/webm", size_bytes=10)
    assert r2.filename == "clip.webm"


def test_run_create_language_defaults_auto():
    r = RunCreate(filename="a.mp4", content_type="video/mp4", size_bytes=10)
    assert r.language == "auto"


def test_review_update_has_text_edits():
    u = ReviewUpdate(expected_revision=1, speakers={"s1": "Alice"}, text_edits={"s00001": "hello"})
    assert u.text_edits == {"s00001": "hello"}


def test_effective_segments_applies_corrections():
    transcript = {"segments": [{"id": "s1", "speaker_id": "speaker_1", "text": "hi"}]}
    atts = {"speakers": {"speaker_1": "Alice"}, "corrections": {"s1": "speaker_2"}}
    segs = effective_segments(transcript, atts)
    assert segs[0]["speaker_id"] == "speaker_2"


def test_filter_evidence_drops_unknown_ids():
    m = Minutes(
        summary="ok",
        decisions=[{"text": "d", "segment_ids": ["s1", "bad"]}],
        actions=[],
        open_questions=[],
    )
    filtered = filter_evidence(m, {"s1"})
    assert filtered.decisions[0].segment_ids == ["s1"]
