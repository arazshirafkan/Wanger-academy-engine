"""Workspace-scoped project templates, workflow presets, and channel settings.

The catalogue lives in a dedicated SQLite sidecar so existing project records and
schema-v21 databases remain untouched. Built-in templates are immutable.
"""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from wanger_academy_engine.storage import ScopedConnection

_SLUG = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
_CHANNEL_KEYS = {
    "channel_name",
    "platform",
    "language",
    "audience",
    "tone",
    "target_minutes",
    "publishing_cadence",
    "default_visibility",
    "branding_notes",
    "description",
}
_BUILTINS: tuple[dict[str, Any], ...] = (
    {
        "id": "architecture-documentary",
        "name": "Architecture documentary",
        "category": "architecture",
        "description": (
            "A source-led architecture documentary with building context, design "
            "analysis, drawings, and a clear visual narrative."
        ),
        "document_sections": [
            "Historical and urban context",
            "Architect and design intent",
            "Site, climate, and materials",
            "Spatial organization",
            "Structural system",
            "Construction and details",
            "Critical evaluation",
            "Sources and image credits",
        ],
        "workflow_stages": [
            {"key": "research", "title": "Research and source verification"},
            {"key": "outline", "title": "Narrative outline and fact review"},
            {"key": "script", "title": "Script writing and editorial review"},
            {"key": "visuals", "title": "Drawings, diagrams, and visual assets"},
            {"key": "narration", "title": "Narration and subtitles"},
            {"key": "edit", "title": "Editing and quality control"},
            {"key": "publish", "title": "Packaging and publication"},
        ],
        "channel_defaults": {
            "platform": "youtube",
            "language": "en",
            "audience": "architecture enthusiasts and general audience",
            "tone": "documentary, analytical, accessible",
            "target_minutes": 12,
            "publishing_cadence": "monthly",
            "default_visibility": "private",
            "branding_notes": (
                "Use consistent architectural drawing conventions and cite visual "
                "sources."
            ),
        },
    },
    {
        "id": "civil-engineering-documentary",
        "name": "Civil engineering documentary",
        "category": "civil",
        "description": (
            "A technically grounded civil-engineering story that explains purpose, "
            "site constraints, design, construction, and performance without "
            "implying engineering certification."
        ),
        "document_sections": [
            "Problem and project brief",
            "Site and geotechnical context",
            "Design criteria and constraints",
            "Structural and infrastructure systems",
            "Construction sequence",
            "Materials and methods",
            "Performance, maintenance, and lessons",
            "Sources and technical caveats",
        ],
        "workflow_stages": [
            {"key": "brief", "title": "Project brief and scope"},
            {"key": "research", "title": "Technical research and source verification"},
            {
                "key": "engineering-review",
                "title": "Engineering fact and limitation review",
            },
            {"key": "script", "title": "Script and diagrams"},
            {"key": "production", "title": "Visuals and narration"},
            {"key": "edit", "title": "Editing and quality control"},
            {"key": "publish", "title": "Packaging and publication"},
        ],
        "channel_defaults": {
            "platform": "youtube",
            "language": "en",
            "audience": "civil engineering learners and general audience",
            "tone": "evidence-led, precise, educational",
            "target_minutes": 15,
            "publishing_cadence": "monthly",
            "default_visibility": "private",
            "branding_notes": (
                "Distinguish illustrative explanations from calculations, "
                "simulations, or certified engineering advice."
            ),
        },
    },
    {
        "id": "educational-explainer",
        "name": "Educational explainer",
        "category": "education",
        "description": (
            "A learning-first format with explicit objectives, prerequisite "
            "concepts, worked examples, recap, and learning resources."
        ),
        "document_sections": [
            "Learning objectives",
            "Prerequisites and key terms",
            "Core concept",
            "Step-by-step explanation",
            "Worked example or case study",
            "Common misconceptions",
            "Recap and knowledge check",
            "Further reading",
        ],
        "workflow_stages": [
            {"key": "objectives", "title": "Learning objectives and audience"},
            {"key": "research", "title": "Research and lesson plan"},
            {"key": "script", "title": "Instructional script"},
            {"key": "examples", "title": "Examples and learning visuals"},
            {"key": "production", "title": "Narration and production"},
            {"key": "review", "title": "Learning and accessibility review"},
            {"key": "publish", "title": "Publication and learning resources"},
        ],
        "channel_defaults": {
            "platform": "youtube",
            "language": "fa",
            "audience": "beginners and self-directed learners",
            "tone": "clear, structured, encouraging",
            "target_minutes": 8,
            "publishing_cadence": "biweekly",
            "default_visibility": "private",
            "branding_notes": (
                "Define technical terms, use captions, and include a concise recap."
            ),
        },
    },
)


class TemplateError(ValueError):
    """Invalid or inaccessible template/workflow configuration."""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _validate_stages(stages: Any) -> list[dict[str, str]]:
    if not isinstance(stages, list) or not 2 <= len(stages) <= 20:
        raise TemplateError("workflow_stages must contain between 2 and 20 stages")
    result = []
    seen = set()
    for item in stages:
        if not isinstance(item, dict):
            raise TemplateError("each workflow stage must be an object")
        key, title = item.get("key"), item.get("title")
        if not isinstance(key, str) or not _SLUG.fullmatch(key):
            raise TemplateError("workflow stage keys must be valid unique slugs")
        if key in seen:
            raise TemplateError("workflow stage keys must be unique")
        if not isinstance(title, str) or not title.strip() or len(title) > 120:
            raise TemplateError(
                "workflow stage titles must contain 1 to 120 characters"
            )
        seen.add(key)
        result.append({"key": key, "title": title.strip()})
    return result


def _validate_channel(settings: Any) -> dict[str, Any]:
    if not isinstance(settings, dict) or set(settings) - _CHANNEL_KEYS:
        raise TemplateError("channel settings contain unsupported fields")
    result = {}
    for key, value in settings.items():
        if not isinstance(value, (str, int)) or isinstance(value, bool):
            raise TemplateError(f"invalid channel setting: {key}")
        if isinstance(value, str) and len(value) > 2000:
            raise TemplateError(f"channel setting is too long: {key}")
        result[key] = value.strip() if isinstance(value, str) else value
    if "target_minutes" in result and not 1 <= result["target_minutes"] <= 240:
        raise TemplateError("target_minutes must be between 1 and 240")
    if result.get("default_visibility", "private") not in {
        "private",
        "unlisted",
        "public",
    }:
        raise TemplateError("default_visibility must be private, unlisted, or public")
    return result


class TemplateStore:
    """Persist workspace templates and per-project template snapshots."""

    def __init__(self, database_path: str | Path):
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS workspace_templates (
                    template_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    description TEXT NOT NULL,
                    document_sections_json TEXT NOT NULL,
                    workflow_stages_json TEXT NOT NULL,
                    channel_defaults_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (
                        strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    ),
                    UNIQUE(workspace_id, name)
                );
                CREATE INDEX IF NOT EXISTS idx_workspace_templates
                    ON workspace_templates(workspace_id, category, name);
                CREATE TABLE IF NOT EXISTS project_template_configs (
                    project_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    template_id TEXT NOT NULL,
                    template_snapshot_json TEXT NOT NULL,
                    channel_settings_json TEXT NOT NULL,
                    workflow_stages_json TEXT NOT NULL,
                    stage_states_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT (
                        strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    )
                );
            """)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10, factory=ScopedConnection)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _public(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": item["id"],
            "name": item["name"],
            "category": item["category"],
            "description": item["description"],
            "document_sections": list(item["document_sections"]),
            "workflow_stages": list(item["workflow_stages"]),
            "channel_defaults": dict(item["channel_defaults"]),
            "builtin": bool(item.get("builtin", False)),
        }

    def list_templates(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM workspace_templates WHERE workspace_id=? ORDER BY name",
                (workspace_id,),
            ).fetchall()
        custom = [
            {
                "id": row["template_id"],
                "name": row["name"],
                "category": row["category"],
                "description": row["description"],
                "document_sections": json.loads(row["document_sections_json"]),
                "workflow_stages": json.loads(row["workflow_stages_json"]),
                "channel_defaults": json.loads(row["channel_defaults_json"]),
                "builtin": False,
            }
            for row in rows
        ]
        return [self._public({**item, "builtin": True}) for item in _BUILTINS] + [
            self._public(item) for item in custom
        ]

    def get_template(self, workspace_id: str, template_id: str) -> dict[str, Any]:
        for item in _BUILTINS:
            if item["id"] == template_id:
                return self._public({**item, "builtin": True})
        with self._connect() as db:
            row = db.execute(
                """SELECT * FROM workspace_templates
                WHERE workspace_id=? AND template_id=?""",
                (workspace_id, template_id),
            ).fetchone()
        if row is None:
            raise TemplateError("template not found")
        return self._public(
            {
                "id": row["template_id"],
                "name": row["name"],
                "category": row["category"],
                "description": row["description"],
                "document_sections": json.loads(row["document_sections_json"]),
                "workflow_stages": json.loads(row["workflow_stages_json"]),
                "channel_defaults": json.loads(row["channel_defaults_json"]),
                "builtin": False,
            }
        )

    def create_template(
        self, workspace_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        name = payload.get("name")
        category = payload.get("category")
        description = payload.get("description", "")
        sections = payload.get("document_sections")
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            raise TemplateError("template name must contain 1 to 120 characters")
        if not isinstance(category, str) or category not in {
            "architecture",
            "civil",
            "education",
            "general",
        }:
            raise TemplateError("unsupported template category")
        if not isinstance(description, str) or len(description) > 2000:
            raise TemplateError("template description is too long")
        if (
            not isinstance(sections, list)
            or not 1 <= len(sections) <= 30
            or any(
                not isinstance(s, str) or not s.strip() or len(s) > 160
                for s in sections
            )
        ):
            raise TemplateError(
                "document_sections must contain 1 to 30 short section titles"
            )
        stages = _validate_stages(payload.get("workflow_stages"))
        channel = _validate_channel(payload.get("channel_defaults", {}))
        template_id = "custom-" + uuid4().hex
        with self._connect() as db:
            try:
                db.execute(
                    """INSERT INTO workspace_templates
                    (template_id, workspace_id, name, category, description,
                     document_sections_json,
                     workflow_stages_json,channel_defaults_json)
                    VALUES (?,?,?,?,?,?,?,?)""",
                    (
                        template_id,
                        workspace_id,
                        name.strip(),
                        category,
                        description.strip(),
                        _json([s.strip() for s in sections]),
                        _json(stages),
                        _json(channel),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise TemplateError("a template with this name already exists") from exc
        return self.get_template(workspace_id, template_id)

    def apply_template(
        self, workspace_id: str, project_id: str, template_id: str
    ) -> dict[str, Any]:
        template = self.get_template(workspace_id, template_id)
        stages = template["workflow_stages"]
        states = {stage["key"]: "pending" for stage in stages}
        with self._connect() as db:
            db.execute(
                """INSERT INTO project_template_configs
                (project_id,workspace_id,template_id,template_snapshot_json,
                 channel_settings_json, workflow_stages_json, stage_states_json,
                 updated_at)
                VALUES (?,?,?,?,?,?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                ON CONFLICT(project_id) DO UPDATE SET
                 workspace_id=excluded.workspace_id, template_id=excluded.template_id,
                 template_snapshot_json=excluded.template_snapshot_json,
                 channel_settings_json=excluded.channel_settings_json,
                 workflow_stages_json=excluded.workflow_stages_json,
                 stage_states_json=excluded.stage_states_json,
                 updated_at=excluded.updated_at""",
                (
                    project_id,
                    workspace_id,
                    template_id,
                    _json(template),
                    _json(template["channel_defaults"]),
                    _json(stages),
                    _json(states),
                ),
            )
        return self.project_config(workspace_id, project_id)

    def project_config(self, workspace_id: str, project_id: str) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute(
                """SELECT * FROM project_template_configs
                WHERE workspace_id=? AND project_id=?""",
                (workspace_id, project_id),
            ).fetchone()
        if row is None:
            raise TemplateError("project has no template configuration")
        return {
            "project_id": project_id,
            "template": json.loads(row["template_snapshot_json"]),
            "channel_settings": json.loads(row["channel_settings_json"]),
            "workflow_stages": json.loads(row["workflow_stages_json"]),
            "stage_states": json.loads(row["stage_states_json"]),
            "updated_at": row["updated_at"],
        }

    def update_channel(
        self, workspace_id: str, project_id: str, settings: dict[str, Any]
    ) -> dict[str, Any]:
        patch = _validate_channel(settings)
        current = self.project_config(workspace_id, project_id)
        merged = {**current["channel_settings"], **patch}
        with self._connect() as db:
            db.execute(
                """UPDATE project_template_configs SET channel_settings_json=?,
                updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE workspace_id=? AND project_id=?""",
                (_json(merged), workspace_id, project_id),
            )
        return self.project_config(workspace_id, project_id)

    def transition_stage(
        self, workspace_id: str, project_id: str, stage_key: str, status: str
    ) -> dict[str, Any]:
        if status not in {"pending", "in_progress", "complete", "blocked"}:
            raise TemplateError("unsupported workflow stage status")
        config = self.project_config(workspace_id, project_id)
        stages = config["workflow_stages"]
        keys = [stage["key"] for stage in stages]
        if stage_key not in keys:
            raise TemplateError("workflow stage not found")
        states = dict(config["stage_states"])
        index = keys.index(stage_key)
        earlier_incomplete = any(states[key] != "complete" for key in keys[:index])
        if status == "complete" and earlier_incomplete:
            raise TemplateError("complete earlier workflow stages first")
        if status == "in_progress" and earlier_incomplete:
            raise TemplateError("complete earlier workflow stages first")
        later_complete = any(states[key] == "complete" for key in keys[index + 1 :])
        if status == "pending" and later_complete:
            raise TemplateError("reopen later stages before this stage")
        states[stage_key] = status
        with self._connect() as db:
            db.execute(
                """UPDATE project_template_configs SET stage_states_json=?,
                updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE workspace_id=? AND project_id=?""",
                (_json(states), workspace_id, project_id),
            )
        return self.project_config(workspace_id, project_id)
