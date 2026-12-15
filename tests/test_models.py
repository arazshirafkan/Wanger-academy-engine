"""Tests for the immutable documentary project domain models."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from uuid import UUID

import pytest

from wanger_academy_engine.models import (
    DocumentaryProject,
    PipelineStage,
    ProjectStatus,
    StageStatus,
    StageType,
)


def test_enum_values() -> None:
    assert [status.value for status in ProjectStatus] == [
        "active",
        "on_hold",
        "completed",
        "archived",
    ]
    assert [stage.value for stage in StageType] == [
        "research",
        "writing",
        "production",
        "review",
        "publication",
    ]
    assert [status.value for status in StageStatus] == [
        "pending",
        "in_progress",
        "complete",
    ]


def test_project_generates_unique_uuid_ids() -> None:
    first = DocumentaryProject(title="Bridges")
    second = DocumentaryProject(title="Tunnels")

    assert isinstance(first.project_id, UUID)
    assert first.project_id != second.project_id


def test_project_defaults_and_standard_stage_order() -> None:
    project = DocumentaryProject(title="  Bridges  ")

    assert project.title == "Bridges"
    assert project.summary is None
    assert project.topic is None
    assert project.languages == frozenset()
    assert project.audience is None
    assert project.status is ProjectStatus.ACTIVE
    assert project.created_at.tzinfo is UTC
    assert project.updated_at.tzinfo is UTC
    assert project.archived_at is None
    assert project.target_release_date is None
    assert tuple(stage.stage_type for stage in project.stages) == tuple(StageType)
    assert all(stage.status is StageStatus.PENDING for stage in project.stages)


def test_project_accepts_target_release_date() -> None:
    release_date = date(2027, 6, 15)

    project = DocumentaryProject(title="Bridges", target_release_date=release_date)

    assert project.target_release_date is release_date


def test_project_normalizes_archived_at_to_utc() -> None:
    archive_time = datetime(2027, 6, 15, 12, 30, tzinfo=timezone(timedelta(hours=4)))

    project = DocumentaryProject(title="Bridges", archived_at=archive_time)

    assert project.archived_at == datetime(2027, 6, 15, 8, 30, tzinfo=UTC)
    assert project.archived_at.tzinfo is UTC


def test_project_normalizes_negative_offset_archived_at_to_utc() -> None:
    archive_time = datetime(2027, 6, 15, 12, 30, tzinfo=timezone(timedelta(hours=-5)))

    project = DocumentaryProject(title="Bridges", archived_at=archive_time)

    assert project.archived_at == datetime(2027, 6, 15, 17, 30, tzinfo=UTC)
    assert project.archived_at.tzinfo is UTC


def test_project_rejects_naive_archived_at() -> None:
    with pytest.raises(ValueError, match="archived_at must be timezone-aware"):
        DocumentaryProject(title="Bridges", archived_at=datetime(2026, 1, 1))


def test_project_rejects_invalid_archived_at_type() -> None:
    with pytest.raises(TypeError, match="archived_at must be a datetime"):
        DocumentaryProject(title="Bridges", archived_at="2026-01-01T00:00:00Z")  # type: ignore[arg-type]


def test_project_rejects_datetime_as_target_release_date() -> None:
    release_datetime = datetime(2027, 6, 15, tzinfo=UTC)

    with pytest.raises(TypeError, match="target_release_date must be a date"):
        DocumentaryProject(title="Bridges", target_release_date=release_datetime)


@pytest.mark.parametrize(
    "stages",
    [
        tuple(
            PipelineStage(stage) for stage in StageType if stage is not StageType.REVIEW
        )
        + (PipelineStage(StageType.PUBLICATION),),
        tuple(PipelineStage(stage) for stage in tuple(StageType)[:-1]),
    ],
)
def test_project_rejects_duplicate_or_incomplete_stages(
    stages: tuple[PipelineStage, ...],
) -> None:
    with pytest.raises(ValueError):
        DocumentaryProject(title="Bridges", stages=stages)


def test_project_rejects_stages_in_wrong_order() -> None:
    stages = tuple(PipelineStage(stage) for stage in reversed(StageType))

    with pytest.raises(ValueError, match="standard workflow order"):
        DocumentaryProject(title="Bridges", stages=stages)


@pytest.mark.parametrize("title", ["", "   ", "\t\n"])
def test_project_rejects_empty_title(title: str) -> None:
    with pytest.raises(ValueError, match="title must not be empty"):
        DocumentaryProject(title=title)


@pytest.mark.parametrize("field_name", ["summary", "topic", "audience"])
def test_optional_text_fields_normalize_blank_values_to_none(
    field_name: str,
) -> None:
    project = DocumentaryProject(title="Bridges", **{field_name: "  \t "})

    assert getattr(project, field_name) is None


@pytest.mark.parametrize("languages", [{"en", "fa"}, frozenset({"en", "fa"})])
def test_project_stores_languages_as_frozenset(
    languages: set[str] | frozenset[str],
) -> None:
    project = DocumentaryProject(title="Bridges", languages=languages)

    assert project.languages == frozenset({"en", "fa"})
    assert isinstance(project.languages, frozenset)


@pytest.mark.parametrize("language", ["EN", "e", "eng", "en-US", "۱ا"])
def test_project_rejects_language_codes_not_two_lowercase_letters(
    language: str,
) -> None:
    with pytest.raises(ValueError, match="two lowercase letters"):
        DocumentaryProject(title="Bridges", languages={language})


def test_project_rejects_non_set_languages() -> None:
    with pytest.raises(TypeError, match="languages must be a set or frozenset"):
        DocumentaryProject(title="Bridges", languages=["en"])  # type: ignore[arg-type]


@pytest.mark.parametrize("field_name", ["created_at", "updated_at"])
def test_project_rejects_naive_datetimes(field_name: str) -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        DocumentaryProject(title="Bridges", **{field_name: datetime(2026, 1, 1)})


@pytest.mark.parametrize("field_name", ["created_at", "updated_at", "archived_at"])
def test_project_rejects_tzinfo_without_utc_offset(field_name: str) -> None:
    class NoOffset(tzinfo):
        def utcoffset(self, dt: datetime | None) -> None:
            return None

        def dst(self, dt: datetime | None) -> None:
            return None

        def tzname(self, dt: datetime | None) -> str:
            return "invalid"

    with pytest.raises(ValueError, match="timezone-aware"):
        DocumentaryProject(
            title="Bridges", **{field_name: datetime(2026, 1, 1, tzinfo=NoOffset())}
        )  # type: ignore[arg-type]


def test_project_rejects_updated_at_before_created_at() -> None:
    created = datetime(2026, 1, 2, tzinfo=UTC)
    updated = datetime(2026, 1, 1, tzinfo=UTC)

    with pytest.raises(ValueError, match="updated_at must not be earlier"):
        DocumentaryProject(title="Bridges", created_at=created, updated_at=updated)


def test_project_checks_enum_field_types() -> None:
    with pytest.raises(TypeError, match="ProjectStatus"):
        DocumentaryProject(title="Bridges", status="active")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="StageType"):
        PipelineStage(stage_type="research")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="StageStatus"):
        PipelineStage(stage_type=StageType.RESEARCH, status="pending")  # type: ignore[arg-type]


def test_models_are_immutable() -> None:
    project = DocumentaryProject(title="Bridges")
    stage = project.stages[0]

    with pytest.raises(FrozenInstanceError):
        project.title = "Tunnels"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        stage.status = StageStatus.COMPLETE  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        project.extra = "value"  # type: ignore[attr-defined]
    with pytest.raises(FrozenInstanceError):
        project.archived_at = datetime.now(UTC)  # type: ignore[misc]


def test_replace_creates_updated_project_without_mutating_original() -> None:
    original = DocumentaryProject(title="Bridges")
    updated = replace(
        original,
        title="Railway bridges",
        status=ProjectStatus.ON_HOLD,
        updated_at=original.updated_at + timedelta(minutes=1),
    )

    assert original.title == "Bridges"
    assert original.status is ProjectStatus.ACTIVE
    assert updated.title == "Railway bridges"
    assert updated.status is ProjectStatus.ON_HOLD
    assert updated.project_id == original.project_id
    assert updated.updated_at > original.updated_at


def test_stage_notes_trim_and_blank_notes_become_none() -> None:
    stage = PipelineStage(StageType.RESEARCH, notes="  Initial sources  ")
    blank_stage = PipelineStage(StageType.WRITING, notes="   ")

    assert stage.notes == "Initial sources"
    assert blank_stage.notes is None
