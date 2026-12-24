import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")


def make_client(database_path):
    from fastapi.testclient import TestClient

    from wanger_academy_engine.web import create_app

    client = TestClient(create_app(database_path))
    response = client.post(
        "/api/auth/bootstrap",
        headers={"origin": "http://testserver"},
        json={
            "email": "template-owner@example.test",
            "password": "correct horse battery staple",
        },
    )
    assert response.status_code == 201
    return client


def create_project(client, title="Template test project"):
    response = client.post(
        "/api/projects",
        headers={"origin": "http://testserver"},
        json={"title": title, "languages": ["en", "fa"]},
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_builtin_templates_apply_and_create_document_sections(tmp_path):
    client = make_client(tmp_path / "templates.sqlite")
    project_id = create_project(client)

    catalogue = client.get("/api/templates")
    assert catalogue.status_code == 200
    templates = catalogue.json()["templates"]
    architecture = next(
        item for item in templates if item["id"] == "architecture-documentary"
    )
    assert architecture["category"] == "architecture"
    assert len(architecture["document_sections"]) >= 6

    applied = client.post(
        f"/api/projects/{project_id}/template",
        headers={"origin": "http://testserver"},
        json={"template_id": "architecture-documentary"},
    )
    assert applied.status_code == 200
    config = applied.json()
    assert config["template"]["id"] == "architecture-documentary"
    assert config["channel_settings"]["platform"] == "youtube"
    assert all(state == "pending" for state in config["stage_states"].values())

    created = client.post(
        f"/api/projects/{project_id}/template/document",
        headers={"origin": "http://testserver"},
        json={"title": "Architecture documentary script", "language": "en"},
    )
    assert created.status_code == 201
    assert len(created.json()["sections"]) == len(architecture["document_sections"])
    assert created.json()["sections"][0]["position"] == 0


def test_project_channel_settings_and_workflow_transitions(tmp_path):
    client = make_client(tmp_path / "workflow.sqlite")
    project_id = create_project(client)
    headers = {"origin": "http://testserver"}

    applied = client.post(
        f"/api/projects/{project_id}/template",
        headers=headers,
        json={"template_id": "educational-explainer"},
    )
    assert applied.status_code == 200

    changed = client.patch(
        f"/api/projects/{project_id}/channel-settings",
        headers=headers,
        json={"settings": {"channel_name": "Wanger Academy", "target_minutes": 14}},
    )
    assert changed.status_code == 200
    assert changed.json()["channel_settings"]["target_minutes"] == 14
    assert changed.json()["channel_settings"]["channel_name"] == "Wanger Academy"

    blocked_order = client.patch(
        f"/api/projects/{project_id}/workflow/script",
        headers=headers,
        json={"status": "complete"},
    )
    assert blocked_order.status_code == 409

    first = client.patch(
        f"/api/projects/{project_id}/workflow/objectives",
        headers=headers,
        json={"status": "complete"},
    )
    assert first.status_code == 200
    second = client.patch(
        f"/api/projects/{project_id}/workflow/research",
        headers=headers,
        json={"status": "in_progress"},
    )
    assert second.status_code == 200
    assert second.json()["stage_states"]["research"] == "in_progress"


def test_workspace_custom_templates_are_isolated_and_validated(tmp_path):
    from wanger_academy_engine.templates import TemplateError, TemplateStore

    store = TemplateStore(tmp_path / "catalogue.sqlite")
    payload = {
        "name": "My field guide",
        "category": "civil",
        "description": "A custom field guide.",
        "document_sections": ["Site", "Methods", "Findings"],
        "workflow_stages": [
            {"key": "site", "title": "Site review"},
            {"key": "methods", "title": "Methods"},
        ],
        "channel_defaults": {"platform": "youtube", "target_minutes": 9},
    }
    created = store.create_template("workspace-a", payload)
    assert created["builtin"] is False
    assert created["id"].startswith("custom-")
    assert len(store.list_templates("workspace-a")) == 4
    assert len(store.list_templates("workspace-b")) == 3
    with pytest.raises(TemplateError, match="not found"):
        store.get_template("workspace-b", created["id"])

    invalid = {**payload, "workflow_stages": [{"key": "bad key", "title": "Bad"}]}
    with pytest.raises(TemplateError, match="between 2 and 20"):
        store.create_template("workspace-a", invalid)


def test_template_workflow_rejects_out_of_order_completion_and_bad_channel_values(
    tmp_path,
):
    from wanger_academy_engine.templates import TemplateError, TemplateStore

    store = TemplateStore(tmp_path / "rules.sqlite")
    store.apply_template("workspace-a", "project-a", "civil-engineering-documentary")
    with pytest.raises(TemplateError, match="earlier workflow stages"):
        store.transition_stage("workspace-a", "project-a", "script", "complete")
    with pytest.raises(TemplateError, match="target_minutes"):
        store.update_channel(
            "workspace-a", "project-a", {"target_minutes": 500}
        )
    with pytest.raises(TemplateError, match="not found"):
        store.project_config("workspace-b", "project-a")
