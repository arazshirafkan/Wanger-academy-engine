import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")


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
    assert data["managed_documents"] == []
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
    # A generic document is not a script draft. The API must preserve the
    # domain rule instead of manufacturing a narration track.
    assert track.status_code == 409


def test_project_status_and_workspace_settings_are_live(tmp_path):
    client = make_client(tmp_path / "settings.sqlite")
    project_id = create_project(client)

    changed = client.patch(
        f"/api/projects/{project_id}",
        headers={"origin": "http://testserver"},
        json={"status": "on_hold"},
    )
    assert changed.status_code == 200
    assert changed.json()["status"] == "on_hold"

    settings = client.get("/api/settings")
    assert settings.status_code == 200
    assert settings.json()["account"]["role"] == "owner"
    assert "encrypted_at_rest" in settings.json()["files"]
    assert "jobs" in settings.json()


def test_render_job_requires_manifest_inside_managed_storage(tmp_path):
    client = make_client(tmp_path / "render.sqlite")
    project_id = create_project(client)

    rejected = client.post(
        "/api/render/jobs",
        headers={"origin": "http://testserver"},
        json={"manifest_path": "../outside.json"},
    )
    assert rejected.status_code == 400

    client.app.state.file_store.put(
        ".render-manifests/test.json",
        (
            '{"manifest_version":1,"project_id":"'
            + project_id
            + '","duration_ms":1000}'
        ).encode(),
    )
    queued = client.post(
        "/api/render/jobs",
        headers={"origin": "http://testserver"},
        json={
            "manifest_path": ".render-manifests/test.json",
            "idempotency_key": "test-render-job",
        },
    )
    assert queued.status_code == 202
    assert queued.json()["status"] == "queued"
    counts = client.get("/api/render/jobs")
    assert counts.status_code == 200
    assert counts.json()["counts"]["queued"] == 1
    assert counts.json()["jobs"][0]["status"] == "queued"
    assert counts.json()["jobs"][0]["last_error"] is None
    repeated = client.post(
        "/api/render/jobs",
        headers={"origin": "http://testserver"},
        json={
            "manifest_path": ".render-manifests/test.json",
            "idempotency_key": "test-render-job",
        },
    )
    assert repeated.status_code == 202
    economy = client.get("/api/economy").json()
    assert economy["usage"]["render_seconds_used"] == 1


def test_render_job_enforces_monthly_render_quota(tmp_path):
    client = make_client(tmp_path / "render-quota.sqlite")
    project_id = create_project(client)
    client.app.state.file_store.put(
        ".render-manifests/over-quota.json",
        (
            '{"manifest_version":1,"project_id":"'
            + project_id
            + '","duration_ms":3600001}'
        ).encode(),
    )
    denied = client.post(
        "/api/render/jobs",
        headers={"origin": "http://testserver"},
        json={"manifest_path": ".render-manifests/over-quota.json"},
    )
    assert denied.status_code == 429
    assert client.get("/api/economy").json()["usage"]["render_seconds_used"] == 0


def test_media_asset_registration_and_rights_review(tmp_path):
    client = make_client(tmp_path / "assets.sqlite")
    project_id = create_project(client)

    created = client.post(
        f"/api/projects/{project_id}/assets",
        headers={"origin": "http://testserver"},
        json={
            "title": "Bridge reference image",
            "asset_type": "image",
            "source_uri": "https://example.test/bridge.jpg",
            "creator": "Example creator",
            "rights_holder": "Example rights holder",
        },
    )
    assert created.status_code == 201
    asset_id = created.json()["id"]

    changed = client.patch(
        f"/api/assets/{asset_id}/rights",
        headers={"origin": "http://testserver"},
        json={"status": "cleared", "note": "Permission confirmed by operator"},
    )
    assert changed.status_code == 200
    assert changed.json()["rights_status"] == "cleared"

    workspace = client.get(f"/api/projects/{project_id}/workspace").json()
    assert workspace["assets"][0]["id"] == asset_id


def test_uploaded_managed_file_can_become_a_render_asset(tmp_path):
    client = make_client(tmp_path / "managed-media.sqlite")
    project_id = create_project(client)

    uploaded = client.put(
        f"/api/files/projects/{project_id}/media/narration.mp3",
        headers={"origin": "http://testserver"},
        content=b"fake audio bytes for isolated integration coverage",
    )
    assert uploaded.status_code == 200
    assert uploaded.json()["sha256"]

    asset = client.post(
        f"/api/projects/{project_id}/assets",
        headers={"origin": "http://testserver"},
        json={
            "title": "Narration recording",
            "asset_type": "audio",
            "storage_path": f"projects/{project_id}/media/narration.mp3",
            "rights_holder": "Workspace owner",
        },
    )
    assert asset.status_code == 201
    assert asset.json()["sha256"] == uploaded.json()["sha256"]


def test_render_preview_is_confined_to_managed_mp4_files(tmp_path):
    client = make_client(tmp_path / "preview.sqlite")
    project_id = create_project(client)
    path = f"projects/{project_id}/renders/preview.mp4"
    client.app.state.file_store.put(path, b"fake mp4 bytes")

    preview = client.get("/api/render/preview/" + path)
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "video/mp4"
    assert preview.content == b"fake mp4 bytes"

    rejected = client.get("/api/render/preview/../outside.mp4")
    assert rejected.status_code in {400, 404}


def test_render_quality_inspection_is_managed_and_reports_probe_limitations(
    tmp_path, monkeypatch
):
    client = make_client(tmp_path / "quality.sqlite")
    project_id = create_project(client)
    monkeypatch.setattr("wanger_academy_engine.web.shutil.which", lambda _: None)
    path = f"projects/{project_id}/renders/quality.mp4"
    client.app.state.file_store.put(path, b"\x00\x00\x00\x18ftypisomfake-mp4")

    result = client.get("/api/render/quality/" + path)
    assert result.status_code == 200
    report = result.json()
    assert report["probe_available"] is False
    assert report["size_bytes"] > 0
    signature = next(
        item for item in report["checks"] if item["code"] == "mp4_signature"
    )
    assert signature["passed"] is True
    assert "Install FFprobe" in report["limitations"][0]

    rejected = client.get("/api/render/quality/../outside.mp4")
    assert rejected.status_code in {400, 404}


def test_motion_timeline_listing_is_project_scoped(tmp_path):
    client = make_client(tmp_path / "timeline-list.sqlite")
    project_id = create_project(client)
    result = client.get(f"/api/projects/{project_id}/motion-timelines")
    assert result.status_code == 200
    assert result.json() == {"timelines": []}


def test_team_workspaces_invites_roles_approvals_and_project_isolation(tmp_path):
    from fastapi.testclient import TestClient

    client = make_client(tmp_path / "team-workspaces.sqlite")
    workspace = client.get("/api/team/workspaces").json()["workspaces"][0]
    workspace_id = workspace["workspace_id"]
    project_id = create_project(client)

    invitation = client.post(
        "/api/team/invitations",
        headers={"origin": "http://testserver"},
        json={"email": "reviewer@example.test", "role": "reviewer"},
    )
    assert invitation.status_code == 201
    token = invitation.json()["token"]

    reviewer = TestClient(client.app)
    accepted = reviewer.post(
        f"/api/team/invitations/{token}/accept",
        headers={"origin": "http://testserver"},
        json={
            "token": token,
            "email": "reviewer@example.test",
            "password": "reviewer password with enough length",
        },
    )
    assert accepted.status_code == 200
    assert accepted.json()["workspace_id"] == workspace_id
    team_headers = {"x-wanger-workspace": workspace_id}

    visible = reviewer.get("/api/projects", headers=team_headers)
    assert visible.status_code == 200
    assert [item["id"] for item in visible.json()] == [project_id]

    denied_write = reviewer.post(
        "/api/projects",
        headers={"origin": "http://testserver", **team_headers},
        json={"title": "Reviewer must not edit"},
    )
    assert denied_write.status_code == 403

    approval = reviewer.post(
        f"/api/projects/{project_id}/approvals",
        headers={"origin": "http://testserver", **team_headers},
        json={
            "stage_type": "writing",
            "decision": "approved",
            "note": "Editorial review complete",
        },
    )
    assert approval.status_code == 201
    assert approval.json()["decision"] == "approved"

    activity = reviewer.get("/api/team/activity", headers=team_headers)
    assert activity.status_code == 200
    assert any(
        event["event_type"] == "stage_approved" for event in activity.json()["events"]
    )

    other_workspace = client.post(
        "/api/team/workspaces",
        headers={"origin": "http://testserver", **team_headers},
        json={"name": "Private production team"},
    )
    assert other_workspace.status_code == 201
    other_id = other_workspace.json()["workspace_id"]
    other_project = client.post(
        "/api/projects",
        headers={"origin": "http://testserver", "x-wanger-workspace": other_id},
        json={"title": "Private workspace project"},
    )
    assert other_project.status_code == 201

    hidden = reviewer.get(
        f"/api/projects/{other_project.json()['id']}", headers=team_headers
    )
    assert hidden.status_code == 404
    denied_workspace = reviewer.get(
        "/api/projects", headers={"x-wanger-workspace": other_id}
    )
    assert denied_workspace.status_code == 403


def test_team_viewer_cannot_mutate_workspace_or_project_data(tmp_path):
    from fastapi.testclient import TestClient

    owner = make_client(tmp_path / "team-viewer.sqlite")
    workspace = owner.get("/api/team/workspaces").json()["workspaces"][0]
    workspace_id = workspace["workspace_id"]
    project_id = create_project(owner)
    invitation = owner.post(
        "/api/team/invitations",
        headers={"origin": "http://testserver"},
        json={"email": "viewer@example.test", "role": "viewer"},
    ).json()
    viewer = TestClient(owner.app)
    accepted = viewer.post(
        f"/api/team/invitations/{invitation['token']}/accept",
        headers={"origin": "http://testserver"},
        json={
            "token": invitation["token"],
            "email": "viewer@example.test",
            "password": "viewer password with enough length",
        },
    )
    assert accepted.status_code == 200
    headers = {"x-wanger-workspace": workspace_id}
    denied = viewer.post(
        f"/api/projects/{project_id}/approvals",
        headers={"origin": "http://testserver", **headers},
        json={"stage_type": "review", "decision": "approved"},
    )
    assert denied.status_code == 403


def test_editor_can_resolve_script_collaboration_comments(tmp_path):
    from fastapi.testclient import TestClient

    owner = make_client(tmp_path / "team-editor-comments.sqlite")
    workspace_id = owner.get("/api/team/workspaces").json()["workspaces"][0][
        "workspace_id"
    ]
    project_id = create_project(owner)
    owner_id = owner.get("/api/auth/me").json()["user_id"]
    comment = owner.app.state.team_store.add_script_comment(
        workspace_id,
        project_id,
        "script-reference",
        None,
        owner_id,
        "Please clarify the source for this claim.",
    )

    invitation = owner.post(
        "/api/team/invitations",
        headers={"origin": "http://testserver"},
        json={"email": "editor@example.test", "role": "editor"},
    ).json()
    editor = TestClient(owner.app)
    accepted = editor.post(
        f"/api/team/invitations/{invitation['token']}/accept",
        headers={"origin": "http://testserver"},
        json={
            "token": invitation["token"],
            "email": "editor@example.test",
            "password": "editor password with enough length",
        },
    )
    assert accepted.status_code == 200
    resolved = editor.post(
        f"/api/team/comments/{comment['comment_id']}/resolve",
        headers={
            "origin": "http://testserver",
            "x-wanger-workspace": workspace_id,
        },
    )
    assert resolved.status_code == 204
