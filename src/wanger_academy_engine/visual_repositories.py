"""SQLite persistence for visual assets, storyboards, scenes, and relationships."""

import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from wanger_academy_engine.repositories import _datetime_to_text
from wanger_academy_engine.storage import database_connection, initialize_database
from wanger_academy_engine.visual_models import (
    RightsStatus,
    Storyboard,
    StoryboardStatus,
    VisualAsset,
    VisualAssetType,
    VisualScene,
)


class MissingVisualRecordError(LookupError):
    """A requested visual-planning record does not exist."""


class VisualRepository:
    def __init__(self, database_path: str | Path | None = None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def create_asset(
        self,
        project_id: UUID,
        *,
        title: str,
        asset_type: VisualAssetType,
        source_uri: str | None = None,
        local_path: str | None = None,
        sha256: str | None = None,
        creator: str | None = None,
        rights_holder: str | None = None,
        license_name: str | None = None,
        license_url: str | None = None,
        attribution_text: str | None = None,
        rights_status: RightsStatus = RightsStatus.PENDING,
        notes: str | None = None,
    ) -> VisualAsset:
        now = datetime.now(UTC)
        asset_id = uuid4()
        if not source_uri and not local_path:
            raise ValueError("an asset requires a source URI or a local path")
        if sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError("sha256 must be 64 lowercase hexadecimal characters")
        if rights_status is RightsStatus.CLEARED and not any(
            (license_name, rights_holder, notes)
        ):
            raise ValueError(
                "cleared rights require a license, rights holder, "
                "or documented permission note"
            )

        with database_connection(self._database_path, immediate=True) as db:
            project = db.execute(
                "SELECT 1 FROM projects WHERE project_id=?",
                (str(project_id),),
            ).fetchone()
            if project is None:
                raise MissingVisualRecordError(f"Project {project_id} was not found.")

            db.execute(
                """
                INSERT INTO visual_assets (
                    asset_id, project_id, title, asset_type, source_uri,
                    local_path, sha256, creator, rights_holder, license_name,
                    license_url, attribution_text, rights_status, notes,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(asset_id),
                    str(project_id),
                    _required(title, "title"),
                    asset_type.value,
                    _optional(source_uri),
                    _optional(local_path),
                    sha256,
                    _optional(creator),
                    _optional(rights_holder),
                    _optional(license_name),
                    _optional(license_url),
                    _optional(attribution_text),
                    RightsStatus.PENDING.value,
                    _optional(notes),
                    _datetime_to_text(now),
                    _datetime_to_text(now),
                ),
            )
            if rights_status is not RightsStatus.PENDING:
                db.execute(
                    "UPDATE visual_assets SET rights_status=? WHERE asset_id=?",
                    (rights_status.value, str(asset_id)),
                )
        return self.get_asset(asset_id)

    def get_asset(self, asset_id: UUID) -> VisualAsset | None:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM visual_assets WHERE asset_id=?",
                (str(asset_id),),
            ).fetchone()
        return _asset(row) if row else None

    def list_assets(self, project_id: UUID) -> tuple[VisualAsset, ...]:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT * FROM visual_assets WHERE project_id=? "
                "ORDER BY title COLLATE NOCASE, asset_id",
                (str(project_id),),
            ).fetchall()
        return tuple(_asset(row) for row in rows)

    def set_rights(
        self,
        asset_id: UUID,
        status: RightsStatus,
        *,
        notes: str | None = None,
    ) -> VisualAsset:
        now = _datetime_to_text(datetime.now(UTC))
        with database_connection(self._database_path, immediate=True) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM visual_assets WHERE asset_id=?",
                (str(asset_id),),
            ).fetchone()
            if row is None:
                raise MissingVisualRecordError(
                    f"Visual asset {asset_id} was not found."
                )
            if status is RightsStatus.CLEARED and not any(
                (
                    row["license_name"],
                    row["rights_holder"],
                    _optional(notes),
                    row["notes"],
                )
            ):
                raise ValueError(
                    "cleared rights require a license, rights holder, "
                    "or documented permission note"
                )
            db.execute(
                "UPDATE visual_assets SET rights_status=?, "
                "notes=COALESCE(?, notes), updated_at=? WHERE asset_id=?",
                (status.value, _optional(notes), now, str(asset_id)),
            )
        return self.get_asset(asset_id)

    def create_storyboard(self, script_id: UUID, title: str) -> Storyboard:
        now = datetime.now(UTC)
        storyboard_id = uuid4()
        with database_connection(self._database_path, immediate=True) as db:
            db.row_factory = sqlite3.Row
            script = db.execute(
                """
                SELECT sd.status, sd.document_id, d.project_id, d.language
                FROM script_drafts sd
                JOIN content_documents d ON d.document_id=sd.document_id
                WHERE sd.script_id=?
                """,
                (str(script_id),),
            ).fetchone()
            if script is None:
                raise MissingVisualRecordError(f"Script {script_id} was not found.")
            if script["status"] != "approved":
                raise ValueError(
                    "a storyboard can only be created from an approved script"
                )
            db.execute(
                """
                INSERT INTO visual_storyboards (
                    storyboard_id, project_id, script_id, document_id,
                    title, language, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?)
                """,
                (
                    str(storyboard_id),
                    script["project_id"],
                    str(script_id),
                    script["document_id"],
                    _required(title, "title"),
                    script["language"],
                    _datetime_to_text(now),
                    _datetime_to_text(now),
                ),
            )
        return self.get_storyboard(storyboard_id)

    def get_storyboard(self, storyboard_id: UUID) -> Storyboard | None:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM visual_storyboards WHERE storyboard_id=?",
                (str(storyboard_id),),
            ).fetchone()
        return _storyboard(row) if row else None

    def list_storyboards(self, project_id: UUID) -> tuple[Storyboard, ...]:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT * FROM visual_storyboards WHERE project_id=? "
                "ORDER BY created_at, storyboard_id",
                (str(project_id),),
            ).fetchall()
        return tuple(_storyboard(row) for row in rows)

    def add_scene(
        self,
        storyboard_id: UUID,
        section_id: UUID,
        *,
        scene_key: str,
        title: str,
        visual_brief: str,
        shot_type: str = "unspecified",
        animation_brief: str | None = None,
        narration_cue: str | None = None,
        position: int = 0,
    ) -> VisualScene:
        if type(position) is not int or position < 0:
            raise ValueError("position must be a non-negative integer")
        now = _datetime_to_text(datetime.now(UTC))
        scene_id = uuid4()

        with database_connection(self._database_path, immediate=True) as db:
            board = db.execute(
                "SELECT document_id FROM visual_storyboards WHERE storyboard_id=?",
                (str(storyboard_id),),
            ).fetchone()
            if board is None:
                raise MissingVisualRecordError(
                    f"Storyboard {storyboard_id} was not found."
                )
            section = db.execute(
                "SELECT 1 FROM document_sections WHERE section_id=? AND document_id=?",
                (str(section_id), board[0]),
            ).fetchone()
            if section is None:
                raise ValueError(
                    "scene section must belong to the storyboard's script document"
                )
            db.execute(
                """
                INSERT INTO visual_scenes (
                    scene_id, storyboard_id, section_id, scene_key, title,
                    visual_brief, shot_type, animation_brief, narration_cue,
                    position, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(scene_id),
                    str(storyboard_id),
                    str(section_id),
                    _required(scene_key, "scene_key"),
                    _required(title, "title"),
                    _required(visual_brief, "visual_brief"),
                    _required(shot_type, "shot_type"),
                    _optional(animation_brief),
                    _optional(narration_cue),
                    position,
                    now,
                    now,
                ),
            )
        return self.get_scene(scene_id)

    def get_scene(self, scene_id: UUID) -> VisualScene | None:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM visual_scenes WHERE scene_id=?",
                (str(scene_id),),
            ).fetchone()
        return _scene(row) if row else None

    def update_scene(self, scene_id: UUID, **changes) -> VisualScene:
        """Update editable scene metadata without changing its script-section link."""
        allowed = {
            "scene_key",
            "title",
            "visual_brief",
            "shot_type",
            "animation_brief",
            "narration_cue",
            "position",
        }
        if not changes or set(changes) - allowed:
            raise ValueError("provide supported scene fields to update")
        values = {}
        for key, value in changes.items():
            if key == "position":
                if type(value) is not int or value < 0:
                    raise ValueError("position must be a non-negative integer")
                values[key] = value
            elif key in {"animation_brief", "narration_cue"}:
                values[key] = _optional(value)
            else:
                values[key] = _required(value, key)
        values["updated_at"] = _datetime_to_text(datetime.now(UTC))
        with database_connection(self._database_path, immediate=True) as db:
            exists = db.execute(
                "SELECT 1 FROM visual_scenes WHERE scene_id=?", (str(scene_id),)
            ).fetchone()
            if exists is None:
                raise MissingVisualRecordError(f"Scene {scene_id} was not found.")
            assignments = ", ".join(f"{key}=?" for key in values)
            db.execute(
                f"UPDATE visual_scenes SET {assignments} WHERE scene_id=?",
                (*values.values(), str(scene_id)),
            )
        return self.get_scene(scene_id)

    def list_scenes(self, storyboard_id: UUID) -> tuple[VisualScene, ...]:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT * FROM visual_scenes WHERE storyboard_id=? "
                "ORDER BY position, scene_id",
                (str(storyboard_id),),
            ).fetchall()
        return tuple(_scene(row) for row in rows)

    def attach_asset(
        self,
        scene_id: UUID,
        asset_id: UUID,
        *,
        role: str = "primary",
        notes: str | None = None,
    ) -> None:
        with database_connection(self._database_path, immediate=True) as db:
            scene = db.execute(
                """
                SELECT board.project_id
                FROM visual_scenes AS scene
                JOIN visual_storyboards AS board
                    ON board.storyboard_id=scene.storyboard_id
                WHERE scene.scene_id=?
                """,
                (str(scene_id),),
            ).fetchone()
            asset = db.execute(
                "SELECT project_id FROM visual_assets WHERE asset_id=?",
                (str(asset_id),),
            ).fetchone()
            if scene is None or asset is None:
                raise MissingVisualRecordError("Scene or visual asset was not found.")
            if scene[0] != asset[0]:
                raise ValueError(
                    "scene and visual asset must belong to the same project"
                )
            db.execute(
                """
                INSERT INTO visual_scene_assets (scene_id, asset_id, role, notes)
                VALUES (?, ?, ?, ?)
                """,
                (
                    str(scene_id),
                    str(asset_id),
                    _required(role, "role"),
                    _optional(notes),
                ),
            )

    def link_claim(self, scene_id: UUID, claim_id: UUID) -> None:
        with database_connection(self._database_path, immediate=True) as db:
            scene = db.execute(
                "SELECT section_id FROM visual_scenes WHERE scene_id=?",
                (str(scene_id),),
            ).fetchone()
            if scene is None:
                raise MissingVisualRecordError(f"Scene {scene_id} was not found.")
            citation = db.execute(
                "SELECT 1 FROM citations WHERE section_id=? AND claim_id=?",
                (scene[0], str(claim_id)),
            ).fetchone()
            if citation is None:
                raise ValueError(
                    "a scene can only link claims already cited by its script section"
                )
            db.execute(
                "INSERT INTO visual_scene_claims (scene_id, claim_id) VALUES (?, ?)",
                (str(scene_id), str(claim_id)),
            )

    def readiness(self, storyboard_id: UUID) -> tuple[dict[str, str], ...]:
        with database_connection(self._database_path) as db:
            db.row_factory = sqlite3.Row
            storyboard = db.execute(
                "SELECT 1 FROM visual_storyboards WHERE storyboard_id=?",
                (str(storyboard_id),),
            ).fetchone()
            if storyboard is None:
                raise MissingVisualRecordError(
                    f"Storyboard {storyboard_id} was not found."
                )
            rows = db.execute(
                """
                SELECT
                    scene.scene_key,
                    COUNT(DISTINCT scene_asset.asset_id) AS asset_count,
                    SUM(
                        CASE
                            WHEN asset.rights_status != 'cleared' THEN 1
                            ELSE 0
                        END
                    ) AS uncleared,
                    SUM(
                        CASE
                            WHEN asset.rights_status = 'cleared'
                            AND asset.license_name IS NOT NULL
                            AND asset.attribution_text IS NULL THEN 1
                            ELSE 0
                        END
                    ) AS missing_attribution
                FROM visual_scenes AS scene
                LEFT JOIN visual_scene_assets AS scene_asset
                    ON scene_asset.scene_id=scene.scene_id
                LEFT JOIN visual_assets AS asset
                    ON asset.asset_id=scene_asset.asset_id
                WHERE scene.storyboard_id=?
                GROUP BY scene.scene_id
                ORDER BY scene.position, scene.scene_id
                """,
                (str(storyboard_id),),
            ).fetchall()

        findings = []
        if not rows:
            findings.append(
                {
                    "severity": "blocker",
                    "code": "storyboard_empty",
                    "message": "Storyboard has no scenes.",
                }
            )
        for row in rows:
            if row["asset_count"] == 0:
                findings.append(
                    {
                        "severity": "warning",
                        "code": "scene_asset_missing",
                        "message": (f"Scene {row['scene_key']} has no linked asset."),
                    }
                )
            if row["uncleared"]:
                findings.append(
                    {
                        "severity": "blocker",
                        "code": "asset_rights_not_cleared",
                        "message": (
                            f"Scene {row['scene_key']} uses {row['uncleared']} "
                            "asset(s) without cleared rights."
                        ),
                    }
                )
            if row["missing_attribution"]:
                findings.append(
                    {
                        "severity": "blocker",
                        "code": "asset_attribution_missing",
                        "message": (
                            f"Scene {row['scene_key']} has a licensed asset "
                            "without attribution text."
                        ),
                    }
                )
        return tuple(findings)


def _required(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must not be empty")
    return value.strip()


def _optional(value: str | None) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _asset(row: sqlite3.Row) -> VisualAsset:
    return VisualAsset(
        UUID(row["asset_id"]),
        UUID(row["project_id"]),
        row["title"],
        VisualAssetType(row["asset_type"]),
        row["source_uri"],
        row["local_path"],
        row["sha256"],
        row["creator"],
        row["rights_holder"],
        row["license_name"],
        row["license_url"],
        row["attribution_text"],
        RightsStatus(row["rights_status"]),
        row["notes"],
        datetime.fromisoformat(row["created_at"]),
        datetime.fromisoformat(row["updated_at"]),
    )


def _storyboard(row: sqlite3.Row) -> Storyboard:
    return Storyboard(
        UUID(row["storyboard_id"]),
        UUID(row["project_id"]),
        UUID(row["script_id"]),
        UUID(row["document_id"]),
        row["title"],
        row["language"],
        StoryboardStatus(row["status"]),
        datetime.fromisoformat(row["created_at"]),
        datetime.fromisoformat(row["updated_at"]),
    )


def _scene(row: sqlite3.Row) -> VisualScene:
    return VisualScene(
        UUID(row["scene_id"]),
        UUID(row["storyboard_id"]),
        UUID(row["section_id"]),
        row["scene_key"],
        row["title"],
        row["visual_brief"],
        row["shot_type"],
        row["animation_brief"],
        row["narration_cue"],
        row["position"],
    )
