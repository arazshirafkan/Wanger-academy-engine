"""Research, planning, media, and storyboard operations for the web workspace.

The rules here complement the existing domain services: they add project-scoped
details (reliability, folders, rights expiry, plan versions) and safe edits that
previously had no non-CLI entry point.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from wanger_academy_engine.storage import database_connection, initialize_database

RELIABILITY = ("unrated", "high", "medium", "low")
_ISBN_RE = re.compile(r"^(?:\d{9}[\dXx]|\d{13})$")

# Signature-checked upload formats: extension -> (asset type, MIME type).
MEDIA_TYPES = {
    ".png": ("image", "image/png"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".webp": ("image", "image/webp"),
    ".gif": ("image", "image/gif"),
    ".mp4": ("video", "video/mp4"),
    ".mov": ("video", "video/quicktime"),
    ".webm": ("video", "video/webm"),
    ".wav": ("audio", "audio/wav"),
    ".mp3": ("audio", "audio/mpeg"),
    ".m4a": ("audio", "audio/mp4"),
    ".ogg": ("audio", "audio/ogg"),
}


class StudioError(ValueError):
    """An invalid production-studio operation."""


class StudioNotFoundError(LookupError):
    """A record is not part of the selected project."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def normalize_isbn(value: str | None) -> str | None:
    """Validate ISBN-10/13 including the check digit."""
    if value is None or not value.strip():
        return None
    digits = re.sub(r"[\s-]", "", value.strip()).upper()
    if not _ISBN_RE.fullmatch(digits):
        raise StudioError("ISBN must contain 10 or 13 digits")
    if len(digits) == 10:
        total = sum(
            (10 - index) * (10 if char == "X" else int(char))
            for index, char in enumerate(digits)
        )
        valid = total % 11 == 0
    else:
        total = sum(
            int(char) * (3 if index % 2 else 1) for index, char in enumerate(digits)
        )
        valid = total % 10 == 0
    if not valid:
        raise StudioError("ISBN check digit is not valid")
    return digits


def sniff_media(filename: str, content: bytes) -> tuple[str, str, str]:
    """Return (extension, asset type, MIME) when name and signature agree."""
    extension = Path(filename or "").suffix.lower()
    if extension not in MEDIA_TYPES:
        raise StudioError(
            "Unsupported file type. Use PNG, JPG, WebP, GIF, MP4, MOV, WebM, "
            "WAV, MP3, M4A, or OGG."
        )
    head = content[:16]
    iso_media = head[4:8] == b"ftyp"
    signatures = {
        ".png": head.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": head.startswith(b"\xff\xd8\xff"),
        ".jpeg": head.startswith(b"\xff\xd8\xff"),
        ".webp": head.startswith(b"RIFF") and head[8:12] == b"WEBP",
        ".gif": head.startswith((b"GIF87a", b"GIF89a")),
        ".mp4": iso_media,
        ".mov": iso_media or head[4:8] in {b"moov", b"mdat", b"wide", b"free"},
        ".webm": head.startswith(b"\x1a\x45\xdf\xa3"),
        ".wav": head.startswith(b"RIFF") and head[8:12] == b"WAVE",
        ".mp3": head.startswith(b"ID3")
        or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0),
        ".m4a": iso_media,
        ".ogg": head.startswith(b"OggS"),
    }
    if not signatures[extension]:
        raise StudioError("The file content does not match its extension.")
    asset_type, mime = MEDIA_TYPES[extension]
    return extension, asset_type, mime


def probe_media(path: str | Path) -> dict[str, Any]:
    """Read duration, size, and streams with FFprobe; empty when unavailable."""
    executable = shutil.which("ffprobe")
    if executable is None:
        return {}
    try:
        result = subprocess.run(
            [
                executable,
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
        data = json.loads(result.stdout) if result.returncode == 0 else {}
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return {}
    streams = data.get("streams", [])
    if not streams:
        return {}
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    try:
        duration = round(float(data.get("format", {}).get("duration")) * 1000)
    except (TypeError, ValueError):
        duration = None
    return {
        "duration_ms": duration,
        "width": video.get("width"),
        "height": video.get("height"),
        "video_codec": video.get("codec_name"),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
    }


class ProductionStudio:
    """Project-scoped persistence for details the core services do not manage."""

    def __init__(self, database_path: str | Path | None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def _rows(self, query: str, parameters: tuple = ()) -> list[dict[str, Any]]:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(query, parameters).fetchall()]

    def _write(self, query: str, parameters: tuple) -> int:
        try:
            with database_connection(self._database_path, immediate=True) as db:
                return db.execute(query, parameters).rowcount
        except sqlite3.IntegrityError as exc:
            raise StudioError(
                "This record is still used elsewhere or duplicates another one."
            ) from exc

    # Research -----------------------------------------------------------------

    def require_source(self, project_id: UUID, source_id: UUID) -> None:
        if not self._rows(
            "SELECT 1 FROM project_sources WHERE project_id=? AND source_id=?",
            (str(project_id), str(source_id)),
        ):
            raise StudioNotFoundError("Source not found in this project")

    def require_claim(self, project_id: UUID, claim_id: UUID) -> None:
        if not self._rows(
            "SELECT 1 FROM project_claims WHERE project_id=? AND claim_id=?",
            (str(project_id), str(claim_id)),
        ):
            raise StudioNotFoundError("Claim not found in this project")

    def shared_outside(self, table: str, column: str, record: UUID, ids: set[str]):
        """Tell whether a catalogue record is also used by another workspace."""
        if (table, column) not in {
            ("project_sources", "source_id"),
            ("project_claims", "claim_id"),
        }:
            raise ValueError("unsupported catalogue table")
        rows = self._rows(
            f"SELECT project_id FROM {table} WHERE {column}=?", (str(record),)
        )
        return any(row["project_id"] not in ids for row in rows)

    def assess_source(
        self,
        project_id: UUID,
        source_id: UUID,
        *,
        isbn: str | None,
        reliability: str,
        rationale: str | None,
        assessed_by: str,
    ) -> None:
        self.require_source(project_id, source_id)
        if reliability not in RELIABILITY:
            raise StudioError("unsupported reliability rating")
        if reliability != "unrated" and not (rationale or "").strip():
            raise StudioError("Explain why this source has that reliability rating.")
        self._write(
            """INSERT INTO research_source_details VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(project_id, source_id) DO UPDATE SET isbn=excluded.isbn,
            reliability=excluded.reliability, rationale=excluded.rationale,
            assessed_by=excluded.assessed_by, updated_at=excluded.updated_at""",
            (
                str(project_id),
                str(source_id),
                normalize_isbn(isbn),
                reliability,
                (rationale or "").strip() or None,
                assessed_by,
                _now(),
            ),
        )

    def research(self, project_id: UUID) -> dict[str, Any]:
        """Return sources, claims, evidence, and coverage for one project."""
        key = (str(project_id),)
        sources = self._rows(
            """SELECT s.source_id AS id, s.title, s.source_type AS type,
            s.authors_json, s.publisher, s.publication_date, s.doi, s.url,
            s.language, s.abstract, p.relevance, p.notes, d.isbn,
            COALESCE(d.reliability, 'unrated') AS reliability, d.rationale
            FROM project_sources p JOIN research_sources s USING(source_id)
            LEFT JOIN research_source_details d
              ON d.project_id=p.project_id AND d.source_id=p.source_id
            WHERE p.project_id=? ORDER BY p.added_at, s.title""",
            key,
        )
        for item in sources:
            item["authors"] = json.loads(item.pop("authors_json"))
        claims = self._rows(
            """SELECT c.claim_id AS id, c.statement, c.context, p.notes
            FROM project_claims p JOIN claims c USING(claim_id)
            WHERE p.project_id=? ORDER BY p.added_at, c.claim_id""",
            key,
        )
        evidence = self._rows(
            """SELECT e.evidence_id AS id, e.claim_id, e.source_id,
            e.relationship, e.location, e.excerpt_text AS excerpt, e.notes,
            s.title AS source_title,
            COALESCE(d.reliability, 'unrated') AS reliability
            FROM project_claims p JOIN claim_evidence_passages e USING(claim_id)
            JOIN research_sources s ON s.source_id=e.source_id
            LEFT JOIN research_source_details d
              ON d.project_id=p.project_id AND d.source_id=e.source_id
            WHERE p.project_id=? ORDER BY e.added_at, e.evidence_id""",
            key,
        )
        cited = {
            row["claim_id"]: row["total"]
            for row in self._rows(
                """SELECT c.claim_id, COUNT(*) AS total FROM citations c
                JOIN document_sections s USING(section_id)
                JOIN content_documents d USING(document_id)
                WHERE d.project_id=? GROUP BY c.claim_id""",
                key,
            )
        }
        by_claim: dict[str, list] = {}
        for item in evidence:
            by_claim.setdefault(item["claim_id"], []).append(item)
        counts = {"supported": 0, "unsupported": 0, "disputed": 0}
        for claim in claims:
            linked = by_claim.get(claim["id"], [])
            relations = {item["relationship"] for item in linked}
            if "contradicts" in relations:
                claim["coverage"] = "disputed"
            elif "supports" in relations:
                claim["coverage"] = "supported"
            else:
                claim["coverage"] = "unsupported"
            counts[claim["coverage"]] += 1
            claim["weak_sources_only"] = bool(linked) and all(
                item["reliability"] == "low" for item in linked
            )
            claim["evidence"] = linked
            claim["citations"] = cited.get(claim["id"], 0)
        return {
            "sources": sources,
            "claims": claims,
            "coverage": {
                **counts,
                "total_claims": len(claims),
                "percent": (
                    round(counts["supported"] / len(claims) * 100) if claims else 0
                ),
            },
        }

    def research_markdown(self, project_id: UUID, title: str) -> str:
        """Export research as readable Markdown; evidence is never called proof."""
        data = self.research(project_id)

        def line(value: Any) -> str:
            return re.sub(r"\s+", " ", str(value or "")).strip()

        lines = [
            f"# {line(title)} — research documentation",
            "",
            f"Claims: {data['coverage']['total_claims']} · "
            f"supported: {data['coverage']['supported']} · "
            f"disputed: {data['coverage']['disputed']} · "
            f"without supporting evidence: {data['coverage']['unsupported']}",
            "",
            "Evidence links record human research. They are not a truth verdict.",
            "",
            "## Claims",
        ]
        for claim in data["claims"]:
            lines += ["", f"### {line(claim['statement'])}", ""]
            lines.append(f"Status: {claim['coverage']}")
            if claim["context"]:
                lines.append(f"Context: {line(claim['context'])}")
            for item in claim["evidence"]:
                quote = f" — “{line(item['excerpt'])}”" if item["excerpt"] else ""
                where = f", {line(item['location'])}" if item["location"] else ""
                lines.append(
                    f"- {item['relationship']}: {line(item['source_title'])}"
                    f"{where}{quote}"
                )
        lines += ["", "## Sources", ""]
        for item in data["sources"]:
            parts = [
                "; ".join(item["authors"]),
                item["title"],
                item["publisher"],
                item["publication_date"],
                f"ISBN {item['isbn']}" if item["isbn"] else None,
                f"https://doi.org/{item['doi']}" if item["doi"] else item["url"],
            ]
            rating = item["reliability"]
            reason = f" ({line(item['rationale'])})" if item["rationale"] else ""
            lines.append(
                "- "
                + ". ".join(line(part) for part in parts if part)
                + f" — reliability: {rating}{reason}"
            )
        return "\n".join(lines) + "\n"

    # Plans --------------------------------------------------------------------

    def _editable_plan(self, plan_id: UUID) -> None:
        rows = self._rows(
            "SELECT status FROM content_plans WHERE plan_id=?", (str(plan_id),)
        )
        if not rows:
            raise StudioNotFoundError("Plan not found")
        if rows[0]["status"] != "draft":
            raise StudioError(
                "Only a draft plan can be edited. Return it to draft or create "
                "a new version."
            )

    def require_editable_plan(self, plan_id: UUID) -> None:
        self._editable_plan(plan_id)

    def plan_details(self, project_id: UUID) -> list[dict[str, Any]]:
        plans = self._rows(
            """SELECT p.*, p.plan_id AS id, COALESCE(v.version, 1) AS version,
            v.parent_plan_id FROM content_plans p
            LEFT JOIN content_plan_versions v USING(plan_id)
            WHERE p.project_id=? ORDER BY p.created_at DESC, p.plan_id""",
            (str(project_id),),
        )
        for plan in plans:
            plan["objectives"] = self._rows(
                """SELECT objective_id AS id, statement, position
                FROM plan_learning_objectives WHERE plan_id=? ORDER BY position""",
                (plan["id"],),
            )
            plan["chapters"] = self._rows(
                """SELECT chapter_id AS id, chapter_key, title, summary, position,
                estimated_minutes FROM plan_chapters WHERE plan_id=?
                ORDER BY position""",
                (plan["id"],),
            )
            for chapter in plan["chapters"]:
                chapter["claims"] = self._rows(
                    """SELECT c.claim_id AS id, c.statement FROM plan_chapter_claims
                    JOIN claims c USING(claim_id) WHERE chapter_id=?""",
                    (chapter["id"],),
                )
        return plans

    def next_position(self, table: str, plan_id: UUID) -> int:
        if table not in {"plan_learning_objectives", "plan_chapters"}:
            raise ValueError("unsupported plan table")
        return self._rows(
            f"SELECT COALESCE(MAX(position)+1, 0) AS n FROM {table} WHERE plan_id=?",
            (str(plan_id),),
        )[0]["n"]

    def delete_objective(self, plan_id: UUID, objective_id: UUID) -> None:
        self._editable_plan(plan_id)
        if not self._write(
            "DELETE FROM plan_learning_objectives WHERE plan_id=? AND objective_id=?",
            (str(plan_id), str(objective_id)),
        ):
            raise StudioNotFoundError("Learning objective not found")

    def require_chapter(self, plan_id: UUID, chapter_id: UUID) -> None:
        self._editable_plan(plan_id)
        if not self._rows(
            "SELECT 1 FROM plan_chapters WHERE plan_id=? AND chapter_id=?",
            (str(plan_id), str(chapter_id)),
        ):
            raise StudioNotFoundError("Chapter not found in this plan")

    def update_chapter(
        self, plan_id: UUID, chapter_id: UUID, *, title: str, summary: str, minutes: int
    ) -> None:
        self.require_chapter(plan_id, chapter_id)
        if not title.strip() or not summary.strip() or minutes < 1:
            raise StudioError("Chapter title, summary, and duration are required")
        self._write(
            """UPDATE plan_chapters SET title=?, summary=?, estimated_minutes=?
            WHERE chapter_id=?""",
            (title.strip(), summary.strip(), minutes, str(chapter_id)),
        )

    def delete_chapter(self, plan_id: UUID, chapter_id: UUID) -> None:
        self.require_chapter(plan_id, chapter_id)
        self._write("DELETE FROM plan_chapters WHERE chapter_id=?", (str(chapter_id),))

    def unlink_claim(self, plan_id: UUID, chapter_id: UUID, claim_id: UUID) -> None:
        self.require_chapter(plan_id, chapter_id)
        self._write(
            "DELETE FROM plan_chapter_claims WHERE chapter_id=? AND claim_id=?",
            (str(chapter_id), str(claim_id)),
        )

    def new_plan_version(self, plan_id: UUID) -> UUID:
        """Copy a plan into an editable draft while preserving the original."""
        new_id, now = uuid4(), _now()
        with database_connection(self._database_path, immediate=True) as db:
            found = db.execute(
                """INSERT INTO content_plans SELECT ?, project_id, title,
                audience_profile, prior_knowledge, scope_in, scope_out, language,
                target_duration_minutes, 'draft', ?, ? FROM content_plans
                WHERE plan_id=?""",
                (str(new_id), now, now, str(plan_id)),
            ).rowcount
            if not found:
                raise StudioNotFoundError("Plan not found")
            version = db.execute(
                "SELECT version FROM content_plan_versions WHERE plan_id=?",
                (str(plan_id),),
            ).fetchone()
            db.execute(
                "INSERT INTO content_plan_versions VALUES (?,?,?)",
                (str(new_id), str(plan_id), (version[0] if version else 1) + 1),
            )
            for row in db.execute(
                "SELECT statement, position FROM plan_learning_objectives "
                "WHERE plan_id=?",
                (str(plan_id),),
            ).fetchall():
                db.execute(
                    "INSERT INTO plan_learning_objectives "
                    "(objective_id, plan_id, statement, position) VALUES (?,?,?,?)",
                    (str(uuid4()), str(new_id), *row),
                )
            for row in db.execute(
                "SELECT chapter_id, chapter_key, title, summary, position, "
                "estimated_minutes FROM plan_chapters WHERE plan_id=?",
                (str(plan_id),),
            ).fetchall():
                chapter_id = str(uuid4())
                db.execute(
                    "INSERT INTO plan_chapters (chapter_id, plan_id, chapter_key, "
                    "title, summary, position, estimated_minutes) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (chapter_id, str(new_id), *row[1:]),
                )
                db.execute(
                    "INSERT INTO plan_chapter_claims (chapter_id, claim_id) "
                    "SELECT ?, claim_id FROM plan_chapter_claims WHERE chapter_id=?",
                    (chapter_id, row[0]),
                )
        return new_id

    # Media --------------------------------------------------------------------

    def save_asset_details(self, asset_id: UUID, **changes: Any) -> None:
        """Store library details; unspecified fields keep their value."""
        rows = self._rows(
            "SELECT * FROM visual_asset_details WHERE asset_id=?", (str(asset_id),)
        )
        current = (
            rows[0]
            if rows
            else {"asset_id": str(asset_id), "folder": "", "tags_json": "[]"}
        )
        if "tags" in changes:
            tags = sorted({tag.strip() for tag in changes.pop("tags") if tag.strip()})
            if len(tags) > 30 or any(len(tag) > 60 for tag in tags):
                raise StudioError("Use at most 30 tags of up to 60 characters")
            changes["tags_json"] = json.dumps(tags, ensure_ascii=False)
        if changes.get("rights_expires_on"):
            try:
                date.fromisoformat(changes["rights_expires_on"])
            except ValueError as exc:
                raise StudioError("Rights expiry must be a YYYY-MM-DD date") from exc
        current.update(changes)
        current["updated_at"] = _now()
        columns = (
            "asset_id",
            "folder",
            "tags_json",
            "rights_expires_on",
            "mime_type",
            "size_bytes",
            "duration_ms",
            "width",
            "height",
            "updated_at",
        )
        self._write(
            f"INSERT OR REPLACE INTO visual_asset_details ({','.join(columns)}) "
            f"VALUES ({','.join('?' * len(columns))})",
            tuple(current.get(column) for column in columns),
        )

    def update_asset_metadata(self, asset_id: UUID, changes: dict[str, Any]) -> None:
        allowed = (
            "title",
            "creator",
            "rights_holder",
            "license_name",
            "license_url",
            "attribution_text",
        )
        values = {key: changes[key] for key in allowed if key in changes}
        if not values:
            return
        if "title" in values and not (values["title"] or "").strip():
            raise StudioError("Asset title must not be empty")
        self._write(
            f"UPDATE visual_assets SET {','.join(f'{key}=?' for key in values)}, "
            "updated_at=? WHERE asset_id=?",
            (
                *[(value or "").strip() or None for value in values.values()],
                _now(),
                str(asset_id),
            ),
        )

    def media(self, project_id: UUID) -> list[dict[str, Any]]:
        today = datetime.now(UTC).date().isoformat()
        items = self._rows(
            """SELECT a.asset_id AS id, a.title, a.asset_type AS type, a.creator,
            a.rights_holder, a.license_name, a.license_url, a.attribution_text,
            a.rights_status, a.source_uri, a.local_path IS NOT NULL AS has_file,
            a.sha256, a.created_at, COALESCE(d.folder, '') AS folder,
            COALESCE(d.tags_json, '[]') AS tags_json, d.rights_expires_on,
            d.mime_type, d.size_bytes, d.duration_ms, d.width, d.height,
            (SELECT COUNT(*) FROM visual_scene_assets s
             WHERE s.asset_id=a.asset_id) AS used_in_scenes
            FROM visual_assets a LEFT JOIN visual_asset_details d USING(asset_id)
            WHERE a.project_id=? ORDER BY a.created_at DESC, a.asset_id""",
            (str(project_id),),
        )
        for item in items:
            item["tags"] = json.loads(item.pop("tags_json"))
            item["has_file"] = bool(item["has_file"])
            expires = item["rights_expires_on"]
            item["rights_expired"] = bool(expires and expires < today)
        return items

    def expired_assets(self, asset_ids: list[str]) -> list[str]:
        """Return titles whose documented usage rights have expired."""
        if not asset_ids:
            return []
        marks = ",".join("?" * len(asset_ids))
        rows = self._rows(
            f"""SELECT a.title FROM visual_assets a
            JOIN visual_asset_details d USING(asset_id)
            WHERE a.asset_id IN ({marks}) AND d.rights_expires_on < ?""",
            (*asset_ids, datetime.now(UTC).date().isoformat()),
        )
        return [row["title"] for row in rows]

    def visible_sources(
        self, project_ids: list[str], *, include_unlinked: bool
    ) -> set[str]:
        """Return source IDs used by these projects, plus unassigned ones on request."""
        links = self._rows("SELECT source_id, project_id FROM project_sources")
        allowed = set(project_ids)
        visible = {row["source_id"] for row in links if row["project_id"] in allowed}
        if include_unlinked:
            linked = {row["source_id"] for row in links}
            every = self._rows("SELECT source_id FROM research_sources")
            visible |= {row["source_id"] for row in every} - linked
        return visible

    def storage_bytes(self, project_ids: list[str]) -> int:
        if not project_ids:
            return 0
        marks = ",".join("?" * len(project_ids))
        return self._rows(
            f"""SELECT COALESCE(SUM(d.size_bytes), 0) AS total
            FROM visual_asset_details d JOIN visual_assets a USING(asset_id)
            WHERE a.project_id IN ({marks})""",
            tuple(project_ids),
        )[0]["total"]

    def delete_asset(self, asset_id: UUID) -> None:
        """Remove an unused asset record; rights-reviewed history is preserved."""
        if self._rows(
            "SELECT 1 FROM visual_asset_rights_events WHERE asset_id=?",
            (str(asset_id),),
        ):
            raise StudioError(
                "This asset has a rights review history and is kept for auditing. "
                "Restrict it instead."
            )
        self._write("DELETE FROM visual_assets WHERE asset_id=?", (str(asset_id),))

    # Storyboards --------------------------------------------------------------

    def scene_assets(self, storyboard_id: UUID) -> dict[str, dict[str, Any]]:
        rows = self._rows(
            """SELECT l.scene_id, a.asset_id AS id, a.title, a.asset_type AS type,
            a.rights_status FROM visual_scene_assets l
            JOIN visual_scenes s USING(scene_id) JOIN visual_assets a USING(asset_id)
            WHERE s.storyboard_id=? AND l.role='primary'""",
            (str(storyboard_id),),
        )
        return {row.pop("scene_id"): row for row in rows}

    def set_primary_asset(self, scene_id: UUID, asset_id: UUID | None) -> None:
        with database_connection(self._database_path, immediate=True) as db:
            db.execute(
                "DELETE FROM visual_scene_assets WHERE scene_id=? AND role='primary'",
                (str(scene_id),),
            )
            if asset_id is not None:
                db.execute(
                    "INSERT INTO visual_scene_assets VALUES (?,?,'primary',NULL)",
                    (str(scene_id), str(asset_id)),
                )

    def reorder_scenes(self, storyboard_id: UUID, scene_ids: list[UUID]) -> None:
        with database_connection(self._database_path, immediate=True) as db:
            current = {
                row[0]
                for row in db.execute(
                    "SELECT scene_id FROM visual_scenes WHERE storyboard_id=?",
                    (str(storyboard_id),),
                )
            }
            ordered = [str(item) for item in scene_ids]
            if len(set(ordered)) != len(ordered) or set(ordered) != current:
                raise StudioError("Scene order must list every scene exactly once")
            # Two passes avoid transient collisions on UNIQUE(storyboard, position).
            for offset in (1_000_000, 0):
                for index, scene_id in enumerate(ordered):
                    db.execute(
                        "UPDATE visual_scenes SET position=?, updated_at=? "
                        "WHERE scene_id=?",
                        (index + offset, _now(), scene_id),
                    )

    def delete_scene(self, storyboard_id: UUID, scene_id: UUID) -> None:
        if not self._write(
            "DELETE FROM visual_scenes WHERE storyboard_id=? AND scene_id=?",
            (str(storyboard_id), str(scene_id)),
        ):
            raise StudioNotFoundError("Scene not found")


def propose_scenes(
    sections: list[dict[str, Any]], *, maximum_words: int = 60
) -> list[dict[str, Any]]:
    """Split approved script text into deterministic storyboard scene proposals."""
    scenes = []
    for section in sections:
        paragraphs = [
            part.strip()
            for part in re.split(r"\n\s*\n", section["body"])
            if part.strip()
        ]
        groups: list[str] = []
        for paragraph in paragraphs:
            words = len(paragraph.split())
            if groups and len(groups[-1].split()) + words <= maximum_words:
                groups[-1] += "\n\n" + paragraph
            else:
                groups.append(paragraph)
        for index, text in enumerate(groups):
            sentence = re.split(r"(?<=[.!?؟])\s+", text, maxsplit=1)[0]
            suffix = f" ({index + 1})" if len(groups) > 1 else ""
            scenes.append(
                {
                    "section_id": section["id"],
                    "scene_key": f"{section['key'][:80]}-{index + 1:02d}",
                    "title": (section["title"] + suffix)[:300],
                    "visual_brief": sentence[:1000],
                    "narration_cue": text[:2000],
                }
            )
    return scenes
