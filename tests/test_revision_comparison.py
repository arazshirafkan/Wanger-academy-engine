from uuid import UUID

import pytest

from wanger_academy_engine.citation_cli import handle_document_command
from wanger_academy_engine.citation_models import DocumentType
from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.citation_services import CitationService
from wanger_academy_engine.claim_models import Claim, EvidenceRelationship
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.claim_services import ClaimService
from wanger_academy_engine.models import SourceType
from wanger_academy_engine.repositories import ProjectRepository, ResearchSourceRepository
from wanger_academy_engine.services import ProjectService, ResearchService
from wanger_academy_engine.cli import main


def _service(database):
    project = ProjectService(ProjectRepository(database)).create_project("Bridge film")
    claims = ClaimService(ClaimRepository(database))
    claim = claims.create_claim("Original claim wording")
    source = ResearchService(ResearchSourceRepository(database)).create_source(
        "Bridge handbook", SourceType.BOOK
    )
    claims.attach_evidence(
        claim.claim_id, source.source_id, relationship=EvidenceRelationship.SUPPORTS
    )
    service = CitationService(
        CitationRepository(database),
        ClaimRepository(database),
        ResearchSourceRepository(database),
    )
    return project, claim, claims, service


def test_revision_comparison_reports_metadata_sections_and_citations(tmp_path):
    database = tmp_path / "revision-diff.sqlite3"
    project, claim, claims, service = _service(database)
    document = service.create_document(project.project_id, "Draft", language="en")
    section = service.add_section(
        document.document_id, "intro", "Introduction", position=0, body="First body"
    )
    citation = service.attach(section.section_id, claim.claim_id, locator="p. 1")
    first = service.create_revision(document.document_id)

    service.update_document(document.document_id, title="Revised draft", language="fa")
    service.update_section(section.section_id, title="مقدمه", body="متن بازبینی‌شده")
    service.add_section(document.document_id, "conclusion", "Conclusion", position=1)
    claims.save_claim(
        Claim(
            claim_id=claim.claim_id,
            statement="Revised claim wording",
            context=claim.context,
            created_at=claim.created_at,
            updated_at=claim.updated_at,
        )
    )
    second = service.create_revision(document.document_id)

    changes = service.compare_revisions(first.revision_id, second.revision_id)
    assert [(item.entity, item.action, item.section_key) for item in changes] == [
        ("document", "changed", None),
        ("section", "changed", "intro"),
        ("citation", "changed", "intro"),
        ("section", "added", "conclusion"),
    ]
    assert changes[0].fields == ("title", "language")
    assert changes[1].fields == ("title", "body")
    assert changes[2].fields == ("claim_statement",)
    assert changes[3].item_key is None

    service.detach(citation.citation_id)
    third = service.create_revision(document.document_id)
    removed = service.compare_revisions(second.revision_id, third.revision_id)
    assert [(item.entity, item.action) for item in removed] == [("citation", "removed")]
    assert removed[0].item_key == str(citation.citation_id)


def test_revision_comparison_is_empty_for_identical_snapshots(tmp_path):
    database = tmp_path / "identical-revisions.sqlite3"
    project, _, _, service = _service(database)
    document = service.create_document(project.project_id, "Draft", language="en")
    first = service.create_revision(document.document_id)
    second = service.create_revision(document.document_id)

    assert service.compare_revisions(first.revision_id, second.revision_id) == ()


def test_revision_comparison_rejects_different_documents(tmp_path):
    database = tmp_path / "different-documents.sqlite3"
    project, _, _, service = _service(database)
    first_document = service.create_document(project.project_id, "One", language="en")
    second_document = service.create_document(project.project_id, "Two", language="en")
    first = service.create_revision(first_document.document_id)
    second = service.create_revision(second_document.document_id)

    with pytest.raises(ValueError, match="same document"):
        service.compare_revisions(first.revision_id, second.revision_id)


def test_revision_cli_create_list_show_compare_and_updates(tmp_path, capsys):
    database = tmp_path / "revision-cli.sqlite3"
    project = ProjectService(ProjectRepository(database)).create_project("CLI film")
    common = ["--database", str(database)]

    assert main(common + ["document", "add", str(project.project_id), "Draft", "--language", "en"]) == 0
    document_output = capsys.readouterr().out
    document_id = UUID(next(line.split(": ", 1)[1] for line in document_output.splitlines() if line.startswith("Document ID:")))

    assert main(common + ["document", "section", "add", str(document_id), "intro", "Introduction", "--position", "0"]) == 0
    section_output = capsys.readouterr().out
    section_id = UUID(next(line.split(": ", 1)[1] for line in section_output.splitlines() if line.startswith("Section ID:")))

    assert main(common + ["document", "section", "update", str(section_id), "--body", "متن فارسی"]) == 0
    assert "Section updated successfully." in capsys.readouterr().out
    assert main(common + ["document", "update", str(document_id), "--title", "Revised"]) == 0
    assert "Document updated successfully." in capsys.readouterr().out

    assert main(common + ["document", "revision", "create", str(document_id), "--note", "First save"]) == 0
    first_output = capsys.readouterr().out
    first_id = UUID(next(line.split(": ", 1)[1] for line in first_output.splitlines() if line.startswith("Revision ID:")))
    assert main(common + ["document", "revision", "create", str(document_id)]) == 0
    second_output = capsys.readouterr().out
    second_id = UUID(next(line.split(": ", 1)[1] for line in second_output.splitlines() if line.startswith("Revision ID:")))

    assert main(common + ["document", "revision", "list", str(document_id)]) == 0
    assert "Revision 1:" in capsys.readouterr().out
    assert main(common + ["document", "revision", "show", str(first_id)]) == 0
    shown = capsys.readouterr().out
    assert "First save" in shown
    assert "متن فارسی" in shown
    assert main(common + ["document", "revision", "compare", str(first_id), str(second_id)]) == 0
    assert capsys.readouterr().out == "No structural changes.\\n"
