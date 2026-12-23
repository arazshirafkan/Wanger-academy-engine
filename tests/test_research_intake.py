"""Tests for DOI, URL-reference, and local PDF research intake."""

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from wanger_academy_engine.cli import main
from wanger_academy_engine.models import ResearchSource, SourceType
from wanger_academy_engine.repositories import ResearchSourceRepository
from wanger_academy_engine.research_intake_models import (
    ExtractionStatus,
    ResearchIntakeKind,
    ResearchReviewStatus,
)
from wanger_academy_engine.research_intake_repositories import ResearchIntakeRepository
from wanger_academy_engine.research_intake_services import (
    MetadataNotFoundError,
    MetadataProviderError,
    PDFIntakeError,
    ResearchIntakeService,
    normalize_reference_url,
)
from wanger_academy_engine.storage import SCHEMA_VERSION, initialize_database


def make_service(path: Path, *, http_get=None):
    return ResearchIntakeService(
        ResearchSourceRepository(path),
        ResearchIntakeRepository(path),
        path,
        http_get=http_get,
    )


def test_schema_v9_migrates_to_v12_without_losing_catalogue_data(tmp_path):
    path = tmp_path / "legacy-v9.sqlite3"
    sources = ResearchSourceRepository(path)
    source = ResearchSource(title="Existing source", source_type=SourceType.BOOK)
    sources.save_source(source)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE research_intakes")
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        connection.execute("DROP TABLE IF EXISTS workflow_events")
        connection.execute("DROP TABLE IF EXISTS workflow_blockers")
        connection.execute("DROP TABLE IF EXISTS workflow_task_dependencies")
        connection.execute("DROP TABLE IF EXISTS workflow_tasks")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
                for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")

        connection.execute("PRAGMA user_version = 9")

    initialize_database(path)

    with sqlite3.connect(path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        intake_table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name='research_intakes'"
        ).fetchone()
        stored_source = connection.execute(
            "SELECT title FROM research_sources WHERE source_id = ?",
            (str(source.source_id),),
        ).fetchone()
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    assert version == SCHEMA_VERSION == 19
    assert intake_table == ("research_intakes",)
    assert stored_source == ("Existing source",)
    assert violations == []


def test_schema_v9_to_v10_migration_rolls_back_on_failure(tmp_path, monkeypatch):
    import wanger_academy_engine.storage as storage

    path = tmp_path / "rollback-v10.sqlite3"
    initialize_database(path)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE research_intakes")
        connection.execute("DROP TABLE IF EXISTS plan_chapter_claims")
        connection.execute("DROP TABLE IF EXISTS plan_chapters")
        connection.execute("DROP TABLE IF EXISTS plan_learning_objectives")
        connection.execute("DROP TABLE IF EXISTS content_plans")
        connection.execute("DROP TABLE IF EXISTS workflow_events")
        connection.execute("DROP TABLE IF EXISTS workflow_blockers")
        connection.execute("DROP TABLE IF EXISTS workflow_task_dependencies")
        connection.execute("DROP TABLE IF EXISTS workflow_tasks")
        for trigger in (
            "script_section_insert_resets_review",
            "script_section_delete_resets_review",
            "script_document_update_resets_review",
            "script_section_update_resets_review",
            "script_citation_insert_resets_review",
            "script_citation_update_resets_review",
            "script_citation_delete_resets_review",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_draft_events")
        connection.execute("DROP TABLE IF EXISTS script_drafts")
        for trigger in (
            "visual_asset_rights_audit",
            "visual_asset_rights_events_no_update",
            "visual_asset_rights_events_no_delete",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in (
            "visual_asset_rights_events",
            "visual_scene_claims",
            "visual_scene_assets",
            "visual_scenes",
            "visual_storyboards",
            "visual_assets",
        ):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
                for trigger in (
            "script_generation_review_reset_on_section_edit",
            "script_generation_review_reset_on_citation_insert",
            "script_generation_review_reset_on_citation_update",
            "script_generation_review_reset_on_citation_delete",
            "script_generation_review_reset_on_evidence_insert",
            "script_generation_review_reset_on_evidence_update",
            "script_generation_review_reset_on_evidence_delete",
            "script_generation_review_reset_on_claim_update",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS script_generation_sections")
        connection.execute("DROP TABLE IF EXISTS script_generations")

        connection.execute("PRAGMA user_version = 9")

    original = storage._migrate_v9_to_v10

    def fail_after_ddl(connection):
        original(connection)
        raise RuntimeError("forced v9-to-v10 migration failure")

    monkeypatch.setattr(storage, "_migrate_v9_to_v10", fail_after_ddl)
    with pytest.raises(RuntimeError, match="v9-to-v10 migration failure"):
        initialize_database(path)

    with sqlite3.connect(path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_intakes'"
        ).fetchone()
    assert version == 9
    assert table is None


def test_crossref_doi_import_creates_pending_source_and_provenance(tmp_path):
    payload = {
        "message": {
            "DOI": "10.5555/bridge.2024",
            "title": ["Bridge Dynamics"],
            "author": [
                {"given": "Ada", "family": "Lovelace"},
                {"name": "Engineering Standards Group"},
            ],
            "publisher": "Open Engineering Press",
            "published-online": {"date-parts": [[2024, 5, 2]]},
            "URL": "https://doi.org/10.5555/bridge.2024",
            "language": "en",
            "type": "journal-article",
            "abstract": "<p>Do not import copyrighted abstract text.</p>",
        }
    }
    calls = []

    def http_get(url):
        calls.append(url)
        return json.dumps(payload).encode("utf-8")

    service = make_service(tmp_path / "crossref.sqlite3", http_get=http_get)
    intake = service.import_doi("https://doi.org/10.5555/Bridge.2024")
    source = ResearchSourceRepository(tmp_path / "crossref.sqlite3").get_source(
        intake.source_id
    )

    assert len(calls) == 1
    assert calls[0] == "https://api.crossref.org/works/10.5555/bridge.2024"
    assert intake.kind is ResearchIntakeKind.DOI
    assert intake.provider == "crossref"
    assert intake.review_status is ResearchReviewStatus.PENDING
    assert source is not None
    assert source.title == "Bridge Dynamics"
    assert source.authors == ("Ada Lovelace", "Engineering Standards Group")
    assert source.publication_date.isoformat() == "2024-05-02"
    assert source.source_type is SourceType.JOURNAL_ARTICLE
    assert source.abstract is None


def test_datacite_is_used_when_crossref_does_not_have_the_doi(tmp_path):
    payload = {
        "data": {
            "id": "10.7777/bridge.dataset",
            "attributes": {
                "doi": "10.7777/bridge.dataset",
                "titles": [{"title": "Bridge Inspection Dataset"}],
                "creators": [{"name": "Infrastructure Lab"}],
                "publisher": "Open Data Repository",
                "publicationYear": 2023,
                "types": {"resourceTypeGeneral": "Dataset"},
                "url": "https://example.org/dataset",
                "language": "en",
            },
        }
    }
    calls = []

    def http_get(url):
        calls.append(url)
        return None if "crossref.org" in url else json.dumps(payload).encode()

    path = tmp_path / "datacite.sqlite3"
    intake = make_service(path, http_get=http_get).import_doi("10.7777/bridge.dataset")
    source = ResearchSourceRepository(path).get_source(intake.source_id)
    assert len(calls) == 2
    assert intake.provider == "datacite"
    assert source is not None
    assert source.source_type is SourceType.DATASET
    assert source.title == "Bridge Inspection Dataset"
    assert source.publication_date is None


def test_doi_intake_uses_catalogue_cache_without_network(tmp_path):
    path = tmp_path / "cached.sqlite3"
    sources = ResearchSourceRepository(path)
    source = ResearchSource(
        title="Already catalogued",
        source_type=SourceType.BOOK,
        doi="10.8888/cached",
    )
    sources.save_source(source)

    def unexpected_request(url):
        raise AssertionError(f"unexpected network request: {url}")

    intake = make_service(path, http_get=unexpected_request).import_doi(
        "10.8888/cached"
    )
    assert intake.provider == "existing_catalogue"
    assert intake.source_id == source.source_id


def test_doi_intake_reports_missing_metadata_and_invalid_provider_data(tmp_path):
    service = make_service(tmp_path / "missing.sqlite3", http_get=lambda _url: None)
    with pytest.raises(MetadataNotFoundError):
        service.import_doi("10.9999/not-found")

    bad = make_service(
        tmp_path / "bad.sqlite3",
        http_get=lambda _url: b'{"message":{"DOI":"10.0000/wrong","title":["Wrong"]}}',
    )
    with pytest.raises(MetadataProviderError, match="different DOI"):
        bad.import_doi("10.0000/right")


def test_doi_intake_is_idempotent_and_does_not_repeat_provider_requests(tmp_path):
    path = tmp_path / "idempotent.sqlite3"
    calls = []

    def http_get(url):
        calls.append(url)
        return json.dumps(
            {"message": {"DOI": "10.1212/idempotent", "title": ["Cached"]}}
        ).encode()

    service = make_service(path, http_get=http_get)
    first = service.import_doi("10.1212/idempotent")
    second = service.import_doi("https://doi.org/10.1212/idempotent")
    assert first.intake_id == second.intake_id
    assert len(calls) == 1


def test_url_reference_is_registered_without_fetching_remote_page(tmp_path):
    path = tmp_path / "url.sqlite3"

    def unexpected_request(url):
        raise AssertionError(f"URL intake must not fetch remote pages: {url}")

    service = make_service(path, http_get=unexpected_request)
    intake = service.import_url(
        "HTTPS://Example.ORG/article#section",
        title="User supplied article title",
        authors=("A. Author",),
        language="en",
    )
    source = ResearchSourceRepository(path).get_source(intake.source_id)
    assert intake.kind is ResearchIntakeKind.URL
    assert intake.provider == "user_supplied"
    assert intake.review_status is ResearchReviewStatus.PENDING
    assert source is not None
    assert source.url == "https://example.org/article"
    assert source.title == "User supplied article title"


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "https://user:password@example.org/private",
        "https://example.org:8443/path",
        "not a URL",
    ],
)
def test_url_reference_rejects_unsafe_or_invalid_url_forms(url):
    with pytest.raises(ValueError):
        normalize_reference_url(url)


class FakePage:
    def __init__(self, text):
        self._text = text

    def extract_text(self):
        return self._text


class FakeReader:
    def __init__(self, _stream, strict=False):
        assert strict is False
        self.is_encrypted = False
        self.pages = [FakePage("Bridge foundations"), FakePage("Load transfer")]
        self.metadata = SimpleNamespace(title="PDF metadata title", author="PDF Author")


def test_pdf_intake_stores_content_extracts_text_and_is_idempotent(
    tmp_path, monkeypatch
):
    import wanger_academy_engine.research_intake_services as intake_module

    monkeypatch.setattr(intake_module, "PdfReader", FakeReader)
    path = tmp_path / "pdf.sqlite3"
    original = tmp_path / "bridge-study.pdf"
    original.write_bytes(b"%PDF-1.7\nminimal test fixture")
    service = make_service(path)

    intake = service.import_pdf(original)
    repeated = service.import_pdf(original)
    source = ResearchSourceRepository(path).get_source(intake.source_id)

    assert intake.intake_id == repeated.intake_id
    assert intake.provider == "pypdf"
    assert intake.extraction_status is ExtractionStatus.COMPLETE
    assert intake.page_count == 2
    assert intake.sha256 is not None
    assert intake.original_filename == "bridge-study.pdf"
    assert source is not None
    assert source.title == "PDF metadata title"
    assert source.authors == ("PDF Author",)
    assert service.read_extracted_text(intake.intake_id) == (
        "Bridge foundations\n\nLoad transfer"
    )
    assert (service.artifact_directory / f"{intake.sha256}.pdf").is_file()
    assert (service.artifact_directory / f"{intake.sha256}.txt").is_file()


def test_pdf_intake_records_empty_text_without_claiming_ocr(tmp_path, monkeypatch):
    import wanger_academy_engine.research_intake_services as intake_module

    class ImageOnlyReader(FakeReader):
        def __init__(self, stream, strict=False):
            super().__init__(stream, strict)
            self.pages = [FakePage(""), FakePage(None)]

    monkeypatch.setattr(intake_module, "PdfReader", ImageOnlyReader)
    path = tmp_path / "image-only.sqlite3"
    original = tmp_path / "scan.pdf"
    original.write_bytes(b"%PDF-1.4\nimage-only")
    intake = make_service(path).import_pdf(original)
    assert intake.extraction_status is ExtractionStatus.EMPTY
    assert intake.extracted_text_path is None
    assert intake.page_count == 2


def test_pdf_intake_rejects_non_pdf_and_encrypted_documents(tmp_path, monkeypatch):
    import wanger_academy_engine.research_intake_services as intake_module

    path = tmp_path / "invalid-pdf.sqlite3"
    invalid = tmp_path / "not-pdf.pdf"
    invalid.write_bytes(b"plain text")
    service = make_service(path)
    with pytest.raises(PDFIntakeError, match="PDF header"):
        service.import_pdf(invalid)

    class EncryptedReader(FakeReader):
        def __init__(self, stream, strict=False):
            super().__init__(stream, strict)
            self.is_encrypted = True

    monkeypatch.setattr(intake_module, "PdfReader", EncryptedReader)
    encrypted = tmp_path / "encrypted.pdf"
    encrypted.write_bytes(b"%PDF-1.4\nencrypted fixture")
    with pytest.raises(PDFIntakeError, match="Encrypted"):
        service.import_pdf(encrypted)


def test_pdf_intake_reuses_existing_source_when_doi_is_already_catalogued(
    tmp_path, monkeypatch
):
    import wanger_academy_engine.research_intake_services as intake_module

    monkeypatch.setattr(intake_module, "PdfReader", FakeReader)
    path = tmp_path / "pdf-existing-source.sqlite3"
    sources = ResearchSourceRepository(path)
    existing = ResearchSource(
        title="Existing DOI source",
        source_type=SourceType.JOURNAL_ARTICLE,
        doi="10.3333/existing",
    )
    sources.save_source(existing)
    original = tmp_path / "existing.pdf"
    original.write_bytes(b"%PDF-1.4\nexisting")
    intake = make_service(path).import_pdf(original, doi="10.3333/existing")
    assert intake.source_id == existing.source_id


def test_intake_review_state_and_cli_commands(tmp_path, capsys):
    database = tmp_path / "cli-intake.sqlite3"
    service = make_service(database, http_get=lambda _url: None)
    intake = service.import_url(
        "https://example.org/reference",
        title="CLI reference",
    )

    assert (
        main(
            [
                "--database",
                str(database),
                "research",
                "intake",
                "review",
                str(intake.intake_id),
                "--decision",
                "accept",
            ]
        )
        == 0
    )
    assert "marked accepted" in capsys.readouterr().out

    assert (
        main(
            [
                "--database",
                str(database),
                "research",
                "intake",
                "list",
                "--review-status",
                "accepted",
            ]
        )
        == 0
    )
    assert str(intake.intake_id) in capsys.readouterr().out

    assert (
        main(
            [
                "--database",
                str(database),
                "research",
                "intake",
                "show",
                str(intake.intake_id),
            ]
        )
        == 0
    )
    assert "Review status: accepted" in capsys.readouterr().out


def test_intake_review_requires_an_explicit_decision(tmp_path):
    path = tmp_path / "review.sqlite3"
    intake = make_service(path).import_url(
        "https://example.org/review",
        title="Review target",
    )
    service = make_service(path)
    with pytest.raises(ValueError, match="accepted or rejected"):
        service.review_intake(intake.intake_id, ResearchReviewStatus.PENDING)
    accepted = service.review_intake(intake.intake_id, ResearchReviewStatus.ACCEPTED)
    assert accepted is not None
    assert accepted.reviewed_at is not None
    assert accepted.review_status is ResearchReviewStatus.ACCEPTED


def test_real_pypdf_reader_handles_a_local_blank_pdf(tmp_path):
    from pypdf import PdfWriter

    path = tmp_path / "real-pdf.sqlite3"
    pdf_path = tmp_path / "blank.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    with pdf_path.open("wb") as stream:
        writer.write(stream)

    intake = make_service(path).import_pdf(pdf_path)
    assert intake.page_count == 1
    assert intake.extraction_status is ExtractionStatus.EMPTY
    assert intake.file_path == f"research-intake/{intake.sha256}.pdf"


def test_url_intake_cli_registers_user_supplied_metadata(tmp_path, capsys):
    database = tmp_path / "url-cli.sqlite3"
    result = main(
        [
            "--database",
            str(database),
            "research",
            "intake",
            "url",
            "https://example.org/bridge",
            "--title",
            "Bridge Reference",
            "--author",
            "A. Engineer",
        ]
    )
    assert result == 0
    output = capsys.readouterr().out
    assert "URL reference registered" in output
    assert "remote page was not fetched" in output
    assert "Bridge Reference" in output


def test_pdf_intake_cli_accepts_a_local_file(tmp_path, monkeypatch, capsys):
    import wanger_academy_engine.research_intake_services as intake_module

    monkeypatch.setattr(intake_module, "PdfReader", FakeReader)
    database = tmp_path / "pdf-cli.sqlite3"
    pdf_path = tmp_path / "cli.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\\ncli fixture")
    result = main(
        [
            "--database",
            str(database),
            "research",
            "intake",
            "pdf",
            str(pdf_path),
            "--title",
            "CLI PDF",
            "--type",
            "technical_report",
        ]
    )
    assert result == 0
    output = capsys.readouterr().out
    assert "Local PDF intake completed" in output
    assert "CLI PDF" in output
    assert "Extraction status: complete" in output
