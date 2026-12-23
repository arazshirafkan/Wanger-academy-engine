import pytest


def make_client(database_path):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from wanger_academy_engine.web import create_app

    client = TestClient(create_app(database_path))
    response = client.post(
        "/api/auth/bootstrap",
        headers={"origin": "http://testserver"},
        json={
            "email": "owner@example.test",
            "password": "correct horse battery staple",
        },
    )
    assert response.status_code == 201
    return client


def create_project(client):
    response = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "Integrated documentary", "languages": ["en", "fa"]},
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_project_workspace_exposes_real_domain_modules(tmp_path):
    client = make_client(tmp_path / "workspace.sqlite")
    project_id = create_project(client)

    response = client.get(f"/api/projects/{project_id}/workspace")
    assert response.status_code == 200
    data = response.json()
    assert data["project"]["id"] == project_id
    assert data["plans"] == []
    assert data["documents"] == []
    assert data["scripts"] == []
    assert data["storyboards"] == []
    assert data["assets"] == []
    assert data["narration_tracks"] == []


def test_document_editor_revision_quality_and_narration_flow(tmp_path):
    client = make_client(tmp_path / "documents.sqlite")
    project_id = create_project(client)

    from wanger_academy_engine.citation_repositories import CitationRepository
    from wanger_academy_engine.citation_services import CitationService
    from wanger_academy_engine.claim_repositories import ClaimRepository
    from wanger_academy_engine.repositories import ResearchSourceRepository

    service = CitationService(
        CitationRepository(tmp_path / "documents.sqlite"),
        ClaimRepository(tmp_path / "documents.sqlite"),
        ResearchSourceRepository(tmp_path / "documents.sqlite"),
    )
    document = service.create_document(
        __import__("uuid").UUID(project_id),
        "Bridge script",
        language="en",
    )
    section = service.add_section(
        document.document_id,
        "introduction",
        "Introduction",
        position=0,
        body="A bridge connects places and communities.",
    )

    loaded = client.get(f"/api/documents/{document.document_id}")
    assert loaded.status_code == 200
    assert loaded.json()["sections"][0]["id"] == str(section.section_id)

    updated = client.patch(
        f"/api/sections/{section.section_id}",
        headers={"origin": "http://testserver"},
        json={"body": "A bridge connects communities across physical barriers."},
    )
    assert updated.status_code == 200
    assert "physical barriers" in updated.json()["body"]

    revision = client.post(
        f"/api/documents/{document.document_id}/revisions",
        headers={"origin": "http://testserver"},
        json={"change_note": "Web editor revision"},
    )
    assert revision.status_code == 201
    revision_id = revision.json()["id"]

    quality = client.get(f"/api/revisions/{revision_id}/quality")
    assert quality.status_code == 200
    assert quality.json()["word_count"] > 0

    track = client.post(
        f"/api/projects/{project_id}/narration",
        headers={"origin": "http://testserver"},
        json={"revision_id": revision_id, "words_per_minute": 120},
    )
    assert track.status_code == 201
    narration = client.get(f"/api/narration/{track.json()['id']}")
    assert narration.status_code == 200
    assert narration.json()["segments"]


def test_project_status_and_workspace_settings_are_live(tmp_path):
    client = make_client(tmp_path / "settings.sqlite")
    project_id = create_project(client)

    changed = client.patch(
        f"/api/projects/{project_id}",
        headers={"origin": "http://testserver"},
        json={"status": "paused"},
    )
    assert changed.status_code == 200
    assert changed.json()["status"] == "paused"

    settings = client.get("/api/settings")
    assert settings.status_code == 200
    assert settings.json()["account"]["role"] == "owner"
    assert "encrypted_at_rest" in settings.json()["files"]
    assert "jobs" in settings.json()


def test_render_job_requires_manifest_inside_managed_storage(tmp_path):
    client = make_client(tmp_path / "render.sqlite")

    rejected = client.post(
        "/api/render/jobs",
        headers={"origin": "http://testserver"},
        json={"manifest_path": "../outside.json"},
    )
    assert rejected.status_code == 400

    client.app.state.file_store.put("renders/test.json", b'{"manifest_version":1}')
    queued = client.post(
        "/api/render/jobs",
        headers={"origin": "http://testserver"},
        json={
            "manifest_path": "renders/test.json",
            "idempotency_key": "test-render-job",
        },
    )
    assert queued.status_code == 202
    assert queued.json()["status"] == "queued"
    counts = client.get("/api/render/jobs")
    assert counts.status_code == 200
    assert counts.json()["counts"]["queued"] == 1
