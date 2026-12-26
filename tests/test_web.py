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


def test_project_lifecycle_and_dashboard(tmp_path):
    client = make_client(tmp_path / "web.sqlite")
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/dashboard").json()["active_projects"] == 0
    created = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "Bridge documentary", "languages": ["en", "fa"]},
    )
    assert created.status_code == 201
    project_id = created.json()["id"]
    assert client.get("/api/projects").json()[0]["id"] == project_id
    archived = client.post(
        f"/api/projects/{project_id}/archive",
        headers={"origin": "http://testserver"},
    )
    assert archived.status_code == 200
    assert archived.json()["archived"] is True
    restored = client.post(
        f"/api/projects/{project_id}/restore",
        headers={"origin": "http://testserver"},
    )
    assert restored.status_code == 200
    assert restored.json()["archived"] is False


def test_mutations_reject_cross_origin_and_missing_origin(tmp_path):
    client = make_client(tmp_path / "web.sqlite")
    assert client.post("/api/projects", json={"title": "Denied"}).status_code == 403
    response = client.post(
        "/api/projects",
        headers={"origin": "https://attacker.example"},
        json={"title": "Denied"},
    )
    assert response.status_code == 403


def test_invalid_and_missing_project(tmp_path):
    client = make_client(tmp_path / "web.sqlite")
    invalid = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": " "},
    )
    assert invalid.status_code == 422
    missing = client.get("/api/projects/00000000-0000-0000-0000-000000000000")
    assert missing.status_code == 404


def test_workflow_tasks_are_exposed_through_domain_service(tmp_path):
    client = make_client(tmp_path / "workflow.sqlite")
    created = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "Workflow project"},
    )
    project_id = created.json()["id"]
    task = client.post(
        f"/api/projects/{project_id}/tasks",
        headers={"origin": "http://testserver"},
        json={
            "stage_type": "research",
            "title": "Review sources",
            "priority": "high",
        },
    )
    assert task.status_code == 201
    task_id = task.json()["id"]
    changed = client.patch(
        f"/api/tasks/{task_id}",
        headers={"origin": "http://testserver"},
        json={"status": "in_progress", "note": "Started from web UI"},
    )
    assert changed.status_code == 200
    workflow = client.get(f"/api/projects/{project_id}/workflow").json()
    assert workflow["tasks"][0]["status"] == "in_progress"
    assert workflow["progress"]["total_tasks"] == 1


def test_api_requires_login_and_bootstrap_is_one_time(tmp_path):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from wanger_academy_engine.web import create_app

    client = TestClient(create_app(tmp_path / "auth.sqlite"))
    assert client.get("/api/dashboard").status_code == 401
    first = client.post(
        "/api/auth/bootstrap",
        headers={"origin": "http://testserver"},
        json={
            "email": "owner@example.test",
            "password": "correct horse battery staple",
        },
    )
    assert first.status_code == 201
    assert first.json()["role"] == "owner"
    assert client.get("/api/auth/me").json()["email"] == "owner@example.test"
    second = client.post(
        "/api/auth/bootstrap",
        headers={"origin": "http://testserver"},
        json={
            "email": "attacker@example.test",
            "password": "correct horse battery staple",
        },
    )
    assert second.status_code == 409
    assert (
        client.post(
            "/api/auth/logout", headers={"origin": "http://testserver"}
        ).status_code
        == 200
    )
    assert client.get("/api/dashboard").status_code == 401


def test_viewer_role_cannot_mutate_projects(tmp_path):
    client = make_client(tmp_path / "roles.sqlite")
    store = client.app.state.identity_store
    viewer = store.create_account(
        "viewer@example.test", "correct horse battery staple", role="editor"
    )
    client.app.state.team_store.ensure_personal_workspaces([viewer], [])
    owner_id = client.get("/api/auth/me").json()["user_id"]
    store.set_account_role(owner_id, viewer["user_id"], "viewer")
    other = client.__class__(client.app)
    login = other.post(
        "/api/auth/login",
        headers={"origin": "http://testserver"},
        json={
            "email": "viewer@example.test",
            "password": "correct horse battery staple",
        },
    )
    assert login.status_code == 200
    denied = other.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "Should not be created"},
    )
    assert denied.status_code == 403
    assert other.get("/api/dashboard").status_code == 200
    signed_out = other.post("/api/auth/logout", headers={"origin": "http://testserver"})
    assert signed_out.status_code == 200


def test_remote_server_binding_is_disabled_without_explicit_https(monkeypatch):
    pytest.importorskip("fastapi")
    from wanger_academy_engine.web import run_web_server

    monkeypatch.delenv("WANGER_ALLOW_REMOTE", raising=False)
    monkeypatch.delenv("WANGER_PUBLIC_ORIGIN", raising=False)
    with pytest.raises(ValueError, match="WANGER_ALLOW_REMOTE"):
        run_web_server(host="0.0.0.0", port=8765)


def test_https_public_origin_marks_session_cookie_secure(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from wanger_academy_engine.web import create_app

    monkeypatch.setenv("WANGER_PUBLIC_ORIGIN", "https://academy.example")
    monkeypatch.setenv("WANGER_SETUP_CODE", "first-run-code")
    client = TestClient(
        create_app(tmp_path / "hosted.sqlite"),
        base_url="https://academy.example",
    )
    response = client.post(
        "/api/auth/bootstrap",
        headers={"origin": "https://academy.example"},
        json={
            "email": "owner@example.test",
            "password": "correct horse battery staple",
            "setup_code": "first-run-code",
        },
    )
    assert response.status_code == 201
    assert "secure" in response.headers["set-cookie"].lower()
    assert client.get("/api/dashboard").status_code == 200


def test_authenticated_file_storage_api_round_trip(tmp_path):
    client = make_client(tmp_path / "files.sqlite")
    project = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "File storage project"},
    )
    project_id = project.json()["id"]
    path = f"/api/files/projects/{project_id}/brief.txt"
    uploaded = client.put(
        path,
        headers={"origin": "http://testserver"},
        content=b"private project brief",
    )
    assert uploaded.status_code == 200
    assert uploaded.json()["sha256"]
    downloaded = client.get(path)
    assert downloaded.content == b"private project brief"
    deleted = client.delete(path, headers={"origin": "http://testserver"})
    assert deleted.status_code == 200
    assert client.get(path).status_code == 404


def test_web_file_storage_can_encrypt_files_at_rest(tmp_path, monkeypatch):
    cryptography = pytest.importorskip("cryptography.fernet")
    key = cryptography.Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("WANGER_FILE_ENCRYPTION_KEY", key)
    client = make_client(tmp_path / "encrypted-files.sqlite")
    response = client.put(
        "/api/files/private.txt",
        headers={"origin": "http://testserver"},
        content=b"confidential",
    )
    assert response.status_code == 200
    stored = client.app.state.file_store.root / "private.txt"
    assert stored.read_bytes() != b"confidential"
    assert client.get("/api/files/private.txt").content == b"confidential"


def test_owner_can_configure_provider_usage_limits(tmp_path):
    client = make_client(tmp_path / "usage.sqlite")
    response = client.put(
        "/api/admin/usage/openai-compatible",
        headers={"origin": "http://testserver"},
        json={
            "monthly_requests": 20,
            "monthly_input_tokens": 40000,
            "monthly_output_tokens": 20000,
            "monthly_cost_usd": 3.5,
            "input_price_per_million": 2.0,
            "output_price_per_million": 8.0,
        },
    )
    assert response.status_code == 200
    assert response.json()["limits"]["monthly_requests"] == 20
    current = client.get("/api/admin/usage/openai-compatible")
    assert current.json()["limits"]["monthly_cost_usd"] == 3.5


def test_web_visual_graphic_generation_registers_pending_rights(tmp_path):
    client = make_client(tmp_path / "visual-web.sqlite")
    project = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "Visual project"},
    ).json()
    response = client.post(
        f"/api/projects/{project['id']}/visuals/generate-graphic",
        headers={"origin": "http://testserver"},
        json={
            "graphic_type": "diagram",
            "title": "Bridge load path",
            "nodes": ["Deck", "Girders", "Piers"],
            "connections": [[0, 1], [1, 2]],
            "style_id": "technical",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["rights_status"] == "pending"
    assets = client.get(f"/api/projects/{project['id']}/workspace").json()["assets"]
    assert any(item["id"] == response.json()["id"] for item in assets)


def test_web_visual_graphic_generation_validates_payload(tmp_path):
    client = make_client(tmp_path / "visual-invalid.sqlite")
    project = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "Visual project"},
    ).json()
    response = client.post(
        f"/api/projects/{project['id']}/visuals/generate-graphic",
        headers={"origin": "http://testserver"},
        json={
            "graphic_type": "diagram",
            "title": "Invalid",
            "nodes": [],
            "connections": [],
        },
    )
    assert response.status_code == 422


def test_web_visual_image_generation_reports_unconfigured_provider(
    tmp_path, monkeypatch
):
    client = make_client(tmp_path / "visual-image.sqlite")
    project = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "Visual project"},
    ).json()
    monkeypatch.delenv("WANGER_COMFYUI_WORKFLOW", raising=False)
    response = client.post(
        f"/api/projects/{project['id']}/visuals/generate-image",
        headers={"origin": "http://testserver"},
        json={
            "title": "Bridge concept",
            "category": "architecture",
            "subject": "Pedestrian bridge",
            "context": "Urban river crossing",
        },
    )
    assert response.status_code == 503


def test_web_visual_image_generation_uses_local_provider_and_persists_metadata(
    tmp_path, monkeypatch
):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from wanger_academy_engine import web

    class FakeProvider:
        def generate(self, prompt):
            assert prompt.category == "architecture"
            assert "Pedestrian bridge" in prompt.prompt
            return b"\x89PNG\r\n\x1a\nfixture-image"

    monkeypatch.setattr(web, "ComfyUIProvider", FakeProvider)
    client = make_client(tmp_path / "visual-image-success.sqlite")
    project = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "Visual project"},
    ).json()
    response = client.post(
        f"/api/projects/{project['id']}/visuals/generate-image",
        headers={"origin": "http://testserver"},
        json={
            "title": "Bridge concept",
            "category": "architecture",
            "subject": "Pedestrian bridge",
            "context": "Urban river crossing",
            "creator": "Fixture checkpoint",
            "rights_holder": "Wanger Academy",
            "license_name": "Review required",
            "source_uri": "https://example.test/model",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["rights_status"] == "pending"
    assets = client.get(f"/api/projects/{project['id']}/workspace").json()["assets"]
    registered = next(item for item in assets if item["id"] == response.json()["id"])
    assert registered["creator"] == "Fixture checkpoint"
    assert registered["rights_holder"] == "Wanger Academy"
    assert registered["license_name"] == "Review required"
    preview = client.get(f"/api/assets/{response.json()['id']}/content")
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("image/png")
    assert preview.content.startswith(b"\x89PNG\r\n\x1a\n")


def test_web_visual_svg_preview_is_served_from_managed_storage(tmp_path):
    client = make_client(tmp_path / "visual-svg-preview.sqlite")
    project = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "Visual project"},
    ).json()
    response = client.post(
        f"/api/projects/{project['id']}/visuals/generate-graphic",
        headers={"origin": "http://testserver"},
        json={
            "graphic_type": "infographic",
            "title": "Bridge facts",
            "facts": [["Span", "120 m"], ["Material", "Concrete"]],
        },
    )
    assert response.status_code == 201, response.text
    preview = client.get(f"/api/assets/{response.json()['id']}/content")
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("image/svg+xml")
    assert b"Bridge facts" in preview.content


def test_project_ai_workspace_api_uses_offline_default_and_explicit_memory(tmp_path):
    client = make_client(tmp_path / "ai-web.sqlite")
    created = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "AI review project"},
    )
    assert created.status_code == 201
    project_id = created.json()["id"]
    base = f"/api/projects/{project_id}/ai"
    status = client.get(base)
    assert status.status_code == 200
    assert status.json()["settings"]["provider_id"] == "local_rules"

    memory = client.post(
        base + "/memory",
        headers={"origin": "http://testserver"},
        json={"content": "Use SI units", "category": "preference"},
    )
    assert memory.status_code == 201
    result = client.post(
        base + "/analyze",
        headers={"origin": "http://testserver"},
        json={
            "mode": "quality",
            "text": "Concrete reached 35 MPa.",
            "include_memory": True,
        },
    )
    assert result.status_code == 200
    assert result.json()["advisory"] is True
    assert "explicitly saved project memory" in result.json()["analysis"]

    deleted = client.delete(
        base + "/memory/" + memory.json()["memory_id"],
        headers={"origin": "http://testserver"},
    )
    assert deleted.status_code == 200
    assert client.get(base).json()["memory"] == []


def test_project_ai_routes_require_authentication(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from wanger_academy_engine.web import create_app

    client = TestClient(create_app(tmp_path / "ai-auth.sqlite"))
    assert (
        client.get("/api/projects/00000000-0000-0000-0000-000000000000/ai").status_code
        == 401
    )


def test_distribution_api_manages_channels_versions_and_exports(tmp_path):
    client = make_client(tmp_path / "distribution-web.sqlite")
    headers = {"origin": "http://testserver"}
    project = client.post(
        "/api/projects", headers=headers, json={"title": "Multi-platform project"}
    ).json()
    project_id = project["id"]
    base = f"/api/projects/{project_id}/distribution"
    assert client.get(base).status_code == 200
    channel = client.post(
        base + "/channels",
        headers=headers,
        json={"platform": "youtube", "name": "Wanger Academy EN"},
    )
    assert channel.status_code == 201
    version = client.post(
        base + "/versions",
        headers=headers,
        json={
            "channel_id": channel.json()["channel_id"],
            "content_key": "episode-1",
            "title": "Bridge documentary",
            "body": "# Bridge\n\nReviewed content.",
            "description": "A documentary about bridges.",
            "metadata": {"language": "en"},
        },
    )
    assert version.status_code == 201
    exported = client.get(
        base + "/versions/" + version.json()["version_id"] + "/export"
    )
    assert exported.status_code == 200
    assert exported.headers["content-type"] == "application/zip"
    assert exported.content.startswith(b"PK")
    assert (
        client.get(
            "/api/projects/00000000-0000-0000-0000-000000000000/distribution"
        ).status_code
        == 404
    )


def test_distribution_api_requires_authentication_and_rejects_bad_credentials(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from wanger_academy_engine.web import create_app

    client = TestClient(create_app(tmp_path / "distribution-auth.sqlite"))
    assert (
        client.get(
            "/api/projects/00000000-0000-0000-0000-000000000000/distribution"
        ).status_code
        == 401
    )
    owner = make_client(tmp_path / "distribution-authenticated.sqlite")
    project = owner.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "Distribution auth"},
    ).json()
    response = owner.post(
        f"/api/projects/{project['id']}/distribution/channels",
        headers={"origin": "http://testserver"},
        json={
            "platform": "website",
            "name": "Unsafe website",
            "settings": {"api_key": "never persist this"},
        },
    )
    assert response.status_code == 422


def test_workspace_plan_economy_api_and_project_quota(tmp_path):
    client = make_client(tmp_path / "economy-web.sqlite")
    status = client.get("/api/economy")
    assert status.status_code == 200
    assert status.json()["plan_id"] == "free"
    plans = client.get("/api/economy/plans").json()["plans"]
    assert {item["plan_id"] for item in plans} == {
        "free",
        "student",
        "professional",
        "studio",
        "enterprise",
    }

    for index in range(3):
        created = client.post(
            "/api/projects",
            headers={"origin": "http://testserver"},
            json={"title": f"Free tier project {index + 1}"},
        )
        assert created.status_code == 201

    denied = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "Over quota"},
    )
    assert denied.status_code == 429

    requested = client.post(
        "/api/economy/plan-requests",
        headers={"origin": "http://testserver"},
        json={"plan_id": "professional"},
    )
    assert requested.status_code == 201
    assert requested.json()["status"] == "pending"
    assert client.get("/api/economy").json()["plan_id"] == "free"
    report = client.get("/api/economy/financial-report")
    assert report.status_code == 200
    assert report.json()["currency"] == "USD"


def test_free_plan_enforces_workspace_member_quota(tmp_path):
    client = make_client(tmp_path / "economy-members.sqlite")
    headers = {"origin": "http://testserver"}
    for email in ("member-two@example.test", "member-three@example.test"):
        invitation = client.post(
            "/api/team/invitations",
            headers=headers,
            json={"email": email, "role": "editor"},
        )
        assert invitation.status_code == 201
    denied = client.post(
        "/api/team/invitations",
        headers=headers,
        json={"email": "member-four@example.test", "role": "editor"},
    )
    assert denied.status_code == 429
