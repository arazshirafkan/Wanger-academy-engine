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
        json={"email": "owner@example.test", "password": "correct horse battery staple"},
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
        json={"email": "owner@example.test", "password": "correct horse battery staple"},
    )
    assert first.status_code == 201
    assert first.json()["role"] == "owner"
    assert client.get("/api/auth/me").json()["email"] == "owner@example.test"
    second = client.post(
        "/api/auth/bootstrap",
        headers={"origin": "http://testserver"},
        json={"email": "attacker@example.test", "password": "correct horse battery staple"},
    )
    assert second.status_code == 409
    assert client.post(
        "/api/auth/logout", headers={"origin": "http://testserver"}
    ).status_code == 200
    assert client.get("/api/dashboard").status_code == 401


def test_viewer_role_cannot_mutate_projects(tmp_path):
    client = make_client(tmp_path / "roles.sqlite")
    store = client.app.state.identity_store
    viewer = store.create_account("viewer@example.test", "correct horse battery staple", role="editor")
    store.set_account_role(client.get("/api/auth/me").json()["user_id"], viewer["user_id"], "viewer")
    other = client.__class__(client.app)
    login = other.post(
        "/api/auth/login",
        headers={"origin": "http://testserver"},
        json={"email": "viewer@example.test", "password": "correct horse battery staple"},
    )
    assert login.status_code == 200
    denied = other.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": "Should not be created"},
    )
    assert denied.status_code == 403
    assert other.get("/api/dashboard").status_code == 200
