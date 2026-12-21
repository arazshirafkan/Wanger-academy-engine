"""CLI commands for document and citation management."""

import argparse
import sys
from pathlib import Path
from uuid import UUID

from wanger_academy_engine.citation_models import DocumentType
from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.citation_services import CitationService
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.repositories import ResearchSourceRepository
from wanger_academy_engine.revision_export import export_revision


def add_document_parser(commands: argparse._SubParsersAction) -> None:
    document = commands.add_parser(
        "document", help="manage documentary content and citations"
    )
    actions = document.add_subparsers(dest="document_command", required=True)
    add = actions.add_parser("add", help="create a content document")
    add.add_argument("project_id", type=UUID)
    add.add_argument("title")
    add.add_argument("--language", required=True)
    add.add_argument(
        "--type",
        dest="document_type",
        choices=[item.value for item in DocumentType],
        default="script",
    )
    listing = actions.add_parser("list", help="list a project's documents")
    listing.add_argument("project_id", type=UUID)
    show = actions.add_parser("show", help="show a document")
    show.add_argument("document_id", type=UUID)

    section = actions.add_parser("section", help="manage document sections")
    section_actions = section.add_subparsers(dest="section_command", required=True)
    section_add = section_actions.add_parser("add", help="add a section")
    section_add.add_argument("document_id", type=UUID)
    section_add.add_argument("section_key")
    section_add.add_argument("title")
    section_add.add_argument("--position", type=int, required=True)
    section_update = section_actions.add_parser("update", help="update section content")
    section_update.add_argument("section_id", type=UUID)
    section_update.add_argument("--title")
    section_update.add_argument("--body")
    section_update.add_argument("--position", type=int)
    section_list = section_actions.add_parser("list", help="list sections")
    section_list.add_argument("document_id", type=UUID)

    document_update = actions.add_parser("update", help="update document metadata")
    document_update.add_argument("document_id", type=UUID)
    document_update.add_argument("--title")
    document_update.add_argument("--language")
    document_update.add_argument(
        "--type",
        dest="document_type",
        choices=[item.value for item in DocumentType],
    )

    revision = actions.add_parser(
        "revision", help="manage immutable document revisions"
    )
    revision_actions = revision.add_subparsers(dest="revision_command", required=True)
    revision_create = revision_actions.add_parser(
        "create", help="save a revision snapshot"
    )
    revision_create.add_argument("document_id", type=UUID)
    revision_create.add_argument("--note")
    revision_list = revision_actions.add_parser("list", help="list document revisions")
    revision_list.add_argument("document_id", type=UUID)
    revision_show = revision_actions.add_parser("show", help="show a revision snapshot")
    revision_show.add_argument("revision_id", type=UUID)
    revision_compare = revision_actions.add_parser(
        "compare", help="compare two revisions"
    )
    revision_compare.add_argument("revision_a_id", type=UUID)
    revision_compare.add_argument("revision_b_id", type=UUID)
    revision_export = revision_actions.add_parser(
        "export", help="export an immutable revision package"
    )
    revision_export.add_argument("revision_id", type=UUID)
    revision_export.add_argument(
        "--output", type=Path, required=True, help="new output directory"
    )

    citation = actions.add_parser("citation", help="manage claim citations")
    citation_actions = citation.add_subparsers(dest="citation_command", required=True)
    attach = citation_actions.add_parser("attach", help="cite a claim in a section")
    attach.add_argument("section_id", type=UUID)
    attach.add_argument("claim_id", type=UUID)
    attach.add_argument("--locator", default="")
    attach.add_argument("--note")
    attach.add_argument("--position", type=int, default=0)
    citation_list = citation_actions.add_parser(
        "list", help="list citations in a section"
    )
    citation_list.add_argument("section_id", type=UUID)
    detach = citation_actions.add_parser("detach", help="remove a citation")
    detach.add_argument("citation_id", type=UUID)

    for name in ("bibliography", "validate"):
        command = actions.add_parser(name, help=f"{name} a document")
        command.add_argument("document_id", type=UUID)


def handle_document_command(args: argparse.Namespace) -> int:
    service = CitationService(
        CitationRepository(args.database),
        ClaimRepository(args.database),
        ResearchSourceRepository(args.database),
    )
    action = args.document_command
    try:
        if action == "add":
            item = service.create_document(
                args.project_id,
                args.title,
                language=args.language,
                document_type=DocumentType(args.document_type),
            )
            print("Document created successfully.")
            print(f"Document ID: {item.document_id}")
            print(f"Title: {item.title}")
            return 0
        if action == "list":
            items = service.list_documents(args.project_id)
            if not items:
                print("No documents found.")
            for item in items:
                print(
                    f"Title: {item.title}\n"
                    f"Document ID: {item.document_id}\n"
                    f"Language: {item.language}\n"
                    f"Type: {item.document_type.value}\n"
                )
            return 0
        if action == "show":
            item = service.get_document(args.document_id)
            if item is None:
                print("Document not found.", file=sys.stderr)
                return 1
            print(
                f"Title: {item.title}\n"
                f"Document ID: {item.document_id}\n"
                f"Project ID: {item.project_id}\n"
                f"Language: {item.language}\n"
                f"Type: {item.document_type.value}"
            )
            return 0
        if action == "update":
            if not any(
                (
                    args.title is not None,
                    args.language is not None,
                    args.document_type is not None,
                )
            ):
                print(
                    "Error updating document: provide at least one field to change.",
                    file=sys.stderr,
                )
                return 2
            item = service.update_document(
                args.document_id,
                title=args.title,
                language=args.language,
                document_type=(
                    DocumentType(args.document_type) if args.document_type else None
                ),
            )
            print("Document updated successfully.")
            print(f"Document ID: {item.document_id}")
            print(f"Title: {item.title}")
            return 0
        if action == "revision":
            if args.revision_command == "create":
                item = service.create_revision(args.document_id, change_note=args.note)
                print(
                    "Revision created successfully.\n"
                    f"Revision ID: {item.revision_id}\n"
                    f"Revision: {item.revision_number}"
                )
                return 0
            if args.revision_command == "list":
                items = service.list_revisions(args.document_id)
                if not items:
                    print("No revisions found.")
                for item in items:
                    print(
                        f"Revision {item.revision_number}: {item.revision_id} | "
                        f"{item.created_at.isoformat()} | {item.title}"
                    )
                return 0
            if args.revision_command == "export":
                item = service.get_revision(args.revision_id)
                if item is None:
                    print("Revision not found.", file=sys.stderr)
                    return 1
                result = export_revision(item, args.output)
                print("Revision exported successfully.")
                print(f"Revision ID: {result.revision_id}")
                print(f"Output directory: {result.output_directory}")
                for filename, checksum in result.checksums:
                    print(f"SHA-256 {filename}: {checksum}")
                return 0
            if args.revision_command == "show":
                item = service.get_revision(args.revision_id)
                if item is None:
                    print("Revision not found.", file=sys.stderr)
                    return 1
                print(f"Revision: {item.revision_number}")
                print(f"Revision ID: {item.revision_id}")
                print(f"Document ID: {item.document_id}")
                print(f"Title: {item.title}")
                print(f"Language: {item.language}")
                print(f"Type: {item.document_type.value}")
                print(f"Change note: {item.change_note or '-'}")
                print(f"Created At: {item.created_at.isoformat()}")
                if item.evidence_snapshot_version == 0:
                    print(
                        "Evidence/bibliography snapshot: unavailable "
                        "(revision predates snapshot support)"
                    )
                else:
                    print(
                        f"Evidence snapshot version: {item.evidence_snapshot_version}"
                    )
                    print(f"Bibliography sources: {len(item.bibliography)}")
                    for source in item.bibliography:
                        print(
                            f"  Source {source.source_id}: {source.title} "
                            f"[{source.source_type}]"
                        )
                        authors = ", ".join(source.authors) or "Unknown author"
                        print(f"    Authors: {authors}")
                        print(f"    Publisher: {source.publisher or '-'}")
                        print(f"    Publication date: {source.publication_date or '-'}")
                        print(f"    DOI: {source.doi or '-'}")
                        print(f"    URL: {source.url or '-'}")
                        print(f"    Language: {source.language or '-'}")
                        print(f"    Abstract: {source.abstract or '-'}")
                        accessed_at = (
                            source.accessed_at.isoformat()
                            if source.accessed_at
                            else "-"
                        )
                        print(f"    Accessed at: {accessed_at}")
                        print(
                            "    Source created at: "
                            f"{source.source_created_at.isoformat()}"
                        )
                        print(
                            "    Source updated at: "
                            f"{source.source_updated_at.isoformat()}"
                        )
                for section in item.sections:
                    print(
                        f"\n[{section.position}] {section.title} "
                        f"({section.section_key})"
                    )
                    print(section.body)
                    for citation in section.citations:
                        print(
                            f"  Citation {citation.original_citation_id}: "
                            f"{citation.claim_statement} | "
                            f"Locator: {citation.locator or '-'} | "
                            f"Note: {citation.note or '-'}"
                        )
                        for evidence in citation.evidence:
                            print(
                                f"    Evidence {evidence.original_evidence_id}: "
                                f"{evidence.relationship} | "
                                f"Source: {evidence.source_id} | "
                                f"Location: {evidence.location or '-'}"
                            )
                            print(f"      Excerpt: {evidence.excerpt_text or '-'}")
                            print(f"      Notes: {evidence.notes or '-'}")
                return 0
            changes = service.compare_revisions(args.revision_a_id, args.revision_b_id)
            if not changes:
                print("No structural changes.")
                return 0
            for change in changes:
                section_key = change.section_key
                location = f" section={section_key}" if section_key else ""
                item_key = f" item={change.item_key}" if change.item_key else ""
                fields = f" fields={','.join(change.fields)}" if change.fields else ""
                print(f"{change.entity} {change.action}{location}{item_key}{fields}")
            return 0
        if action == "section":
            if args.section_command == "update":
                if not any(
                    (
                        args.title is not None,
                        args.body is not None,
                        args.position is not None,
                    )
                ):
                    print(
                        "Error updating section: provide at least one field to change.",
                        file=sys.stderr,
                    )
                    return 2
                item = service.update_section(
                    args.section_id,
                    title=args.title,
                    body=args.body,
                    position=args.position,
                )
                print(
                    "Section updated successfully.\n"
                    f"Section ID: {item.section_id}\n"
                    f"Title: {item.title}\n"
                    f"Position: {item.position}"
                )
                return 0
            if args.section_command == "add":
                item = service.add_section(
                    args.document_id,
                    args.section_key,
                    args.title,
                    position=args.position,
                )
                print(f"Section created successfully.\nSection ID: {item.section_id}")
                return 0
            items = service.list_sections(args.document_id)
            for item in items:
                print(
                    f"{item.position}: {item.title} "
                    f"[{item.section_key}] ({item.section_id})"
                )
            if not items:
                print("No sections found.")
            return 0
        if action == "citation":
            if args.citation_command == "attach":
                item = service.attach(
                    args.section_id,
                    args.claim_id,
                    locator=args.locator,
                    note=args.note,
                    position=args.position,
                )
                print(
                    f"Citation attached successfully.\nCitation ID: {item.citation_id}"
                )
                return 0
            if args.citation_command == "detach":
                if service.detach(args.citation_id):
                    print("Citation detached successfully.")
                    return 0
                print("Citation not found.", file=sys.stderr)
                return 1
            items = service.list_citations(args.section_id)
            for item in items:
                print(
                    f"{item.position}: Claim {item.claim_id} | "
                    f"Locator: {item.locator or '-'} | "
                    f"Citation ID: {item.citation_id}"
                )
            if not items:
                print("No citations found.")
            return 0
        if action == "bibliography":
            sources = service.bibliography(args.document_id)
            if sources is None:
                print("Document not found.", file=sys.stderr)
                return 1
            for index, source in enumerate(sources, start=1):
                authors = ", ".join(source.authors) or "Unknown author"
                print(
                    (
                        f"{index}. {authors}. {source.title}. "
                        f"{source.publisher or source.source_type.value}. "
                        f"{source.publication_date or ''}"
                    ).strip()
                )
            if not sources:
                print("No bibliography sources found.")
            return 0
        if action == "validate":
            findings = service.validate(args.document_id)
            if findings is None:
                print("Document not found.", file=sys.stderr)
                return 1
            if not findings:
                print("Document structure is valid; no integrity findings.")
                return 0
            for finding in findings:
                print(f"[{finding.severity.upper()}] {finding.code}: {finding.message}")
            return 0
    except (OSError, TypeError, ValueError, LookupError) as exc:
        print(f"Document operation failed: {exc}", file=sys.stderr)
        return 2
    return 2
