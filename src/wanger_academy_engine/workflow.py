"""Workflow orchestration for project stages, tasks, dependencies, and blockers."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path
from uuid import UUID, uuid4

from wanger_academy_engine.models import StageStatus, StageType
from wanger_academy_engine.storage import database_connection, initialize_database


@contextmanager
def _workflow_connection(
    database_path: str | Path | None, *, immediate: bool = False
) -> Iterator[sqlite3.Connection]:
    """Open a workflow transaction with named SQLite row access."""
    with database_connection(database_path, immediate=immediate) as connection:
        connection.row_factory = sqlite3.Row
        yield connection


class TaskStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class TaskPriority(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class WorkflowTask:
    project_id: UUID
    stage_type: StageType
    title: str
    task_id: UUID = field(default_factory=uuid4)
    description: str | None = None
    status: TaskStatus = TaskStatus.PENDING
    priority: TaskPriority = TaskPriority.NORMAL
    due_date: date | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    dependencies: tuple[UUID, ...] = ()
    unresolved_blockers: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.project_id, UUID) or not isinstance(self.task_id, UUID):
            raise TypeError("project_id and task_id must be UUID values")
        if not isinstance(self.stage_type, StageType):
            raise TypeError("stage_type must be a StageType")
        if not isinstance(self.title, str) or not self.title.strip():
            raise ValueError("task title must not be empty")
        object.__setattr__(self, "title", self.title.strip())
        if self.description is not None:
            if not isinstance(self.description, str):
                raise TypeError("description must be a string or None")
            object.__setattr__(self, "description", self.description.strip() or None)
        if not isinstance(self.status, TaskStatus):
            raise TypeError("status must be a TaskStatus")
        if not isinstance(self.priority, TaskPriority):
            raise TypeError("priority must be a TaskPriority")
        if self.due_date is not None and (
            not isinstance(self.due_date, date) or isinstance(self.due_date, datetime)
        ):
            raise TypeError("due_date must be a date or None")
        for name in ("created_at", "updated_at"):
            value = getattr(self, name)
            if (
                not isinstance(value, datetime)
                or value.tzinfo is None
                or value.utcoffset() is None
            ):
                raise ValueError(f"{name} must be timezone-aware")
            object.__setattr__(self, name, value.astimezone(UTC))
        if self.completed_at is not None:
            value = self.completed_at
            if (
                not isinstance(value, datetime)
                or value.tzinfo is None
                or value.utcoffset() is None
            ):
                raise ValueError("completed_at must be timezone-aware")
            object.__setattr__(self, "completed_at", value.astimezone(UTC))
        if self.updated_at < self.created_at:
            raise ValueError("updated_at must not be earlier than created_at")
        if self.status is TaskStatus.COMPLETED and self.completed_at is None:
            raise ValueError("completed tasks must have completed_at")
        if self.status is not TaskStatus.COMPLETED and self.completed_at is not None:
            raise ValueError("only completed tasks may have completed_at")
        if not isinstance(self.dependencies, tuple) or any(
            not isinstance(item, UUID) for item in self.dependencies
        ):
            raise TypeError("dependencies must be a tuple of UUID values")
        if type(self.unresolved_blockers) is not int or self.unresolved_blockers < 0:
            raise ValueError("unresolved_blockers must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class WorkflowBlocker:
    project_id: UUID
    stage_type: StageType
    description: str
    blocker_id: UUID = field(default_factory=uuid4)
    task_id: UUID | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    resolved_at: datetime | None = None
    resolution_note: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.project_id, UUID) or not isinstance(
            self.blocker_id, UUID
        ):
            raise TypeError("project_id and blocker_id must be UUID values")
        if self.task_id is not None and not isinstance(self.task_id, UUID):
            raise TypeError("task_id must be a UUID or None")
        if not isinstance(self.stage_type, StageType):
            raise TypeError("stage_type must be a StageType")
        if not isinstance(self.description, str) or not self.description.strip():
            raise ValueError("blocker description must not be empty")
        object.__setattr__(self, "description", self.description.strip())
        if not isinstance(self.created_at, datetime):
            raise TypeError("created_at must be a datetime")
        for name in ("created_at", "resolved_at"):
            value = getattr(self, name)
            if value is not None:
                if (
                    not isinstance(value, datetime)
                    or value.tzinfo is None
                    or value.utcoffset() is None
                ):
                    raise ValueError(f"{name} must be timezone-aware")
                object.__setattr__(self, name, value.astimezone(UTC))
        if self.resolution_note is not None:
            if not isinstance(self.resolution_note, str):
                raise TypeError("resolution_note must be a string or None")
            object.__setattr__(
                self, "resolution_note", self.resolution_note.strip() or None
            )
        if self.resolved_at is None and self.resolution_note is not None:
            raise ValueError("unresolved blockers cannot have a resolution_note")
        if self.resolved_at is not None and not self.resolution_note:
            raise ValueError("resolved blockers require a resolution_note")


@dataclass(frozen=True, slots=True)
class WorkflowEvent:
    event_id: int
    project_id: UUID
    entity_type: str
    entity_id: str
    event_type: str
    from_state: str | None
    to_state: str | None
    note: str | None
    occurred_at: datetime


class WorkflowError(RuntimeError):
    """Base class for workflow rule violations."""


class WorkflowNotFoundError(WorkflowError):
    """Raised when a project, task, or blocker cannot be found."""


class WorkflowConflictError(WorkflowError):
    """Raised when a requested transition conflicts with workflow rules."""


class WorkflowRepository:
    """Persist workflow state and audit events transactionally in SQLite."""

    def __init__(self, database_path: str | Path | None = None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def create_task(self, task: WorkflowTask) -> WorkflowTask:
        if not isinstance(task, WorkflowTask):
            raise TypeError("task must be a WorkflowTask")
        if task.status is not TaskStatus.PENDING or task.completed_at is not None:
            raise WorkflowConflictError("new tasks must start in pending status")
        if task.dependencies or task.unresolved_blockers:
            raise WorkflowConflictError(
                "new tasks cannot include pre-existing workflow relationships"
            )
        with _workflow_connection(self._database_path, immediate=True) as connection:
            _require_active_project(connection, task.project_id)
            stage_row = connection.execute(
                """SELECT status FROM project_stages
                WHERE project_id = ? AND stage_type = ?""",
                (str(task.project_id), task.stage_type.value),
            ).fetchone()
            if stage_row is None or stage_row["status"] == StageStatus.COMPLETE.value:
                raise WorkflowConflictError(
                    "tasks cannot be added to a completed stage"
                )
            connection.execute(
                """INSERT INTO workflow_tasks (
                    task_id, project_id, stage_type, title, description, status,
                    priority, due_date, created_at, updated_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(task.task_id),
                    str(task.project_id),
                    task.stage_type.value,
                    task.title,
                    task.description,
                    task.status.value,
                    task.priority.value,
                    task.due_date.isoformat() if task.due_date else None,
                    _dt(task.created_at),
                    _dt(task.updated_at),
                    _dt(task.completed_at) if task.completed_at else None,
                ),
            )
            _event(
                connection,
                task.project_id,
                "task",
                task.task_id,
                "created",
                None,
                task.status.value,
                None,
            )
            return task

    def get_task(self, task_id: UUID) -> WorkflowTask | None:
        with _workflow_connection(self._database_path) as connection:
            row = connection.execute(
                "SELECT * FROM workflow_tasks WHERE task_id = ?", (str(task_id),)
            ).fetchone()
            return _task_from_row(connection, row) if row else None

    def list_tasks(
        self, project_id: UUID, stage_type: StageType | None = None
    ) -> tuple[WorkflowTask, ...]:
        with _workflow_connection(self._database_path) as connection:
            _require_project(connection, project_id)
            if stage_type is None:
                rows = connection.execute(
                    """SELECT * FROM workflow_tasks WHERE project_id = ?
                    ORDER BY CASE stage_type
                        WHEN 'research' THEN 0 WHEN 'writing' THEN 1
                        WHEN 'production' THEN 2 WHEN 'review' THEN 3 ELSE 4 END,
                    created_at, task_id""",
                    (str(project_id),),
                ).fetchall()
            else:
                rows = connection.execute(
                    """SELECT * FROM workflow_tasks
                    WHERE project_id = ? AND stage_type = ?
                    ORDER BY created_at, task_id""",
                    (str(project_id), stage_type.value),
                ).fetchall()
            return tuple(_task_from_row(connection, row) for row in rows)

    def set_task_status(
        self, task_id: UUID, status: TaskStatus, note: str | None = None
    ) -> WorkflowTask:
        if not isinstance(status, TaskStatus):
            raise TypeError("status must be a TaskStatus")
        normalized_note = _optional_note(note)
        now = datetime.now(UTC)
        with _workflow_connection(self._database_path, immediate=True) as connection:
            row = connection.execute(
                "SELECT * FROM workflow_tasks WHERE task_id = ?", (str(task_id),)
            ).fetchone()
            if row is None:
                raise WorkflowNotFoundError(f"Task {task_id} was not found.")
            project_id = UUID(row["project_id"])
            _require_active_project(connection, project_id)
            current = TaskStatus(row["status"])
            allowed = {
                TaskStatus.PENDING: {TaskStatus.IN_PROGRESS, TaskStatus.CANCELLED},
                TaskStatus.IN_PROGRESS: {
                    TaskStatus.PENDING,
                    TaskStatus.COMPLETED,
                    TaskStatus.CANCELLED,
                },
                TaskStatus.COMPLETED: {TaskStatus.IN_PROGRESS},
                TaskStatus.CANCELLED: {TaskStatus.PENDING},
            }
            if status is current:
                return _task_from_row(connection, row)
            if status not in allowed[current]:
                raise WorkflowConflictError(
                    f"Task transition {current.value} -> {status.value} is not allowed."
                )
            if current in (TaskStatus.COMPLETED, TaskStatus.CANCELLED) and status in (
                TaskStatus.PENDING,
                TaskStatus.IN_PROGRESS,
            ):
                stage = connection.execute(
                    """SELECT status FROM project_stages
                    WHERE project_id = ? AND stage_type = ?""",
                    (str(project_id), row["stage_type"]),
                ).fetchone()
                if stage["status"] == StageStatus.COMPLETE.value:
                    raise WorkflowConflictError(
                        "reopen the stage before reopening one of its tasks"
                    )
            if (
                current
                in (
                    TaskStatus.COMPLETED,
                    TaskStatus.CANCELLED,
                )
                and not normalized_note
            ):
                raise WorkflowConflictError(
                    "reopening a terminal task requires a reason"
                )
            if status is TaskStatus.COMPLETED:
                unresolved = connection.execute(
                    """SELECT COUNT(*) FROM workflow_blockers
                    WHERE task_id = ? AND resolved_at IS NULL""",
                    (str(task_id),),
                ).fetchone()[0]
                if unresolved:
                    raise WorkflowConflictError("task has unresolved blockers")
                incomplete = connection.execute(
                    """SELECT COUNT(*) FROM workflow_task_dependencies d
                    JOIN workflow_tasks dependency
                        ON dependency.task_id = d.depends_on_task_id
                    WHERE d.task_id = ? AND dependency.status != 'completed'""",
                    (str(task_id),),
                ).fetchone()[0]
                if incomplete:
                    raise WorkflowConflictError("task has incomplete dependencies")
            completed_at = _dt(now) if status is TaskStatus.COMPLETED else None
            connection.execute(
                """UPDATE workflow_tasks
                SET status = ?, updated_at = ?, completed_at = ?
                WHERE task_id = ?""",
                (status.value, _dt(now), completed_at, str(task_id)),
            )
            _event(
                connection,
                project_id,
                "task",
                task_id,
                "status_changed",
                current.value,
                status.value,
                normalized_note,
            )
            updated = connection.execute(
                "SELECT * FROM workflow_tasks WHERE task_id = ?", (str(task_id),)
            ).fetchone()
            return _task_from_row(connection, updated)

    def add_dependency(self, task_id: UUID, depends_on_task_id: UUID) -> None:
        if task_id == depends_on_task_id:
            raise WorkflowConflictError("a task cannot depend on itself")
        with _workflow_connection(self._database_path, immediate=True) as connection:
            task = _require_task(connection, task_id)
            dependency = _require_task(connection, depends_on_task_id)
            project_id = UUID(task["project_id"])
            _require_active_project(connection, project_id)
            if task["status"] in (
                TaskStatus.COMPLETED.value,
                TaskStatus.CANCELLED.value,
            ):
                raise WorkflowConflictError(
                    "reopen the task before changing its dependencies"
                )
            if dependency["project_id"] != task["project_id"]:
                raise WorkflowConflictError(
                    "task dependencies must belong to the same project"
                )
            order = {stage: index for index, stage in enumerate(StageType)}
            if (
                order[StageType(dependency["stage_type"])]
                > order[StageType(task["stage_type"])]
            ):
                raise WorkflowConflictError(
                    "a task cannot depend on a later workflow stage"
                )
            cycle = connection.execute(
                """WITH RECURSIVE chain(task_id) AS (
                    SELECT depends_on_task_id FROM workflow_task_dependencies
                    WHERE task_id = ?
                    UNION
                    SELECT d.depends_on_task_id
                    FROM workflow_task_dependencies d
                    JOIN chain c ON d.task_id = c.task_id
                )
                SELECT 1 FROM chain WHERE task_id = ? LIMIT 1""",
                (str(depends_on_task_id), str(task_id)),
            ).fetchone()
            if cycle:
                raise WorkflowConflictError("dependency would create a cycle")
            try:
                connection.execute(
                    """INSERT INTO workflow_task_dependencies
                    (task_id, depends_on_task_id, created_at) VALUES (?, ?, ?)""",
                    (str(task_id), str(depends_on_task_id), _dt(datetime.now(UTC))),
                )
            except sqlite3.IntegrityError as exc:
                if "UNIQUE" in str(exc):
                    raise WorkflowConflictError("dependency already exists") from exc
                raise
            _event(
                connection,
                project_id,
                "task",
                task_id,
                "dependency_added",
                None,
                str(depends_on_task_id),
                None,
            )

    def remove_dependency(self, task_id: UUID, depends_on_task_id: UUID) -> bool:
        with _workflow_connection(self._database_path, immediate=True) as connection:
            task = _require_task(connection, task_id)
            _require_active_project(connection, UUID(task["project_id"]))
            if task["status"] in (
                TaskStatus.COMPLETED.value,
                TaskStatus.CANCELLED.value,
            ):
                raise WorkflowConflictError(
                    "reopen the task before changing its dependencies"
                )
            cursor = connection.execute(
                """DELETE FROM workflow_task_dependencies
                WHERE task_id = ? AND depends_on_task_id = ?""",
                (str(task_id), str(depends_on_task_id)),
            )
            if cursor.rowcount:
                _event(
                    connection,
                    UUID(task["project_id"]),
                    "task",
                    task_id,
                    "dependency_removed",
                    str(depends_on_task_id),
                    None,
                    None,
                )
            return cursor.rowcount > 0

    def add_blocker(
        self,
        project_id: UUID,
        stage_type: StageType,
        description: str,
        task_id: UUID | None = None,
    ) -> WorkflowBlocker:
        blocker = WorkflowBlocker(
            project_id=project_id,
            stage_type=stage_type,
            description=description,
            task_id=task_id,
        )
        with _workflow_connection(self._database_path, immediate=True) as connection:
            _require_active_project(connection, project_id)
            stage_row = connection.execute(
                """SELECT status FROM project_stages
                WHERE project_id = ? AND stage_type = ?""",
                (str(project_id), stage_type.value),
            ).fetchone()
            if stage_row is None or stage_row["status"] == StageStatus.COMPLETE.value:
                raise WorkflowConflictError(
                    "blockers cannot be added to a completed stage"
                )
            if task_id is not None:
                task = _require_task(connection, task_id)
                if (
                    task["project_id"] != str(project_id)
                    or task["stage_type"] != stage_type.value
                ):
                    raise WorkflowConflictError(
                        "blocker task must belong to the selected project stage"
                    )
                if task["status"] in (
                    TaskStatus.COMPLETED.value,
                    TaskStatus.CANCELLED.value,
                ):
                    raise WorkflowConflictError(
                        "reopen the task before adding a blocker"
                    )
            connection.execute(
                """INSERT INTO workflow_blockers
                (blocker_id, project_id, stage_type, task_id, description,
                 created_at, resolved_at, resolution_note)
                VALUES (?, ?, ?, ?, ?, ?, NULL, NULL)""",
                (
                    str(blocker.blocker_id),
                    str(project_id),
                    stage_type.value,
                    str(task_id) if task_id else None,
                    description,
                    _dt(blocker.created_at),
                ),
            )
            _event(
                connection,
                project_id,
                "blocker",
                blocker.blocker_id,
                "created",
                None,
                "open",
                description,
            )
        return blocker

    def resolve_blocker(
        self, blocker_id: UUID, resolution_note: str
    ) -> WorkflowBlocker:
        note = _optional_note(resolution_note)
        if not note:
            raise ValueError("resolution note must not be empty")
        now = datetime.now(UTC)
        with _workflow_connection(self._database_path, immediate=True) as connection:
            row = connection.execute(
                "SELECT * FROM workflow_blockers WHERE blocker_id = ?",
                (str(blocker_id),),
            ).fetchone()
            if row is None:
                raise WorkflowNotFoundError(f"Blocker {blocker_id} was not found.")
            project_id = UUID(row["project_id"])
            _require_active_project(connection, project_id)
            if row["resolved_at"] is not None:
                raise WorkflowConflictError("blocker is already resolved")
            connection.execute(
                """UPDATE workflow_blockers SET resolved_at = ?, resolution_note = ?
                WHERE blocker_id = ?""",
                (_dt(now), note, str(blocker_id)),
            )
            _event(
                connection,
                project_id,
                "blocker",
                blocker_id,
                "resolved",
                "open",
                "resolved",
                note,
            )
            updated = connection.execute(
                "SELECT * FROM workflow_blockers WHERE blocker_id = ?",
                (str(blocker_id),),
            ).fetchone()
            return _blocker_from_row(updated)

    def list_blockers(
        self, project_id: UUID, *, unresolved_only: bool = False
    ) -> tuple[WorkflowBlocker, ...]:
        with _workflow_connection(self._database_path) as connection:
            _require_project(connection, project_id)
            query = "SELECT * FROM workflow_blockers WHERE project_id = ?"
            params: list[object] = [str(project_id)]
            if unresolved_only:
                query += " AND resolved_at IS NULL"
            query += " ORDER BY created_at, blocker_id"
            return tuple(
                _blocker_from_row(row) for row in connection.execute(query, params)
            )

    def transition_stage(
        self,
        project_id: UUID,
        stage_type: StageType,
        status: StageStatus,
        note: str | None = None,
    ) -> None:
        if not isinstance(stage_type, StageType) or not isinstance(status, StageStatus):
            raise TypeError("stage_type and status must be valid workflow enums")
        normalized_note = _optional_note(note)
        with _workflow_connection(self._database_path, immediate=True) as connection:
            _require_active_project(connection, project_id)
            row = connection.execute(
                """SELECT status FROM project_stages
                WHERE project_id = ? AND stage_type = ?""",
                (str(project_id), stage_type.value),
            ).fetchone()
            if row is None:
                raise WorkflowNotFoundError(f"Stage {stage_type.value} was not found.")
            current = StageStatus(row["status"])
            allowed = {
                StageStatus.PENDING: {StageStatus.IN_PROGRESS},
                StageStatus.IN_PROGRESS: {StageStatus.COMPLETE},
                StageStatus.COMPLETE: {StageStatus.IN_PROGRESS},
            }
            if status is current:
                return
            if status not in allowed[current]:
                raise WorkflowConflictError(
                    f"Stage transition {current.value} -> {status.value} "
                    "is not allowed."
                )
            if current is StageStatus.COMPLETE and not normalized_note:
                raise WorkflowConflictError(
                    "reopening a completed stage requires a reason"
                )
            if status is StageStatus.IN_PROGRESS:
                stage_order = tuple(StageType).index(stage_type)
                if current is StageStatus.COMPLETE:
                    later_stages = tuple(StageType)[stage_order + 1 :]
                    if later_stages:
                        placeholders = ",".join("?" for _ in later_stages)
                        later_states = connection.execute(
                            f"SELECT status FROM project_stages WHERE project_id = ? "
                            f"AND stage_type IN ({placeholders})",
                            (str(project_id), *(item.value for item in later_stages)),
                        ).fetchall()
                        if any(
                            item["status"] != StageStatus.PENDING.value
                            for item in later_states
                        ):
                            raise WorkflowConflictError(
                                "reopen downstream stages before reopening this stage"
                            )
                if stage_order:
                    previous_stage = tuple(StageType)[stage_order - 1]
                    previous = connection.execute(
                        """SELECT status FROM project_stages
                WHERE project_id = ? AND stage_type = ?""",
                        (str(project_id), previous_stage.value),
                    ).fetchone()
                    if previous["status"] != StageStatus.COMPLETE.value:
                        raise WorkflowConflictError(
                            "the previous stage "
                            f"({previous_stage.value}) must be complete first"
                        )
            if status is StageStatus.COMPLETE:
                incomplete = connection.execute(
                    """SELECT COUNT(*) FROM workflow_tasks
                    WHERE project_id = ? AND stage_type = ?
                    AND status NOT IN ('completed', 'cancelled')""",
                    (str(project_id), stage_type.value),
                ).fetchone()[0]
                blockers = connection.execute(
                    """SELECT COUNT(*) FROM workflow_blockers
                    WHERE project_id = ? AND stage_type = ? AND resolved_at IS NULL""",
                    (str(project_id), stage_type.value),
                ).fetchone()[0]
                if incomplete:
                    raise WorkflowConflictError("stage has incomplete tasks")
                if blockers:
                    raise WorkflowConflictError("stage has unresolved blockers")
            connection.execute(
                """UPDATE project_stages SET status = ?,
                notes = COALESCE(?, notes)
                WHERE project_id = ? AND stage_type = ?""",
                (status.value, normalized_note, str(project_id), stage_type.value),
            )
            _event(
                connection,
                project_id,
                "stage",
                stage_type.value,
                "status_changed",
                current.value,
                status.value,
                normalized_note,
            )

    def progress(self, project_id: UUID) -> dict[str, object]:
        with _workflow_connection(self._database_path) as connection:
            _require_project(connection, project_id)
            result: dict[str, object] = {"project_id": str(project_id), "stages": []}
            stage_rows = connection.execute(
                """SELECT stage_type, status FROM project_stages
                WHERE project_id = ? ORDER BY stage_order""",
                (str(project_id),),
            ).fetchall()
            total = completed = cancelled = blockers_total = 0
            stages = []
            for stage in stage_rows:
                counts = connection.execute(
                    """SELECT
                        COUNT(*) AS total,
                        SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END)
                            AS completed,
                        SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END)
                            AS cancelled
                    FROM workflow_tasks WHERE project_id = ? AND stage_type = ?""",
                    (str(project_id), stage["stage_type"]),
                ).fetchone()
                blockers = connection.execute(
                    """SELECT COUNT(*) FROM workflow_blockers
                    WHERE project_id = ? AND stage_type = ? AND resolved_at IS NULL""",
                    (str(project_id), stage["stage_type"]),
                ).fetchone()[0]
                stage_total = counts["total"]
                stage_completed = counts["completed"] or 0
                stage_cancelled = counts["cancelled"] or 0
                denominator = stage_total - stage_cancelled
                percent = (
                    round(stage_completed * 100 / denominator) if denominator else 0
                )
                stages.append(
                    {
                        "stage_type": stage["stage_type"],
                        "status": stage["status"],
                        "total_tasks": stage_total,
                        "completed_tasks": stage_completed,
                        "cancelled_tasks": stage_cancelled,
                        "open_blockers": blockers,
                        "progress_percent": percent,
                    }
                )
                total += stage_total
                completed += stage_completed
                cancelled += stage_cancelled
                blockers_total += blockers
            denominator = total - cancelled
            result.update(
                {
                    "total_tasks": total,
                    "completed_tasks": completed,
                    "cancelled_tasks": cancelled,
                    "open_blockers": blockers_total,
                    "progress_percent": (
                        round(completed * 100 / denominator) if denominator else 0
                    ),
                    "stages": stages,
                }
            )
            return result

    def events(self, project_id: UUID, limit: int = 100) -> tuple[WorkflowEvent, ...]:
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("event limit must be between 1 and 1000")
        with _workflow_connection(self._database_path) as connection:
            _require_project(connection, project_id)
            rows = connection.execute(
                """SELECT * FROM workflow_events WHERE project_id = ?
                ORDER BY event_id DESC LIMIT ?""",
                (str(project_id), limit),
            ).fetchall()
            return tuple(
                WorkflowEvent(
                    event_id=row["event_id"],
                    project_id=UUID(row["project_id"]),
                    entity_type=row["entity_type"],
                    entity_id=row["entity_id"],
                    event_type=row["event_type"],
                    from_state=row["from_state"],
                    to_state=row["to_state"],
                    note=row["note"],
                    occurred_at=datetime.fromisoformat(row["occurred_at"]).astimezone(
                        UTC
                    ),
                )
                for row in rows
            )


class WorkflowService:
    """Expose validated workflow use cases."""

    def __init__(self, repository: WorkflowRepository) -> None:
        self.repository = repository

    def create_task(
        self, project_id: UUID, stage_type: StageType, title: str, **kwargs
    ) -> WorkflowTask:
        return self.repository.create_task(
            WorkflowTask(
                project_id=project_id, stage_type=stage_type, title=title, **kwargs
            )
        )

    def list_tasks(self, project_id: UUID, stage_type: StageType | None = None):
        return self.repository.list_tasks(project_id, stage_type)

    def set_task_status(
        self, task_id: UUID, status: TaskStatus, note: str | None = None
    ):
        return self.repository.set_task_status(task_id, status, note)

    def add_dependency(self, task_id: UUID, depends_on_task_id: UUID) -> None:
        self.repository.add_dependency(task_id, depends_on_task_id)

    def remove_dependency(self, task_id: UUID, depends_on_task_id: UUID) -> bool:
        return self.repository.remove_dependency(task_id, depends_on_task_id)

    def add_blocker(
        self,
        project_id: UUID,
        stage_type: StageType,
        description: str,
        task_id: UUID | None = None,
    ) -> WorkflowBlocker:
        return self.repository.add_blocker(project_id, stage_type, description, task_id)

    def resolve_blocker(self, blocker_id: UUID, resolution_note: str):
        return self.repository.resolve_blocker(blocker_id, resolution_note)

    def list_blockers(self, project_id: UUID, unresolved_only: bool = False):
        return self.repository.list_blockers(
            project_id, unresolved_only=unresolved_only
        )

    def transition_stage(
        self,
        project_id: UUID,
        stage_type: StageType,
        status: StageStatus,
        note: str | None = None,
    ) -> None:
        self.repository.transition_stage(project_id, stage_type, status, note)

    def progress(self, project_id: UUID):
        return self.repository.progress(project_id)

    def events(self, project_id: UUID, limit: int = 100):
        return self.repository.events(project_id, limit)



@contextmanager
def _workflow_connection(
    database_path: str | Path | None, *, immediate: bool = False
):
    with database_connection(database_path, immediate=immediate) as connection:
        connection.row_factory = sqlite3.Row
        yield connection


def _require_project(connection: sqlite3.Connection, project_id: UUID):
    row = connection.execute(
        "SELECT project_id FROM projects WHERE project_id = ?", (str(project_id),)
    ).fetchone()
    if row is None:
        raise WorkflowNotFoundError(f"Project {project_id} was not found.")
    return row


def _require_active_project(connection: sqlite3.Connection, project_id: UUID):
    row = connection.execute(
        "SELECT archived_at, status FROM projects WHERE project_id = ?",
        (str(project_id),),
    ).fetchone()
    if row is None:
        raise WorkflowNotFoundError(f"Project {project_id} was not found.")
    if row["archived_at"] is not None:
        raise WorkflowConflictError("archived projects cannot be changed")
    if row["status"] != "active":
        raise WorkflowConflictError(
            "only active projects can be changed by the workflow engine"
        )


def _require_task(connection: sqlite3.Connection, task_id: UUID):
    row = connection.execute(
        "SELECT * FROM workflow_tasks WHERE task_id = ?", (str(task_id),)
    ).fetchone()
    if row is None:
        raise WorkflowNotFoundError(f"Task {task_id} was not found.")
    return row


def _event(
    connection,
    project_id,
    entity_type,
    entity_id,
    event_type,
    from_state,
    to_state,
    note,
):
    connection.execute(
        """INSERT INTO workflow_events
        (project_id, entity_type, entity_id, event_type, from_state, to_state,
         note, occurred_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            str(project_id),
            entity_type,
            str(entity_id),
            event_type,
            from_state,
            to_state,
            note,
            _dt(datetime.now(UTC)),
        ),
    )


def _task_from_row(connection, row) -> WorkflowTask:
    task_id = UUID(row["task_id"])
    dependencies = tuple(
        UUID(item[0])
        for item in connection.execute(
            """SELECT depends_on_task_id FROM workflow_task_dependencies
        WHERE task_id = ? ORDER BY created_at, depends_on_task_id""",
            (str(task_id),),
        )
    )
    blockers = connection.execute(
        """SELECT COUNT(*) FROM workflow_blockers
        WHERE task_id = ? AND resolved_at IS NULL""",
        (str(task_id),),
    ).fetchone()[0]
    return WorkflowTask(
        project_id=UUID(row["project_id"]),
        stage_type=StageType(row["stage_type"]),
        title=row["title"],
        task_id=task_id,
        description=row["description"],
        status=TaskStatus(row["status"]),
        priority=TaskPriority(row["priority"]),
        due_date=date.fromisoformat(row["due_date"]) if row["due_date"] else None,
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
        completed_at=(
            datetime.fromisoformat(row["completed_at"]) if row["completed_at"] else None
        ),
        dependencies=dependencies,
        unresolved_blockers=blockers,
    )


def _blocker_from_row(row) -> WorkflowBlocker:
    return WorkflowBlocker(
        project_id=UUID(row["project_id"]),
        stage_type=StageType(row["stage_type"]),
        description=row["description"],
        blocker_id=UUID(row["blocker_id"]),
        task_id=UUID(row["task_id"]) if row["task_id"] else None,
        created_at=datetime.fromisoformat(row["created_at"]),
        resolved_at=(
            datetime.fromisoformat(row["resolved_at"]) if row["resolved_at"] else None
        ),
        resolution_note=row["resolution_note"],
    )


def _optional_note(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("note must be a string or None")
    return value.strip() or None


def _dt(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat()
