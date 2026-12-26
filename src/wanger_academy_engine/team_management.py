"""Workspace, team membership, invitation, collaboration, and audit persistence.

This module deliberately keeps team data in the primary project database so
project-to-workspace ownership can be updated transactionally with project
creation. Account credentials and sessions remain in IdentityStore.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from wanger_academy_engine.storage import ScopedConnection

TEAM_ROLES = frozenset({"owner", "admin", "editor", "reviewer", "viewer"})
_ROLE_CAPABILITIES = {
    "owner": frozenset({"read", "write", "manage_team", "approve", "manage_workspace"}),
    "admin": frozenset({"read", "write", "manage_team", "approve", "manage_workspace"}),
    "editor": frozenset({"read", "write", "comment"}),
    "reviewer": frozenset({"read", "comment", "approve"}),
    "viewer": frozenset({"read"}),
}


class TeamError(ValueError):
    """Invalid or unauthorized workspace operation."""


def _now() -> datetime:
    return datetime.now(UTC)


def _stamp(value: datetime | None = None) -> str:
    return (value or _now()).isoformat()


def _email(value: str) -> str:
    result = value.strip().lower() if isinstance(value, str) else ""
    if len(result) > 254 or re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", result) is None:
        raise TeamError("A valid email address is required")
    return result


class TeamStore:
    """SQLite persistence for independent workspaces and team collaboration."""

    def __init__(self, database_path: str | Path):
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS workspaces (
                    workspace_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 120),
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workspace_memberships (
                    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                    ON DELETE CASCADE,
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(
                    role IN ('owner','admin','editor','reviewer','viewer')
                ),
                    joined_at TEXT NOT NULL,
                    PRIMARY KEY(workspace_id,user_id)
                );
                CREATE INDEX IF NOT EXISTS idx_team_members_user
                    ON workspace_memberships(user_id,joined_at);
                CREATE TABLE IF NOT EXISTS workspace_invitations (
                    invitation_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                    ON DELETE CASCADE,
                    email TEXT NOT NULL COLLATE NOCASE,
                    role TEXT NOT NULL CHECK(
                    role IN ('admin','editor','reviewer','viewer')
                ),
                    token_hash TEXT NOT NULL UNIQUE,
                    invited_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    accepted_at TEXT,
                    revoked_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_team_invites_workspace
                    ON workspace_invitations(workspace_id,created_at DESC);
                CREATE TABLE IF NOT EXISTS project_workspaces (
                    project_id TEXT PRIMARY KEY REFERENCES projects(project_id)
                    ON DELETE CASCADE,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                    ON DELETE CASCADE,
                    added_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_project_workspaces_workspace
                    ON project_workspaces(workspace_id,added_at);
                CREATE TABLE IF NOT EXISTS team_activity (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                    ON DELETE CASCADE,
                    actor_user_id TEXT,
                    event_type TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT,
                    details_json TEXT NOT NULL DEFAULT '{}',
                    occurred_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_team_activity_workspace
                    ON team_activity(workspace_id,occurred_at DESC,event_id DESC);
                CREATE TABLE IF NOT EXISTS script_comments (
                    comment_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                    ON DELETE CASCADE,
                    project_id TEXT NOT NULL REFERENCES projects(project_id)
                    ON DELETE CASCADE,
                    script_id TEXT NOT NULL,
                    section_id TEXT,
                    author_user_id TEXT NOT NULL,
                    body TEXT NOT NULL CHECK(length(body) BETWEEN 1 AND 4000),
                    resolved_at TEXT,
                    resolved_by TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_script_comments
                    ON script_comments(project_id,script_id,created_at);
                CREATE TABLE IF NOT EXISTS stage_approvals (
                    approval_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                    ON DELETE CASCADE,
                    project_id TEXT NOT NULL REFERENCES projects(project_id)
                    ON DELETE CASCADE,
                    stage_type TEXT NOT NULL CHECK(stage_type IN
                        ('research','writing','production','review','publication')),
                    decision TEXT NOT NULL CHECK(decision IN ('approved','rejected')),
                    note TEXT,
                    reviewer_user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_stage_approvals
                    ON stage_approvals(project_id,stage_type,created_at DESC);
                """
            )

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15, factory=ScopedConnection)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=15000")
        return db

    @staticmethod
    def _event(
        db: sqlite3.Connection,
        workspace_id: str,
        actor: str | None,
        event_type: str,
        entity_type: str,
        entity_id: str | None = None,
        details: dict | None = None,
    ) -> None:
        db.execute(
            """INSERT INTO team_activity
            (workspace_id, actor_user_id, event_type, entity_type, entity_id,
             details_json, occurred_at)
            VALUES (?,?,?,?,?,?,?)""",
            (
                workspace_id,
                actor,
                event_type,
                entity_type,
                entity_id,
                json.dumps(details or {}, sort_keys=True, separators=(",", ":")),
                _stamp(),
            ),
        )

    def ensure_personal_workspaces(
        self, accounts: list[dict], project_ids: list[str]
    ) -> None:
        """Backfill existing single-user installs without moving project data."""
        with self._connect() as db:
            for account in accounts:
                user_id = account["user_id"]
                membership = db.execute(
                    "SELECT workspace_id FROM workspace_memberships WHERE user_id=? "
                    "ORDER BY joined_at LIMIT 1",
                    (user_id,),
                ).fetchone()
                if membership:
                    continue
                workspace_id = str(uuid4())
                email = account.get("email", "Personal")
                name = (email.split("@", 1)[0] + " workspace")[:120]
                name = name or "Personal workspace"
                role = "owner" if account.get("role") == "owner" else "admin"
                db.execute(
                    "INSERT INTO workspaces VALUES (?,?,?,?)",
                    (workspace_id, name, user_id, _stamp()),
                )
                db.execute(
                    "INSERT INTO workspace_memberships VALUES (?,?,?,?)",
                    (workspace_id, user_id, role, _stamp()),
                )
                self._event(
                    db,
                    workspace_id,
                    user_id,
                    "workspace_created",
                    "workspace",
                    workspace_id,
                    {"migration": "personal_workspace"},
                )
            owner = next((a for a in accounts if a.get("role") == "owner"), None)
            if owner:
                row = db.execute(
                    "SELECT workspace_id FROM workspace_memberships "
                    "WHERE user_id=? AND role='owner' ORDER BY joined_at LIMIT 1",
                    (owner["user_id"],),
                ).fetchone()
                if row:
                    for project_id in project_ids:
                        db.execute(
                            "INSERT OR IGNORE INTO project_workspaces "
                            "(project_id,workspace_id,added_at) VALUES (?,?,?)",
                            (project_id, row["workspace_id"], _stamp()),
                        )

    def list_workspaces(self, user_id: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT w.workspace_id,w.name,m.role,w.created_at,
                (SELECT COUNT(*) FROM workspace_memberships x
                 WHERE x.workspace_id=w.workspace_id) member_count,
                (SELECT COUNT(*) FROM project_workspaces p
                 WHERE p.workspace_id=w.workspace_id) project_count
                FROM workspaces w JOIN workspace_memberships m
                ON m.workspace_id=w.workspace_id
                WHERE m.user_id=? ORDER BY w.created_at,w.name""",
                (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_all_workspaces(self) -> list[dict]:
        """Return every workspace with its owner for the installation operator."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT w.workspace_id,w.name,w.created_at,
                (SELECT x.user_id FROM workspace_memberships x
                 WHERE x.workspace_id=w.workspace_id AND x.role='owner'
                 ORDER BY x.user_id LIMIT 1) owner_id,
                (SELECT COUNT(*) FROM workspace_memberships x
                 WHERE x.workspace_id=w.workspace_id) member_count
                FROM workspaces w ORDER BY w.created_at,w.name"""
            ).fetchall()
        return [dict(row) for row in rows]

    def default_workspace(self, user_id: str) -> str:
        with self._connect() as db:
            row = db.execute(
                "SELECT workspace_id FROM workspace_memberships WHERE user_id=? "
                "ORDER BY joined_at LIMIT 1",
                (user_id,),
            ).fetchone()
        if row is None:
            raise TeamError("No workspace membership exists for this account")
        return row["workspace_id"]

    def membership(self, workspace_id: str, user_id: str) -> dict | None:
        with self._connect() as db:
            row = db.execute(
                """SELECT m.workspace_id,m.user_id,m.role,m.joined_at,w.name
                FROM workspace_memberships m JOIN workspaces w USING(workspace_id)
                WHERE m.workspace_id=? AND m.user_id=?""",
                (workspace_id, user_id),
            ).fetchone()
        return dict(row) if row else None

    def create_workspace(self, user_id: str, name: str) -> dict:
        normalized = name.strip() if isinstance(name, str) else ""
        if not 1 <= len(normalized) <= 120:
            raise TeamError("Workspace name must contain 1–120 characters")
        workspace_id = str(uuid4())
        with self._connect() as db:
            db.execute(
                "INSERT INTO workspaces VALUES (?,?,?,?)",
                (workspace_id, normalized, user_id, _stamp()),
            )
            db.execute(
                "INSERT INTO workspace_memberships VALUES (?,?,?,?)",
                (workspace_id, user_id, "owner", _stamp()),
            )
            self._event(
                db,
                workspace_id,
                user_id,
                "workspace_created",
                "workspace",
                workspace_id,
                {"name": normalized},
            )
        return {"workspace_id": workspace_id, "name": normalized, "role": "owner"}

    def list_members(self, workspace_id: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT user_id,role,joined_at
                FROM workspace_memberships
                WHERE workspace_id=? ORDER BY
                CASE role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END,
                joined_at,user_id""",
                (workspace_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def count_pending_invitations(self, workspace_id: str) -> int:
        """Count active, unexpired invitations for workspace seat reservations."""
        with self._connect() as db:
            row = db.execute(
                """SELECT COUNT(*) AS count FROM workspace_invitations
                WHERE workspace_id=? AND accepted_at IS NULL AND revoked_at IS NULL
                AND expires_at>?""",
                (workspace_id, _stamp()),
            ).fetchone()
        return int(row["count"])

    def create_invitation(
        self, workspace_id: str, actor: str, email: str, role: str
    ) -> dict:
        address = _email(email)
        if role not in {"admin", "editor", "reviewer", "viewer"}:
            raise TeamError("Unsupported invitation role")
        token = secrets.token_urlsafe(32)
        invitation_id = str(uuid4())
        now = _now()
        expires = now + timedelta(days=7)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            pending = db.execute(
                "SELECT invitation_id FROM workspace_invitations WHERE workspace_id=? "
                "AND lower(email)=? AND accepted_at IS NULL AND revoked_at IS NULL "
                "AND expires_at>?",
                (workspace_id, address, _stamp(now)),
            ).fetchone()
            if pending:
                raise TeamError("A pending invitation already exists for this email")
            db.execute(
                """INSERT INTO workspace_invitations
                VALUES (?,?,?,?,?,?,?, ?,NULL,NULL)""",
                (
                    invitation_id,
                    workspace_id,
                    address,
                    role,
                    hashlib.sha256(token.encode()).hexdigest(),
                    actor,
                    _stamp(now),
                    _stamp(expires),
                ),
            )
            self._event(
                db,
                workspace_id,
                actor,
                "invitation_created",
                "invitation",
                invitation_id,
                {"email": address, "role": role},
            )
        return {
            "invitation_id": invitation_id,
            "email": address,
            "role": role,
            "token": token,
            "expires_at": _stamp(expires),
        }

    def invitation_is_open(self, token: str, email: str) -> bool:
        """Check a link before any account is created for it."""
        if not isinstance(token, str) or not 20 <= len(token) <= 256:
            return False
        with self._connect() as db:
            row = db.execute(
                """SELECT expires_at FROM workspace_invitations WHERE token_hash=?
                AND lower(email)=? AND accepted_at IS NULL AND revoked_at IS NULL""",
                (hashlib.sha256(token.encode()).hexdigest(), _email(email)),
            ).fetchone()
        return row is not None and datetime.fromisoformat(row["expires_at"]) > _now()

    def accept_invitation(self, token: str, email: str, user_id: str) -> dict:
        if not isinstance(token, str) or not 20 <= len(token) <= 256:
            raise TeamError("Invitation token is invalid")
        address = _email(email)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT * FROM workspace_invitations WHERE token_hash=?
                AND lower(email)=? AND accepted_at IS NULL AND revoked_at IS NULL""",
                (token_hash, address),
            ).fetchone()
            if row is None:
                raise TeamError("Invitation is invalid, expired, or already used")
            if datetime.fromisoformat(row["expires_at"]) <= _now():
                raise TeamError("Invitation has expired")
            existing = db.execute(
                """SELECT 1 FROM workspace_memberships
                WHERE workspace_id=? AND user_id=?""",
                (row["workspace_id"], user_id),
            ).fetchone()
            if existing:
                raise TeamError("This account is already a workspace member")
            db.execute(
                "INSERT INTO workspace_memberships VALUES (?,?,?,?)",
                (row["workspace_id"], user_id, row["role"], _stamp()),
            )
            db.execute(
                "UPDATE workspace_invitations SET accepted_at=? WHERE invitation_id=?",
                (_stamp(), row["invitation_id"]),
            )
            self._event(
                db,
                row["workspace_id"],
                user_id,
                "invitation_accepted",
                "invitation",
                row["invitation_id"],
                {"role": row["role"]},
            )
        return {"workspace_id": row["workspace_id"], "role": row["role"]}

    def change_role(
        self, workspace_id: str, actor: str, user_id: str, role: str
    ) -> None:
        if role not in {"admin", "editor", "reviewer", "viewer"}:
            raise TeamError("Unsupported workspace role")
        with self._connect() as db:
            row = db.execute(
                """SELECT role FROM workspace_memberships
                WHERE workspace_id=? AND user_id=?""",
                (workspace_id, user_id),
            ).fetchone()
            if row is None:
                raise LookupError("Workspace member not found")
            if row["role"] == "owner":
                raise TeamError("Workspace owner role cannot be changed here")
            db.execute(
                """UPDATE workspace_memberships SET role=?
                WHERE workspace_id=? AND user_id=?""",
                (role, workspace_id, user_id),
            )
            self._event(
                db,
                workspace_id,
                actor,
                "member_role_changed",
                "member",
                user_id,
                {"role": role},
            )

    def remove_member(self, workspace_id: str, actor: str, user_id: str) -> None:
        with self._connect() as db:
            row = db.execute(
                """SELECT role FROM workspace_memberships
                WHERE workspace_id=? AND user_id=?""",
                (workspace_id, user_id),
            ).fetchone()
            if row is None:
                raise LookupError("Workspace member not found")
            if row["role"] == "owner":
                raise TeamError("Workspace owner cannot be removed")
            db.execute(
                "DELETE FROM workspace_memberships WHERE workspace_id=? AND user_id=?",
                (workspace_id, user_id),
            )
            self._event(db, workspace_id, actor, "member_removed", "member", user_id)

    def can(self, workspace_id: str, user_id: str, capability: str) -> bool:
        member = self.membership(workspace_id, user_id)
        return bool(member and capability in _ROLE_CAPABILITIES.get(member["role"], ()))

    def assign_project(self, workspace_id: str, project_id: str, actor: str) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO project_workspaces VALUES (?,?,?)",
                (project_id, workspace_id, _stamp()),
            )
            self._event(db, workspace_id, actor, "project_added", "project", project_id)

    def project_workspace(self, project_id: str) -> str | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT workspace_id FROM project_workspaces WHERE project_id=?",
                (project_id,),
            ).fetchone()
        return row["workspace_id"] if row else None

    def script_document_id(self, script_id: str) -> str | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT document_id FROM script_drafts WHERE script_id=?",
                (script_id,),
            ).fetchone()
        return row["document_id"] if row else None

    def section_document_id(self, section_id: str) -> str | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT document_id FROM document_sections WHERE section_id=?",
                (section_id,),
            ).fetchone()
        return row["document_id"] if row else None

    def managed_document_project(self, document_id: str) -> str | None:
        """Resolve a managed document through its separate metadata catalogue."""
        catalogue = self.path.with_name(self.path.name + ".documents.sqlite3")
        if not catalogue.exists():
            return None
        with sqlite3.connect(catalogue, factory=ScopedConnection) as db:
            row = db.execute(
                "SELECT project_id FROM managed_documents WHERE document_id=? "
                "AND deleted_at IS NULL",
                (document_id,),
            ).fetchone()
        return row[0] if row else None

    def project_for_resource(self, kind: str, resource_id: str) -> str | None:
        """Resolve an opaque domain resource ID to its owning project."""
        queries = {
            "document": (
                "SELECT project_id FROM content_documents WHERE document_id=?",
            ),
            "section": (
                "SELECT d.project_id FROM document_sections s "
                "JOIN content_documents d USING(document_id) WHERE s.section_id=?",
            ),
            "revision": (
                "SELECT d.project_id FROM document_revisions r "
                "JOIN content_documents d USING(document_id) WHERE r.revision_id=?",
            ),
            "script": (
                "SELECT d.project_id FROM script_drafts s "
                "JOIN content_documents d USING(document_id) WHERE s.script_id=?",
            ),
            "storyboard": (
                "SELECT project_id FROM visual_storyboards WHERE storyboard_id=?",
            ),
            "scene": (
                "SELECT b.project_id FROM visual_scenes s "
                "JOIN visual_storyboards b USING(storyboard_id) WHERE s.scene_id=?",
            ),
            "asset": ("SELECT project_id FROM visual_assets WHERE asset_id=?",),
            "track": ("SELECT project_id FROM narration_tracks WHERE track_id=?",),
            "plan": ("SELECT project_id FROM content_plans WHERE plan_id=?",),
            "task": ("SELECT project_id FROM workflow_tasks WHERE task_id=?",),
            "blocker": ("SELECT project_id FROM workflow_blockers WHERE blocker_id=?",),
        }
        query = queries.get(kind)
        if query is None:
            return None
        with self._connect() as db:
            row = db.execute(query[0], (resource_id,)).fetchone()
        return row["project_id"] if row else None

    def list_project_ids(self, workspace_id: str) -> list[str]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT project_id FROM project_workspaces WHERE workspace_id=? "
                "ORDER BY added_at,project_id",
                (workspace_id,),
            ).fetchall()
        return [row["project_id"] for row in rows]

    def record_activity(
        self,
        workspace_id: str,
        actor: str,
        event_type: str,
        entity_type: str,
        entity_id: str | None = None,
        details: dict | None = None,
    ) -> None:
        with self._connect() as db:
            self._event(
                db, workspace_id, actor, event_type, entity_type, entity_id, details
            )

    def render_job_ids(self, workspace_id: str) -> set[str]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT entity_id FROM team_activity WHERE workspace_id=? "
                "AND event_type='render_job_queued' AND entity_id IS NOT NULL",
                (workspace_id,),
            ).fetchall()
        return {row["entity_id"] for row in rows}

    def activity(self, workspace_id: str, limit: int = 100) -> list[dict]:
        bounded = max(1, min(int(limit), 200))
        with self._connect() as db:
            rows = db.execute(
                """SELECT event_id,actor_user_id,event_type,entity_type,entity_id,
                details_json,occurred_at FROM team_activity
                WHERE workspace_id=? ORDER BY occurred_at DESC,event_id DESC LIMIT ?""",
                (workspace_id, bounded),
            ).fetchall()
        return [
            {**dict(row), "details": json.loads(row["details_json"])} for row in rows
        ]

    def add_script_comment(
        self,
        workspace_id: str,
        project_id: str,
        script_id: str,
        section_id: str | None,
        actor: str,
        body: str,
    ) -> dict:
        text = body.strip() if isinstance(body, str) else ""
        if not 1 <= len(text) <= 4000:
            raise TeamError("Comment must contain 1–4000 characters")
        comment_id = str(uuid4())
        with self._connect() as db:
            db.execute(
                """INSERT INTO script_comments
                (comment_id,workspace_id,project_id,script_id,section_id,
                 author_user_id,body,created_at)
                VALUES (?,?,?,?,?,?,?,?)""",
                (
                    comment_id,
                    workspace_id,
                    project_id,
                    script_id,
                    section_id,
                    actor,
                    text,
                    _stamp(),
                ),
            )
            self._event(
                db,
                workspace_id,
                actor,
                "script_comment_added",
                "script",
                script_id,
                {"comment_id": comment_id},
            )
        return {"comment_id": comment_id, "body": text, "section_id": section_id}

    def list_script_comments(
        self, workspace_id: str, project_id: str, script_id: str
    ) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT comment_id,script_id,section_id,author_user_id,body,
                resolved_at,resolved_by,created_at FROM script_comments
                WHERE workspace_id=? AND project_id=? AND script_id=?
                ORDER BY created_at,comment_id""",
                (workspace_id, project_id, script_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def resolve_script_comment(
        self, workspace_id: str, actor: str, comment_id: str
    ) -> None:
        with self._connect() as db:
            row = db.execute(
                """SELECT script_id,resolved_at FROM script_comments
                WHERE comment_id=? AND workspace_id=?""",
                (comment_id, workspace_id),
            ).fetchone()
            if row is None:
                raise LookupError("Script comment not found")
            if row["resolved_at"] is not None:
                raise TeamError("Script comment is already resolved")
            db.execute(
                "UPDATE script_comments SET resolved_at=?,resolved_by=? "
                "WHERE comment_id=? AND resolved_at IS NULL",
                (_stamp(), actor, comment_id),
            )
            self._event(
                db,
                workspace_id,
                actor,
                "script_comment_resolved",
                "script",
                row["script_id"],
                {"comment_id": comment_id},
            )

    def add_stage_approval(
        self,
        workspace_id: str,
        project_id: str,
        stage_type: str,
        decision: str,
        actor: str,
        note: str | None,
    ) -> dict:
        allowed = {"research", "writing", "production", "review", "publication"}
        if stage_type not in allowed or decision not in {"approved", "rejected"}:
            raise TeamError("Invalid stage or approval decision")
        text = note.strip() if isinstance(note, str) else None
        if text is not None and len(text) > 1000:
            raise TeamError("Approval note is too long")
        approval_id = str(uuid4())
        with self._connect() as db:
            db.execute(
                """INSERT INTO stage_approvals VALUES (?,?,?,?,?,?,?,?)""",
                (
                    approval_id,
                    workspace_id,
                    project_id,
                    stage_type,
                    decision,
                    text or None,
                    actor,
                    _stamp(),
                ),
            )
            self._event(
                db,
                workspace_id,
                actor,
                "stage_" + decision,
                "stage",
                project_id,
                {"stage_type": stage_type, "approval_id": approval_id},
            )
        return {
            "approval_id": approval_id,
            "stage_type": stage_type,
            "decision": decision,
            "note": text,
        }

    def list_stage_approvals(self, workspace_id: str, project_id: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT approval_id, stage_type, decision, note,
                reviewer_user_id, created_at FROM stage_approvals
                WHERE workspace_id=? AND project_id=?
                ORDER BY created_at, approval_id""",
                (workspace_id, project_id),
            ).fetchall()
        return [dict(row) for row in rows]
