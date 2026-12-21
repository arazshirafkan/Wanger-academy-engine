"""CLI commands for document and citation management."""

import argparse
import sys
from uuid import UUID

from wanger_academy_engine.citation_models import DocumentType
from wanger_academy_engine.citation_repositories import CitationRepository
from wanger_academy_engine.citation_services import CitationService
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.repositories import ResearchSourceRepository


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
    section_list = section_actions.add_parser("list", help="list sections")
    section_list.add_argument("document_id", type=UUID)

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
        if action == "section":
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
    except (TypeError, ValueError, LookupError) as exc:
        print(f"Document operation failed: {exc}", file=sys.stderr)
        return 2
    return 2
