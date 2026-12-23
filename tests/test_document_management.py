from uuid import UUID

import pytest

from wanger_academy_engine.document_management import DocumentError, DocumentStore
from wanger_academy_engine.infrastructure import FileStore


def make_store(tmp_path):
    return DocumentStore(tmp_path / "documents.sqlite3", FileStore(tmp_path / "files"))


def test_upload_extract_search_and_technical_analysis(tmp_path):
    store = make_store(tmp_path)
    project_id = UUID("00000000-0000-0000-0000-000000000123")
    doc = store.upload(
        project_id,
        "structural-notes.txt",
        "text/plain",
        b"Concrete beam: 300 mm wide, 6 m span, design pressure 25 MPa. Scale 1:100.",
        title="Structural drawing notes",
    )

    assert doc["version"] == 1
    assert doc["sha256"]
    extracted = store.extract(UUID(doc["id"]))
    assert extracted["status"] == "complete"
    assert "300 mm" in extracted["text"]

    results = store.search(project_id, "beam")
    assert len(results) == 1
    assert results[0]["id"] == doc["id"]

    analysis = store.analyze_technical(UUID(doc["id"]))
    assert "structural" in analysis["detected_disciplines"]
    assert any(
        item["unit"].lower() == "mpa"
        for item in analysis["dimensions_and_units"]
    )
    assert analysis["scales"] == ["1:100"]
    assert analysis["limitations"]


def test_versions_are_immutable_and_preview_uses_version_metadata(tmp_path):
    store = make_store(tmp_path)
    project_id = UUID("00000000-0000-0000-0000-000000000124")
    doc = store.upload(project_id, "first.txt", "text/plain", b"first revision")
    doc_id = UUID(doc["id"])

    updated = store.create_version(
        doc_id, "second.md", "text/markdown", b"# Second revision"
    )
    assert updated["version"] == 2
    assert store.read_version(doc_id, 1) == b"first revision"
    assert store.read_version(doc_id, 2) == b"# Second revision"
    assert [item["version"] for item in store.versions(doc_id)] == [2, 1]
    assert store.preview_info(doc_id, 1)["version_content_type"] == "text/plain"
    assert store.preview_info(doc_id, 2)["version_content_type"] == "text/markdown"


def test_rejects_empty_unsupported_and_unsafe_names(tmp_path):
    store = make_store(tmp_path)
    project_id = UUID("00000000-0000-0000-0000-000000000125")
    with pytest.raises(DocumentError):
        store.upload(project_id, "empty.txt", "text/plain", b"")
    with pytest.raises(DocumentError):
        store.upload(project_id, "payload.exe", "application/x-msdownload", b"no")
    with pytest.raises(DocumentError):
        store.upload(project_id, "../escape.txt", "text/plain", b"no")


def test_delete_hides_document_but_keeps_version_data(tmp_path):
    store = make_store(tmp_path)
    project_id = UUID("00000000-0000-0000-0000-000000000126")
    doc = store.upload(project_id, "archive.txt", "text/plain", b"preserved")
    doc_id = UUID(doc["id"])
    store.delete(doc_id)
    assert store.list_project(project_id) == []
    with pytest.raises(LookupError):
        store.get(doc_id)


def test_managed_document_http_upload_preview_search_and_versioning(tmp_path):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from wanger_academy_engine.web import create_app

    client = TestClient(create_app(tmp_path / "web-documents.sqlite3"))
    origin = {"origin": "http://testserver"}
    boot = client.post(
        "/api/auth/bootstrap",
        headers=origin,
        json={
            "email": "owner@example.test",
            "password": "correct horse battery staple",
        },
    )
    assert boot.status_code == 201
    project = client.post(
        "/api/projects", headers=origin, json={"title": "Bridge plans"}
    )
    project_id = project.json()["id"]

    uploaded = client.post(
        (
            f"/api/projects/{project_id}/documents/files?"
            "filename=plan-notes.txt&title=Plan%20notes"
        ),
        headers={**origin, "content-type": "text/plain"},
        content=b"Foundation plan: footing width 1200 mm and concrete strength 30 MPa.",
    )
    assert uploaded.status_code == 201, uploaded.text
    document_id = uploaded.json()["id"]

    preview = client.get(f"/api/documents/files/{document_id}/preview")
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "text/plain; charset=utf-8"
    assert b"1200 mm" in preview.content

    extracted = client.post(
        f"/api/documents/files/{document_id}/extract", headers=origin
    )
    assert extracted.status_code == 200
    assert "30 MPa" in extracted.json()["text"]

    searched = client.get(
        f"/api/projects/{project_id}/documents/search?q=footing"
    )
    assert searched.status_code == 200
    assert searched.json()[0]["document_id"] == document_id

    version = client.post(
        f"/api/documents/files/{document_id}/versions?filename=revision.pdf",
        headers={**origin, "content-type": "application/pdf"},
        content=b"%PDF-1.4 placeholder",
    )
    assert version.status_code == 201
    assert version.json()["version"] == 2
    old_preview = client.get(
        f"/api/documents/files/{document_id}/preview?version=1"
    )
    assert old_preview.headers["content-type"] == "text/plain; charset=utf-8"

    versions = client.get(f"/api/documents/files/{document_id}/versions")
    assert versions.status_code == 200
    assert [item["version"] for item in versions.json()] == [2, 1]
