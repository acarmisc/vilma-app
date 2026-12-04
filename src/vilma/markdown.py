from __future__ import annotations

from typing import Any

from vilma.schemas import Minutes


def _format_time_hms(s: float) -> str:
    total = max(0, int(s))
    h, rem = divmod(total, 3600)
    m, sec = divmod(rem, 60)
    if h:
        return f"{h:02d}:{m:02d}:{sec:02d}"
    return f"{m:02d}:{sec:02d}"


def _md_cell(v: str) -> str:
    return v.replace("|", "\\|").replace("\n", "<br>")


def _srt_time(s: float) -> str:
    total_ms = max(0, int(s * 1000))
    ms = total_ms % 1000
    total_s = total_ms // 1000
    sec = total_s % 60
    total_m = total_s // 60
    minute = total_m % 60
    hour = total_m // 60
    return f"{hour:02d}:{minute:02d}:{sec:02d},{ms:03d}"


def render_markdown(run: dict, minutes: Minutes, review: dict | None) -> str:
    speaker_names = (review or {}).get("speakers") or {}
    title = run.get("title") or run.get("original_filename") or "Riunione"
    lines = [
        f"# Minuta — {title}",
        "",
        f"- Data riunione: {run.get('meeting_date') or 'non specificata'}",
        f"- Durata: {_format_time_hms(run.get('duration_seconds') or 0)}",
        f"- Modello: {run.get('summary_model') or run.get('model') or 'non specificato'}",
        f"- Revisione trascrizione: {run.get('review_number')}",
        f"- Generata: {run.get('summary_created_at') or ''}",
        "",
        "## Sintesi",
        "",
        minutes.summary.strip(),
        "",
        "## Decisioni",
        "",
    ]
    if minutes.decisions:
        for i, d in enumerate(minutes.decisions, 1):
            refs = " ".join(f"[{sid}]" for sid in d.segment_ids)
            lines.append(f"{i}. {d.text.strip()} {refs}".rstrip())
    else:
        lines.append("_Nessuna decisione esplicita._")
    lines.extend(["", "## Azioni", "", "| Azione | Responsabile | Scadenza | Evidenze |", "|---|---|---|---|"])
    if minutes.actions:
        for a in minutes.actions:
            refs = " ".join(f"[{sid}]" for sid in a.segment_ids)
            lines.append(
                "| " + " | ".join([_md_cell(a.task), _md_cell(a.owner or "non specificato"), _md_cell(a.due or "non specificata"), _md_cell(refs or "—")]) + " |"
            )
    else:
        lines.append("| _Nessuna azione esplicita._ | — | — | — |")
    lines.extend(["", "## Punti aperti", ""])
    if minutes.open_questions:
        for q in minutes.open_questions:
            refs = " ".join(f"[{sid}]" for sid in q.segment_ids)
            lines.append(f"- {q.text.strip()} {refs}".rstrip())
    else:
        lines.append("_Nessun punto aperto esplicito._")
    if speaker_names:
        lines.extend(["", "## Parlanti", "", *[f"- {name}: {speaker}" for speaker, name in sorted(speaker_names.items()) if name.strip()]])
    lines.extend(["", "> Bozza generata automaticamente da una trascrizione revisionata. Verificare prima di condividere.", ""])
    return "\n".join(lines)


def render_srt(segments: list[dict]) -> str:
    lines: list[str] = []
    for i, seg in enumerate(segments, 1):
        lines.append(str(i))
        lines.append(f"{_srt_time(seg.get('start', 0))} --> {_srt_time(seg.get('end', 0))}")
        lines.append(seg.get("text", "").strip())
        lines.append("")
    return "\n".join(lines)


def render_vtt(segments: list[dict]) -> str:
    def _vtt_time(s: float) -> str:
        return _srt_time(s).replace(",", ".")

    lines = ["WEBVTT", ""]
    for seg in segments:
        lines.append(f"{_vtt_time(seg.get('start', 0))} --> {_vtt_time(seg.get('end', 0))}")
        lines.append(seg.get("text", "").strip())
        lines.append("")
    return "\n".join(lines)


def render_txt(segments: list[dict]) -> str:
    return "\n".join(seg.get("text", "").strip() for seg in segments)
