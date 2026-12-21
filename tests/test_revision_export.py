"""Tests for deterministic immutable document revision exports."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from wanger_academy_engine.citation_models import (
    DocumentRevision,
    DocumentType,
    RevisionBibliographySource,
    RevisionCitation,
    RevisionEvidence,
    RevisionSection,
)
from wanger_academy_engine.revision_export import (
    _publish_directory_no_replace,
    export_revision,
    revision_snapshot_data,
)

STAMP = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def _revision(*, snapshot_version: int = 1) -> DocumentRevision:
    source_id = UUID("10000000-0000-4000-8000-000000000001")
    evidence = RevisionEvidence(
        revision_citation_evidence_id=UUID("20000000-0000-4000-8000-000000000001"),
        original_evidence_id=UUID("30000000-0000-4000-8000-000000000001"),
        source_id=source_id,
        relationship="supports",
        location="صفحه ۱۲",
        excerpt_text="متن فارسی با خط اول\r\nخط دوم",
        notes="یادداشت",
        added_at=STAMP,
        updated_at=STAMP,
    )
    citation = RevisionCitation(
        revision_citation_id=UUID("40000000-0000-4000-8000-000000000001"),
        original_citation_id=UUID("50000000-0000-4000-8000-000000000001"),
        original_claim_id=UUID("60000000-0000-4000-8000-000000000001"),
        claim_statement="The bridge opened in 1937.",
        locator="Chapter 2",
        note="Compare the original report.",
        position=0,
        evidence=(evidence,) if snapshot_version == 1 else (),
    )
    section = RevisionSection(
        revision_section_id=UUID("70000000-0000-4000-8000-000000000001"),
        original_section_id=UUID("80000000-0000-4000-8000-000000000001"),
        section_key="history",
        title="تاریخچه",
        body="متن اصلی\r\nخط دوم\r",
        position=0,
        citations=(citation,),
    )
    bibliography = (
        (
            RevisionBibliographySource(
                source_id=source_id,
                title="Engineering history",
                source_type="book",
                authors=("A. Author", "B. Author"),
                publisher="Example Press",
                publication_date="2020-05-06",
                doi="10.1234/example",
                url="https://example.com/book",
                language="en",
                abstract="A short abstract.",
                accessed_at=STAMP,
                source_created_at=STAMP,
                source_updated_at=STAMP,
            ),
        )
        if snapshot_version == 1
        else ()
    )
    return DocumentRevision(
        revision_id=UUID("90000000-0000-4000-8000-000000000001"),
        document_id=UUID("a0000000-0000-4000-8000-000000000001"),
        revision_number=3,
        title="پل تاریخی",
        language="fa",
        document_type=DocumentType.SCRIPT,
        change_note="نسخه بازبینی‌شده",
        created_at=STAMP,
        sections=(section,),
        evidence_snapshot_version=snapshot_version,
        bibliography=bibliography,
    )


def test_revision_json_preserves_exact_unicode_and_line_endings() -> None:
    revision = _revision()
    data = revision_snapshot_data(revision)

    assert data["title"] == "پل تاریخی"
    assert data["sections"][0]["body"] == "متن اصلی\r\nخط دوم\r"
    assert (
        data["sections"][0]["citations"][0]["evidence"][0]["excerpt_text"]
        == "متن فارسی با خط اول\r\nخط دوم"
    )
    assert data["bibliography"][0]["authors"] == ["A. Author", "B. Author"]
    assert data["sections"][0]["citations"][0]["original_claim_id"] == (
        "60000000-0000-4000-8000-000000000001"
    )


def test_export_creates_exact_package_and_valid_checksums(tmp_path: Path) -> None:
    result = export_revision(_revision(), tmp_path / "package")
    package = result.output_directory

    assert result.file_names == ("document.md", "revision.json", "manifest.json")
    assert {item.name for item in package.iterdir()} == set(result.file_names)

    revision_bytes = (package / "revision.json").read_bytes()
    document_bytes = (package / "document.md").read_bytes()
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["format_id"] == "wanger-academy-revision-export"
    assert manifest["format_version"] == 1
    assert manifest["evidence_snapshot_version"] == 1
    assert (
        manifest["checksums"]["revision.json"]
        == hashlib.sha256(revision_bytes).hexdigest()
    )
    assert (
        manifest["checksums"]["document.md"]
        == hashlib.sha256(document_bytes).hexdigest()
    )
    assert json.loads(revision_bytes)["sections"][0]["body"] == ("متن اصلی\r\nخط دوم\r")
    markdown = document_bytes.decode("utf-8")
    assert markdown.startswith("# پل تاریخی\n\n- Language: fa\n")
    assert "متن اصلی\nخط دوم\n" in markdown
    assert "Research notes by section" in markdown
    assert "Citation occurrence 1" in markdown
    assert "Bibliography snapshot" in markdown


def test_repeated_exports_are_byte_identical(tmp_path: Path) -> None:
    revision = _revision()
    first = export_revision(revision, tmp_path / "first")
    second = export_revision(revision, tmp_path / "second")

    for filename in first.file_names:
        assert (first.output_directory / filename).read_bytes() == (
            second.output_directory / filename
        ).read_bytes()


def test_legacy_revision_marks_snapshot_unavailable(tmp_path: Path) -> None:
    revision = _revision(snapshot_version=0)
    result = export_revision(revision, tmp_path / "legacy")

    snapshot = json.loads((result.output_directory / "revision.json").read_text())
    markdown = (result.output_directory / "document.md").read_text(encoding="utf-8")
    manifest = json.loads((result.output_directory / "manifest.json").read_text())

    assert snapshot["evidence_snapshot_version"] == 0
    assert snapshot["bibliography"] == []
    assert manifest["evidence_snapshot_version"] == 0
    assert "snapshots are unavailable" in markdown


def test_version_one_empty_snapshot_is_not_marked_unavailable(
    tmp_path: Path,
) -> None:
    revision = _revision(snapshot_version=1)
    revision = DocumentRevision(
        revision_id=revision.revision_id,
        document_id=revision.document_id,
        revision_number=revision.revision_number,
        title=revision.title,
        language=revision.language,
        document_type=revision.document_type,
        change_note=revision.change_note,
        created_at=revision.created_at,
        sections=(),
        evidence_snapshot_version=1,
        bibliography=(),
    )
    result = export_revision(revision, tmp_path / "empty")
    markdown = (result.output_directory / "document.md").read_text(encoding="utf-8")
    manifest = json.loads((result.output_directory / "manifest.json").read_text())

    assert manifest["evidence_snapshot_version"] == 1
    assert "No bibliography sources were captured" in markdown
    assert "snapshots are unavailable" not in markdown


def test_existing_destination_is_never_overwritten(tmp_path: Path) -> None:
    destination = tmp_path / "existing"
    destination.mkdir()
    marker = destination / "keep.txt"
    marker.write_text("keep", encoding="utf-8")

    with pytest.raises(FileExistsError):
        export_revision(_revision(), destination)

    assert marker.read_text(encoding="utf-8") == "keep"


def test_dangling_destination_symlink_is_rejected(tmp_path: Path) -> None:
    destination = tmp_path / "dangling"
    try:
        destination.symlink_to(tmp_path / "missing-target")
    except (NotImplementedError, OSError):
        pytest.skip("symlink creation is unavailable")
    with pytest.raises(FileExistsError):
        export_revision(_revision(), destination)


def test_atomic_directory_publication_does_not_replace_empty_directory(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    source.mkdir()
    destination.mkdir()

    with pytest.raises(FileExistsError):
        _publish_directory_no_replace(source, destination)

    assert source.is_dir()
    assert destination.is_dir()


def test_failed_publication_cleans_only_temporary_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import wanger_academy_engine.revision_export as exporter

    def fail_publish(source: Path, destination: Path) -> None:
        raise OSError("simulated publish failure")

    monkeypatch.setattr(exporter, "_publish_directory_no_replace", fail_publish)

    with pytest.raises(OSError, match="simulated publish failure"):
        exporter.export_revision(_revision(), tmp_path / "not-published")

    assert not (tmp_path / "not-published").exists()
    assert list(tmp_path.iterdir()) == []


def test_unknown_snapshot_version_is_rejected() -> None:
    revision = _revision()
    invalid = DocumentRevision(
        revision_id=revision.revision_id,
        document_id=revision.document_id,
        revision_number=revision.revision_number,
        title=revision.title,
        language=revision.language,
        document_type=revision.document_type,
        change_note=revision.change_note,
        created_at=revision.created_at,
        sections=revision.sections,
        evidence_snapshot_version=2,
        bibliography=revision.bibliography,
    )

    with pytest.raises(ValueError, match="unsupported evidence snapshot version"):
        revision_snapshot_data(invalid)


def test_revision_export_cli_wires_saved_revision_to_exporter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    from wanger_academy_engine import citation_cli
    from wanger_academy_engine.cli import main

    revision = _revision()
    calls = []

    class EmptyRepository:
        def __init__(self, database=None) -> None:
            pass

    class FakeService:
        def __init__(self, repository, claims, sources) -> None:
            pass

        def get_revision(self, revision_id):
            calls.append(revision_id)
            return revision

    monkeypatch.setattr(citation_cli, "CitationRepository", EmptyRepository)
    monkeypatch.setattr(citation_cli, "ClaimRepository", EmptyRepository)
    monkeypatch.setattr(citation_cli, "ResearchSourceRepository", EmptyRepository)
    monkeypatch.setattr(citation_cli, "CitationService", FakeService)

    destination = tmp_path / "cli-export"
    assert (
        main(
            [
                "document",
                "revision",
                "export",
                str(revision.revision_id),
                "--output",
                str(destination),
            ]
        )
        == 0
    )

    output = capsys.readouterr().out
    assert calls == [revision.revision_id]
    assert "Revision exported successfully." in output
    assert f"Output directory: {destination}" in output
    assert (destination / "manifest.json").is_file()


def test_revision_export_cli_reports_unknown_revision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    from wanger_academy_engine import citation_cli
    from wanger_academy_engine.cli import main

    class EmptyRepository:
        def __init__(self, database=None) -> None:
            pass

    class FakeService:
        def __init__(self, repository, claims, sources) -> None:
            pass

        def get_revision(self, revision_id):
            return None

    monkeypatch.setattr(citation_cli, "CitationRepository", EmptyRepository)
    monkeypatch.setattr(citation_cli, "ClaimRepository", EmptyRepository)
    monkeypatch.setattr(citation_cli, "ResearchSourceRepository", EmptyRepository)
    monkeypatch.setattr(citation_cli, "CitationService", FakeService)

    revision_id = UUID("90000000-0000-4000-8000-000000000001")
    assert (
        main(
            [
                "document",
                "revision",
                "export",
                str(revision_id),
                "--output",
                str(tmp_path / "missing"),
            ]
        )
        == 1
    )

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "Revision not found.\n"
