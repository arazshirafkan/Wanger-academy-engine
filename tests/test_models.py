"""Tests for the initial typed domain models."""

from dataclasses import FrozenInstanceError

import pytest

from wanger_academy_engine.models import (
    DocumentaryProject,
    PipelineStage,
    StageStatus,
)


def test_documentary_project_stores_identity_and_title() -> None:
    project = DocumentaryProject(project_id="doc-1", title="Bridges")

    assert project.project_id == "doc-1"
    assert project.title == "Bridges"


def test_documentary_project_is_immutable() -> None:
    project = DocumentaryProject(project_id="doc-1", title="Bridges")

    with pytest.raises(FrozenInstanceError):
        project.title = "Tunnels"  # type: ignore[misc]


def test_pipeline_stage_defaults_to_pending() -> None:
    stage = PipelineStage(name="research")

    assert stage.status is StageStatus.PENDING
