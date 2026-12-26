"""Turn one finished video and its approved script into reviewable derivatives.

Video derivatives become ordinary editor timelines, so people can adjust them
before exporting. Text derivatives are drafts that need approval before use.
"""

from __future__ import annotations

import html
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from wanger_academy_engine.media_tools import ass_filter
from wanger_academy_engine.timeline_editor import (
    FORMATS,
    TimelineStore,
    build_ass,
    empty_timeline,
    split_cues,
    validate_timeline,
)

TEXT_KINDS = (
    "titles",
    "description",
    "hashtags",
    "social_caption",
    "summary",
    "blog",
)
_STOPWORDS = set(
    "the and for with from that this what how why are was were has have into your "
    "about است های این که برای با از در به را می شود یک آن".split()
)


class RepurposeError(ValueError):
    """A derivative cannot be created."""


def suggest_highlights(
    cues: list[dict[str, Any]], *, minimum_ms: int = 15_000, maximum_ms: int = 59_000
) -> list[dict[str, Any]]:
    """Group whole narration passages into short, self-contained time ranges."""
    if not cues:
        return []
    total = cues[-1]["end_ms"]
    ranges: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    for cue in cues:
        if current and (
            cue["end_ms"] - current[0]["start_ms"] > maximum_ms
            or cue.get("section") != current[-1].get("section")
            and current[-1]["end_ms"] - current[0]["start_ms"] >= minimum_ms
        ):
            ranges.append(current)
            current = []
        current.append(cue)
    if current:
        ranges.append(current)
    result = []
    for group in ranges:
        start = group[0]["start_ms"]
        end = min(group[-1]["end_ms"], start + maximum_ms)
        if end - start < min(minimum_ms, total) and len(ranges) > 1:
            continue
        result.append(
            {
                "start_ms": start,
                "end_ms": end,
                "title": (group[0].get("title") or group[0]["text"])[:90],
                "preview": " ".join(item["text"] for item in group)[:240],
            }
        )
    return result[:20]


def build_clip_timeline(
    asset: dict[str, Any],
    cues: list[dict[str, Any]],
    *,
    start_ms: int,
    end_ms: int,
    format_name: str,
    language: str,
    title: str = "",
    fit: str = "blur",
) -> dict[str, Any]:
    """Create an editable short clip with burned captions for silent viewing."""
    if format_name not in FORMATS:
        raise RepurposeError("Choose a supported video format.")
    duration = end_ms - start_ms
    if not 1000 <= duration <= 20 * 60 * 1000:
        raise RepurposeError("A clip must be between 1 second and 20 minutes.")
    if asset.get("duration_ms") and end_ms > asset["duration_ms"] + 250:
        raise RepurposeError("The selected range is longer than the video.")
    width, height = FORMATS[format_name]
    document = empty_timeline(width, height, language)
    tracks = {track["id"]: track for track in document["tracks"]}
    tracks["video"]["clips"].append(
        {
            "id": "source",
            "label": asset["title"][:200],
            "asset_id": asset["id"],
            "start_ms": 0,
            "duration_ms": duration,
            "source_in_ms": start_ms,
            "fit": fit,
            "keep_audio": True,
        }
    )
    if title.strip():
        tracks["titles"]["clips"].append(
            {
                "id": "hook",
                "text": title.strip()[:200],
                "start_ms": 0,
                "duration_ms": min(4000, duration),
                "style": "title",
                "animation": "slide_up",
                "x": 0.5,
                "y": 0.14 if height > width else 0.12,
                "size": 0.06,
                "background": "#0b3d5c",
            }
        )
    captions = []
    for cue in cues:
        begin = max(cue["start_ms"], start_ms) - start_ms
        finish = min(cue["end_ms"], end_ms) - start_ms
        if finish - begin < 200:
            continue
        captions += split_cues(cue["text"], begin, finish, words=5)
    tracks["captions"]["clips"] = [
        {
            "id": f"cue-{index + 1}",
            "text": cue["text"],
            "start_ms": cue["start_ms"],
            "duration_ms": max(40, cue["end_ms"] - cue["start_ms"]),
        }
        for index, cue in enumerate(captions)
    ]
    document["burn_subtitles"] = True
    return validate_timeline(document)


def make_thumbnail(
    video: Path, *, at_ms: int, text: str, format_name: str, language: str
) -> bytes:
    """Extract one real frame and add an optional readable headline."""
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise RepurposeError("FFmpeg is not installed.")
    width, height = (1080, 1920) if format_name == "portrait_fhd" else (1280, 720)
    if format_name == "square":
        width = height = 1080
    document = empty_timeline(width, height, language)
    if text.strip():
        titles = next(t for t in document["tracks"] if t["id"] == "titles")
        titles["clips"].append(
            {
                "id": "headline",
                "text": text.strip()[:120],
                "start_ms": 0,
                "duration_ms": 5000,
                "animation": "none",
                "size": 0.11,
                "y": 0.78,
                "background": "#0b3d5c",
            }
        )
    overlay = build_ass(validate_timeline(document), include_subtitles=False)
    with tempfile.TemporaryDirectory(prefix="wanger-thumb-") as directory:
        graph = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1,setpts=PTS-STARTPTS"
        )
        if overlay:
            Path(directory, "overlay.ass").write_text(overlay, encoding="utf-8")
            graph += "," + ass_filter(directory)
        try:
            result = subprocess.run(
                [
                    executable,
                    "-nostdin",
                    "-v",
                    "error",
                    "-ss",
                    f"{at_ms / 1000:.3f}",
                    "-i",
                    str(video.resolve()),
                    "-frames:v",
                    "1",
                    "-vf",
                    graph,
                    "-q:v",
                    "3",
                    "thumb.jpg",
                ],
                cwd=directory,
                capture_output=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise RepurposeError("The thumbnail could not be created.") from exc
        target = Path(directory, "thumb.jpg")
        if result.returncode != 0 or not target.is_file():
            raise RepurposeError("No picture was found at that time.")
        return target.read_bytes()


def _sentences(text: str) -> list[str]:
    return [
        part.strip()
        for part in re.split(r"(?<=[.!?؟])\s+|\n+", text)
        if len(part.split()) > 3
    ]


def draft_text(kind: str, source: dict[str, Any]) -> str:
    """Offline drafts reuse only the approved script's own words."""
    title, sections = source["title"], source["sections"]
    persian = source["language"] == "fa"
    bodies = [item["body"] for item in sections if item["body"].strip()]
    leads = [found[0] for body in bodies if (found := _sentences(body))]
    if kind == "titles":
        joiner = "؛ " if persian else ": "
        options = [title] + [
            f"{title}{joiner}{item['title']}" for item in sections if item["title"]
        ]
        return "\n".join(option[:95] for option in dict.fromkeys(options))[:800]
    if kind == "summary":
        return " ".join(leads[:4]) or title
    if kind == "description":
        heading = "در این ویدیو:" if persian else "In this video:"
        topics = "\n".join(f"• {item['title']}" for item in sections)
        return f"{leads[0] if leads else title}\n\n{heading}\n{topics}"
    if kind == "hashtags":
        words = re.findall(r"[^\W\d_]{4,}", " ".join([title, *source["topics"]]))
        unique = dict.fromkeys(w for w in words if w.lower() not in _STOPWORDS)
        return " ".join("#" + word for word in list(unique)[:8])
    if kind == "social_caption":
        return ((leads[0] if leads else title) + "\n\n" + title)[:400]
    if kind == "blog":
        parts = [f"# {title}"]
        for item in sections:
            parts += [f"## {item['title']}", item["body"].strip()]
        if source["sources"]:
            parts.append("## منابع" if persian else "## Sources")
            parts.append("\n".join(f"- {name}" for name in source["sources"]))
        return "\n\n".join(parts)
    raise RepurposeError("unsupported draft type")


def markdown_to_html(value: str) -> str:
    """Render the small Markdown subset used by drafts with full escaping."""
    blocks = []
    for block in re.split(r"\n\s*\n", value.strip()):
        heading = re.fullmatch(r"(#{1,3})\s+(.+)", block.strip())
        lines = block.strip().splitlines()
        if heading:
            level = len(heading.group(1))
            blocks.append(f"<h{level}>{html.escape(heading.group(2))}</h{level}>")
        elif lines and all(re.match(r"[-*•]\s+", line) for line in lines):
            texts = [re.sub(r"^[-*•]\s+", "", line) for line in lines]
            items = "".join(f"<li>{html.escape(text)}</li>" for text in texts)
            blocks.append(f"<ul>{items}</ul>")
        elif lines:
            blocks.append("<p>" + "<br>".join(html.escape(x) for x in lines) + "</p>")
    return "\n".join(blocks)


def website_package(
    *,
    title: str,
    language: str,
    article: str,
    video: Path,
    subtitles: str | None,
    thumbnail: bytes | None,
    description: str,
) -> Path:
    """Build a self-contained web page package; the caller removes the file."""
    direction = "rtl" if language == "fa" else "ltr"
    captions = ""
    if subtitles:
        vtt = "WEBVTT\n\n" + re.sub(r"(\d{2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", subtitles)
        captions = (
            f'<track kind="captions" src="captions.vtt" srclang="{language}" default>'
        )
    poster = ' poster="cover.jpg"' if thumbnail else ""
    page = (
        f'<!doctype html>\n<html lang="{language}" dir="{direction}">\n<head>'
        '<meta charset="utf-8"><meta name="viewport" '
        'content="width=device-width,initial-scale=1">'
        f"<title>{html.escape(title)}</title>"
        f'<meta name="description" content="{html.escape(description[:300])}">'
        "<style>body{font:18px/1.8 system-ui,Tahoma,sans-serif;max-width:46rem;"
        "margin:auto;padding:1.5rem;color:#182430}video{width:100%;height:auto;"
        "background:#000}</style></head>\n<body><main>"
        f'<video controls preload="metadata"{poster}>'
        f'<source src="video.mp4" type="video/mp4">{captions}</video>\n'
        f"{markdown_to_html(article)}</main></body>\n</html>\n"
    )
    with tempfile.NamedTemporaryFile(
        prefix="wanger-site-", suffix=".zip", delete=False
    ) as stream:
        target = Path(stream.name)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("index.html", page)
        archive.writestr("article.md", article)
        archive.write(video, "video.mp4", compress_type=zipfile.ZIP_STORED)
        if subtitles:
            archive.writestr("captions.vtt", vtt)
            archive.writestr("captions.srt", subtitles)
        if thumbnail:
            archive.writestr("cover.jpg", thumbnail)
    return target


class DraftStore:
    """Editable text derivatives with an explicit approval state."""

    def __init__(self, timelines: TimelineStore):
        self._db = timelines._db
        with self._db() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS text_drafts (
                draft_id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
                kind TEXT NOT NULL, language TEXT NOT NULL, body TEXT NOT NULL,
                origin TEXT NOT NULL CHECK (origin IN ('ai','script')),
                provider TEXT, status TEXT NOT NULL CHECK (status IN
                    ('needs_review','approved')),
                approved_by TEXT, created_by TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"""
            )

    def add(
        self,
        project_id: str,
        kind: str,
        language: str,
        body: str,
        user: str,
        *,
        origin: str,
        provider: str | None = None,
    ) -> str:
        if kind not in TEXT_KINDS or not body.strip():
            raise RepurposeError("The draft is empty or its type is not supported.")
        draft_id, now = str(uuid4()), datetime.now(UTC).isoformat()
        with self._db() as db:
            db.execute(
                "INSERT INTO text_drafts VALUES (?,?,?,?,?,?,?,'needs_review',NULL,"
                "?,?,?)",
                (
                    draft_id,
                    project_id,
                    kind,
                    language,
                    body.strip()[:200_000],
                    origin,
                    provider,
                    user,
                    now,
                    now,
                ),
            )
        return draft_id

    def list(self, project_id: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                "SELECT draft_id AS id, kind, language, body, origin, provider, "
                "status, updated_at FROM text_drafts WHERE project_id=? "
                "ORDER BY created_at DESC LIMIT 200",
                (project_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get(self, project_id: str, draft_id: str) -> dict[str, Any]:
        found = next((d for d in self.list(project_id) if d["id"] == draft_id), None)
        if found is None:
            raise LookupError("Draft not found")
        return found

    def edit(self, project_id: str, draft_id: str, body: str) -> None:
        if not body.strip():
            raise RepurposeError("The draft cannot be empty.")
        with self._db() as db:
            if not db.execute(
                "UPDATE text_drafts SET body=?, status='needs_review', "
                "approved_by=NULL, updated_at=? WHERE project_id=? AND draft_id=?",
                (
                    body.strip()[:200_000],
                    datetime.now(UTC).isoformat(),
                    project_id,
                    draft_id,
                ),
            ).rowcount:
                raise LookupError("Draft not found")

    def approve(self, project_id: str, draft_id: str, user: str) -> None:
        with self._db() as db:
            if not db.execute(
                "UPDATE text_drafts SET status='approved', approved_by=?, "
                "updated_at=? WHERE project_id=? AND draft_id=?",
                (user, datetime.now(UTC).isoformat(), project_id, draft_id),
            ).rowcount:
                raise LookupError("Draft not found")

    def delete(self, project_id: str, draft_id: str) -> None:
        with self._db() as db:
            db.execute(
                "DELETE FROM text_drafts WHERE project_id=? AND draft_id=?",
                (project_id, draft_id),
            )
