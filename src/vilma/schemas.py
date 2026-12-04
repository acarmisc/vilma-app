from __future__ import annotations

from typing import Literal

from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator


class RunCreate(BaseModel):
    filename: str = Field(min_length=1, max_length=240)
    content_type: str = Field(default="video/mp4", max_length=100)
    size_bytes: int = Field(gt=0)
    language: str = Field(default="auto", max_length=32)
    meeting_date: str | None = Field(default=None, max_length=10)
    title: str | None = Field(default=None, max_length=160)

    @field_validator("filename")
    @classmethod
    def filename_not_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Filename must not be empty.")
        return value

    @field_validator("meeting_date")
    @classmethod
    def date_format(cls, value: str | None) -> str | None:
        if value:
            from datetime import date

            date.fromisoformat(value)
        return value


class ReviewUpdate(BaseModel):
    expected_revision: int = Field(ge=1)
    speakers: dict[str, str] = Field(default_factory=dict)
    corrections: dict[str, str] = Field(default_factory=dict)
    text_edits: dict[str, str] = Field(default_factory=dict)

    @field_validator("speakers", "corrections", "text_edits")
    @classmethod
    def values_are_short(cls, value: dict[str, str]) -> dict[str, str]:
        for key, text in value.items():
            if len(key) > 80 or len(text) > 80:
                raise ValueError("Speaker labels too long.")
        return value


# Back-compat alias (PoC name)
AttributionUpdate = ReviewUpdate


class SummaryRequest(BaseModel):
    expected_revision: int = Field(ge=1)
    model: str | None = Field(default=None, max_length=200)


class Segment(BaseModel):
    id: str
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    speaker_id: str
    text: str

    @field_validator("end")
    @classmethod
    def end_after_start(cls, value: float, info):
        if "start" in info.data and value < info.data["start"]:
            raise ValueError("Segment end before start.")
        return value


class NormalizedTranscript(BaseModel):
    duration_seconds: float = Field(ge=0)
    language: str
    speakers: list[str]
    segments: list[Segment]


class Decision(BaseModel):
    text: str = Field(min_length=1)
    segment_ids: list[str] = Field(default_factory=list)


class ActionItem(BaseModel):
    task: str = Field(min_length=1)
    owner: str | None = None
    due: str | None = None
    segment_ids: list[str] = Field(default_factory=list)


class OpenQuestion(BaseModel):
    text: str = Field(min_length=1)
    segment_ids: list[str] = Field(default_factory=list)


class Minutes(BaseModel):
    summary: str = Field(min_length=1)
    decisions: list[Decision] = Field(default_factory=list)
    actions: list[ActionItem] = Field(default_factory=list)
    open_questions: list[OpenQuestion] = Field(default_factory=list)


# Helpers previously in schemas.py (kept here for M0 as in PoC)
def effective_segments(transcript: dict, attributions: dict | None) -> list[dict]:
    attributions = attributions or {}
    speaker_names = attributions.get("speakers") or {}
    corrections = attributions.get("corrections") or {}
    # text_edits are stored in review_json but not applied to segments for M0
    result = []
    for segment in transcript.get("segments", []):
        segment = dict(segment)
        segment["speaker_id"] = corrections.get(segment["id"], segment["speaker_id"])
        segment["speaker_name"] = speaker_names.get(segment["speaker_id"]) or segment["speaker_id"]
        result.append(segment)
    return result


def filter_evidence(minutes: Minutes, segment_ids: set[str]) -> Minutes:
    for collection in (minutes.decisions, minutes.actions, minutes.open_questions):
        for item in collection:
            item.segment_ids = [sid for sid in item.segment_ids if sid in segment_ids]
    return minutes


ErrorCode = Literal[
    "not_found",
    "expired",
    "revision_conflict",
    "budget_exceeded",
    "validation_error",
    "conflict",
    "unauthorized",
    "forbidden",
    "too_large",
    "unsupported_media",
    "not_ready",
    "rate_limited",
    "upstream_error",
    "internal_error",
]


def api_error(code: ErrorCode, message: str, status: int = 400) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "detail": message})
