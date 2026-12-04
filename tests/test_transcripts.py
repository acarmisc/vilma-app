import pytest
from vilma.transcripts import canonicalize_speakers, effective_segments, filter_evidence, normalize_segments
from vilma.schemas import Minutes


def test_normalize_segments_with_speakers():
    payload = {"segments": [{"start": 0, "end": 2, "speaker_id": "spk_a", "text": "hello"}, {"start": 2, "end": 4, "speaker": "spk_b", "text": "world"}]}
    segs = normalize_segments(payload)
    assert len(segs) == 2
    assert segs[0]["speaker_id"] == "SPEAKER_01"
    assert segs[1]["speaker_id"] == "SPEAKER_02"


def test_normalize_segments_words():
    payload = {"words": [{"word": "hello", "start": 0, "end": 0.5, "speaker": "A"}, {"word": "world", "start": 0.5, "end": 1, "speaker": "A"}, {"word": "hi", "start": 1, "end": 1.5, "speaker": "B"}], "segments": []}
    segs = normalize_segments(payload)
    assert len(segs) == 2
    assert segs[0]["text"] == "hello world"
    assert segs[1]["text"] == "hi"


def test_normalize_fallback_text():
    segs = normalize_segments({"text": "fallback hello"})
    assert len(segs) == 1
    assert segs[0]["text"] == "fallback hello"
    assert segs[0]["start"] == 0.0


def test_normalize_empty():
    assert normalize_segments({}) == []
    assert normalize_segments({"text": "  "}) == []


def test_canonicalize():
    segs = [{"speaker_id": "x", "text": "a", "start": 0, "end": 1}, {"speaker_id": "y", "text": "b", "start": 1, "end": 2}, {"speaker_id": "x", "text": "c", "start": 2, "end": 3}]
    out = canonicalize_speakers(segs)
    assert out[0]["speaker_id"] == "SPEAKER_01"
    assert out[1]["speaker_id"] == "SPEAKER_02"
    assert out[2]["speaker_id"] == "SPEAKER_01"


def test_effective_segments():
    transcript = {"segments": [{"id": "s00001", "speaker_id": "SPEAKER_01", "text": "hi"}]}
    review = {"speakers": {"SPEAKER_01": "Alice"}, "corrections": {"s00001": "SPEAKER_02"}}
    eff = effective_segments(transcript, review)
    assert eff[0]["speaker_id"] == "SPEAKER_02"
    assert eff[0]["speaker_name"] == "SPEAKER_02"


def test_filter_evidence():
    m = Minutes(summary="s", decisions=[{"text": "d", "segment_ids": ["s00001", "bad"]}], actions=[], open_questions=[])
    filter_evidence(m, {"s00001"})
    assert m.decisions[0].segment_ids == ["s00001"]
