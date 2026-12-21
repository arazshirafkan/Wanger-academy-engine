import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from wanger_academy_engine.citation_models import (
    DocumentRevision,
    DocumentType,
    RevisionBibliographySource,
    RevisionCitation,
    RevisionEvidence,
    RevisionSection,
)
from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.citation_services import CitationService
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.cli import main
from wanger_academy_engine.repositories import (
    ProjectRepository,
    ResearchSourceRepository,
)
from wanger_academy_engine.revision_export import (
    RevisionExportError,
    RevisionExportService,
    _publish,
)
from wanger_academy_engine.services import ProjectService


def _revision(*, snapshot_version=1, with_evidence=True):
    now = datetime(2026, 12, 21, 12, 30, 15, 123456, tzinfo=UTC)
    source_id = uuid4()
    source = RevisionBibliographySource(
        source_id=source_id,
        title="منبع مهندسی پل",
        source_type="book",
        authors=("نویسنده اول", "Second Author"),
        publisher="ناشر",
        publication_date="2024-05-01",
        doi="10.1234/example",
        url="https://example.org/book",
        language="fa",
        abstract="چکیده فارسی",
        accessed_at=None,
        source_created_at=now,
        source_updated_at=now,
    )
    evidence = (
        (
            RevisionEvidence(
                revision_citation_evidence_id=uuid4(),
                original_evidence_id=uuid4(),
                source_id=source_id,
                relationship="supports",
                location="صفحه ۱۲",
                excerpt_text="عبارت نقل‌شده",
                notes=None,
                added_at=now,
                updated_at=now,
            ),
        )
        if with_evidence and snapshot_version == 1
        else ()
    )
    citation = RevisionCitation(
        revision_citation_id=uuid4(),
        original_citation_id=uuid4(),
        original_claim_id=uuid4(),
        claim_statement="The bridge uses a steel truss.",
        locator="p. 12",
        note="Check the original drawing.",
        position=0,
        evidence=evidence,
    )
    section = RevisionSection(
        revision_section_id=uuid4(),
        original_section_id=uuid4(),
        section_key="introduction",
        title="مقدمه",
        body="خط اول\r\nخط دوم",
        position=0,
        citations=(citation,),
    )
    return DocumentRevision(
        revision_id=uuid4(),
        document_id=uuid4(),
        revision_number=3,
        title="گزارش پل",
        language="fa",
        document_type=DocumentType.SCRIPT,
        change_note="نسخه نهایی",
        created_at=now,
        sections=(section,),
        evidence_snapshot_version=snapshot_version,
        bibliography=(source,) if with_evidence and snapshot_version == 1 else (),
    )


def test_export_writes_exact_package_schema_and_verified_checksums(tmp_path):
    revision = _revision()
    destination = tmp_path / "package"

    result = RevisionExportService().export(revision, destination)

    assert result.revision_id == revision.revision_id
    assert result.filenames == ("document.md", "revision.json", "manifest.json")
    assert {path.name for path in destination.iterdir()} == set(result.filenames)

    revision_bytes = (destination / "revision.json").read_bytes()
    assert revision_bytes.endswith(b"\n")
    assert not revision_bytes.startswith(b"\xef\xbb\xbf")
    payload = json.loads(revision_bytes)
    assert set(payload) == {"format", "format_version", "revision"}
    assert payload["format"] == "wanger-academy-revision-export"
    assert payload["format_version"] == 1
    snapshot = payload["revision"]
    assert set(snapshot) == {
        "revision_id",
        "document_id",
        "revision_number",
        "title",
        "language",
        "document_type",
        "change_note",
        "created_at",
        "evidence_snapshot_version",
        "sections",
        "bibliography",
    }
    assert snapshot["title"] == "گزارش پل"
    assert snapshot["created_at"] == "2026-12-21T12:30:15.123456Z"
    section = snapshot["sections"][0]
    assert section["body"] == "خط اول\r\nخط دوم"
    assert set(section) == {
        "revision_section_id",
        "original_section_id",
        "section_key",
        "title",
        "body",
        "position",
        "citations",
    }
    citation = section["citations"][0]
    assert set(citation) == {
        "revision_citation_id",
        "original_citation_id",
        "original_claim_id",
        "claim_statement",
        "locator",
        "note",
        "position",
        "evidence",
    }
    evidence = citation["evidence"][0]
    assert set(evidence) == {
        "revision_citation_evidence_id",
        "original_evidence_id",
        "source_id",
        "relationship",
        "location",
        "excerpt_text",
        "notes",
        "added_at",
        "updated_at",
    }
    assert citation["claim_statement"] == "The bridge uses a steel truss."
    assert evidence["excerpt_text"] == "عبارت نقل‌شده"
    source = snapshot["bibliography"][0]
    assert set(source) == {
        "source_id",
        "title",
        "source_type",
        "authors",
        "publisher",
        "publication_date",
        "doi",
        "url",
        "language",
        "abstract",
        "accessed_at",
        "source_created_at",
        "source_updated_at",
    }
    assert source["authors"] == ["نویسنده اول", "Second Author"]

    manifest = json.loads((destination / "manifest.json").read_bytes())
    assert set(manifest) == {
        "format",
        "format_version",
        "revision_id",
        "revision_number",
        "language",
        "document_type",
        "evidence_snapshot_version",
        "checksum_algorithm",
        "files",
    }
    assert manifest["checksum_algorithm"] == "sha256"
    for filename in ("document.md", "revision.json"):
        digest = hashlib.sha256((destination / filename).read_bytes()).hexdigest()
        assert manifest["files"][filename] == digest
        assert dict(result.checksums)[filename] == digest

    markdown = (destination / "document.md").read_text(encoding="utf-8")
    assert "Research notes (not inline citations)" in markdown
    assert "منبع مهندسی پل" in markdown
    assert "خط اول\nخط دوم" in markdown
    assert "خط اول\r\nخط دوم" not in markdown


def test_repeated_export_is_byte_identical(tmp_path):
    revision = _revision()
    first = tmp_path / "first"
    second = tmp_path / "second"

    RevisionExportService().export(revision, first)
    RevisionExportService().export(revision, second)

    for filename in ("document.md", "revision.json", "manifest.json"):
        assert (first / filename).read_bytes() == (second / filename).read_bytes()


@pytest.mark.parametrize("existing_kind", ["directory", "file"])
def test_export_never_replaces_existing_destination(tmp_path, existing_kind):
    destination = tmp_path / "existing"
    if existing_kind == "directory":
        destination.mkdir()
        marker = destination / "keep.txt"
        marker.write_text("keep", encoding="utf-8")
    else:
        destination.write_text("keep", encoding="utf-8")

    with pytest.raises(FileExistsError):
        RevisionExportService().export(_revision(), destination)

    if existing_kind == "directory":
        assert marker.read_text(encoding="utf-8") == "keep"
    else:
        assert destination.read_text(encoding="utf-8") == "keep"


def test_export_rejects_existing_and_dangling_symlinks(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    existing_link = tmp_path / "existing-link"
    dangling_link = tmp_path / "dangling-link"
    try:
        existing_link.symlink_to(target, target_is_directory=True)
        dangling_link.symlink_to(tmp_path / "missing-target", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable in this environment.")

    for destination in (existing_link, dangling_link):
        with pytest.raises(FileExistsError):
            RevisionExportService().export(_revision(), destination)
    assert target.is_dir()
    assert dangling_link.is_symlink()


def test_failed_export_cleans_only_its_staging_directory(tmp_path):
    revision = _revision()
    revision = DocumentRevision(
        revision_id=revision.revision_id,
        document_id=revision.document_id,
        revision_number=revision.revision_number,
        title=revision.title,
        language=revision.language,
        document_type=revision.document_type,
        change_note=revision.change_note,
        created_at=revision.created_at,
        sections=revision.sections,
        evidence_snapshot_version=1,
        bibliography=(),
    )
    destination = tmp_path / "must-not-appear"

    with pytest.raises(RevisionExportError, match="missing"):
        RevisionExportService().export(revision, destination)

    assert not destination.exists()
    assert list(tmp_path.iterdir()) == []


def test_legacy_revision_has_explicit_notice_and_empty_snapshot_arrays(tmp_path):
    revision = _revision(snapshot_version=0)
    destination = tmp_path / "legacy"

    RevisionExportService().export(revision, destination)

    snapshot = json.loads((destination / "revision.json").read_bytes())["revision"]
    assert snapshot["evidence_snapshot_version"] == 0
    assert snapshot["bibliography"] == []
    markdown = (destination / "document.md").read_text(encoding="utf-8")
    assert "predates snapshot support" in markdown


def test_export_rejects_unsupported_platform_and_cleans_staging(tmp_path, monkeypatch):
    import wanger_academy_engine.revision_export as exporter

    monkeypatch.setattr(exporter.sys, "platform", "darwin")
    destination = tmp_path / "unsupported"

    with pytest.raises(RevisionExportError, match="not supported"):
        RevisionExportService().export(_revision(), destination)

    assert not destination.exists()
    assert list(tmp_path.iterdir()) == []


def test_atomic_publish_race_does_not_modify_competing_destination(tmp_path):
    staging = tmp_path / "staging"
    destination = tmp_path / "destination"
    staging.mkdir()
    (staging / "payload.txt").write_text("ours", encoding="utf-8")
    destination.mkdir()
    marker = destination / "marker.txt"
    marker.write_text("theirs", encoding="utf-8")

    with pytest.raises(OSError):
        _publish(staging, destination)

    assert marker.read_text(encoding="utf-8") == "theirs"
    assert (staging / "payload.txt").read_text(encoding="utf-8") == "ours"


def test_revision_export_cli_command(tmp_path, capsys):
    database = tmp_path / "export-cli.sqlite3"
    project = ProjectService(ProjectRepository(database)).create_project("CLI film")
    citations = CitationService(
        CitationRepository(database),
        ClaimRepository(database),
        ResearchSourceRepository(database),
    )
    document = citations.create_document(project.project_id, "Draft", language="en")
    revision = citations.create_revision(document.document_id)
    destination = tmp_path / "cli-export"

    result = main(
        [
            "--database",
            str(database),
            "document",
            "revision",
            "export",
            str(revision.revision_id),
            "--output",
            str(destination),
        ]
    )

    assert result == 0
    output = capsys.readouterr().out
    assert "Revision export completed successfully." in output
    assert f"Revision ID: {revision.revision_id}" in output
    assert (destination / "manifest.json").is_file()


def test_revision_export_cli_reports_missing_revision(tmp_path, capsys):
    database = tmp_path / "missing.sqlite3"
    destination = tmp_path / "missing-export"

    result = main(
        [
            "--database",
            str(database),
            "document",
            "revision",
            "export",
            str(uuid4()),
            "--output",
            str(destination),
        ]
    )

    assert result == 1
    assert capsys.readouterr().err.strip() == "Revision not found."
    assert not destination.exists()
