from __future__ import annotations

from typing import Any

from vilma.schemas import Minutes


def _number(value: Any, default: float | None = None) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def normalize_segments(
    payload: dict, *, raw_segments: Any = None, raw_words: Any = None
) -> list[dict]:
    """Normalize provider STT payload to canonical segments.

    Priority:
    1. segments with speaker info
    2. words with speaker → grouped
    3. fallback single segment from text
    """
    # Resolve inputs: explicit args take precedence, else payload keys
    segments = raw_segments if raw_segments is not None else (payload.get("segments") if isinstance(payload, dict) else None)
    words = raw_words if raw_words is not None else (payload.get("words") if isinstance(payload, dict) else None)

    result: list[dict] = []
    if isinstance(segments, list):
        for item in segments:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            speaker = item.get("speaker_id") or item.get("speaker")
            result.append(
                {
                    "start": _number(item.get("start"), 0.0),
                    "end": _number(item.get("end"), 0.0),
                    "speaker_id": str(speaker) if speaker is not None else "speaker_1",
                    "text": text,
                }
            )

    has_speaker = any(
        item.get("speaker_id") is not None or item.get("speaker") is not None for item in result
    )
    if result and has_speaker:
        return canonicalize_speakers(result)

    if isinstance(words, list) and any(isinstance(w, dict) and "speaker" in w for w in words):
        grouped: list[dict] = []
        current_speaker = None
        current: dict | None = None
        for word in words:
            if not isinstance(word, dict):
                continue
            speaker = str(word.get("speaker", "speaker_1"))
            text = str(word.get("word", "")).strip()
            if not text:
                continue
            if speaker != current_speaker:
                if current:
                    grouped.append(current)
                current_speaker = speaker
                current = {
                    "start": _number(word.get("start"), 0.0),
                    "end": _number(word.get("end"), 0.0),
                    "speaker_id": speaker,
                    "text": text,
                }
            else:
                assert current is not None
                current["text"] = f"{current['text']} {text}".strip()
                current["end"] = _number(word.get("end"), current["end"])
        if current:
            grouped.append(current)
        if grouped:
            return canonicalize_speakers(grouped)

    if result:
        return canonicalize_speakers(result)

    text = payload.get("text") if isinstance(payload, dict) else None
    if isinstance(text, str) and text.strip():
        return [{"start": 0.0, "end": 0.0, "speaker_id": "SPEAKER_01", "text": text.strip()}]
    return []


def canonicalize_speakers(segments: list[dict]) -> list[dict]:
    """Map raw speaker ids to SPEAKER_01, SPEAKER_02 ... by first appearance."""
    mapping: dict[str, str] = {}
    counter = 0
    out: list[dict] = []
    for seg in segments:
        raw = str(seg.get("speaker_id", "speaker_1"))
        if raw not in mapping:
            counter += 1
            mapping[raw] = f"SPEAKER_{counter:02d}"
        s = dict(seg)
        s["speaker_id"] = mapping[raw]
        out.append(s)
    return out


def effective_segments(transcript: dict, review: dict | None) -> list[dict]:
    review = review or {}
    speaker_names = review.get("speakers") or {}
    corrections = review.get("corrections") or {}
    result = []
    for segment in transcript.get("segments", []):
        segment = dict(segment)
        segment["speaker_id"] = corrections.get(segment["id"], segment["speaker_id"])
        segment["speaker_name"] = speaker_names.get(segment["speaker_id"]) or segment["speaker_id"]
        result.append(segment)
    return result


def filter_evidence(minutes: Minutes, valid_ids: set[str]) -> Minutes:
    for collection in (minutes.decisions, minutes.actions, minutes.open_questions):
        for item in collection:
            item.segment_ids = [sid for sid in item.segment_ids if sid in valid_ids]
    return minutes
