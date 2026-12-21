"""CLI parser and command handler for claim management."""

import argparse
import sys
from dataclasses import replace
from uuid import UUID

from wanger_academy_engine.claim_models import EvidenceRelationship
from wanger_academy_engine.claim_repositories import ClaimRepository
from wanger_academy_engine.claim_services import (
    ClaimNotFoundError,
    ClaimProjectNotFoundError,
    ClaimService,
    ClaimSourceNotFoundError,
)


def add_claim_parser(commands: argparse._SubParsersAction) -> None:
    claim = commands.add_parser("claim", help="manage factual and technical claims")
    actions = claim.add_subparsers(dest="claim_command", required=True)

    add = actions.add_parser("add", help="record a claim")
    add.add_argument("statement")
    add.add_argument("--context")

    show = actions.add_parser("show", help="show a claim and its evidence summary")
    show.add_argument("claim_id", type=UUID)

    update = actions.add_parser("update", help="update a claim")
    update.add_argument("claim_id", type=UUID)
    update.add_argument("--statement")
    update.add_argument("--context")
    update.add_argument("--clear-context", action="store_true")

    search = actions.add_parser("search", help="search claims")
    search.add_argument("query", nargs="?", default="")
    search.add_argument("--limit", type=int, default=50)
    search.add_argument("--offset", type=int, default=0)

    evidence = actions.add_parser("evidence", help="manage claim evidence passages")
    evidence_actions = evidence.add_subparsers(dest="evidence_command", required=True)

    add_evidence = evidence_actions.add_parser(
        "add", aliases=["attach"], help="record a new evidence passage"
    )
    add_evidence.add_argument("claim_id", type=UUID)
    add_evidence.add_argument("source_id", type=UUID)
    add_evidence.add_argument(
        "--relationship",
        required=True,
        choices=[item.value for item in EvidenceRelationship],
    )
    add_evidence.add_argument("--location", default="")
    add_evidence.add_argument("--excerpt")
    add_evidence.add_argument("--notes")

    show_evidence = evidence_actions.add_parser(
        "show", help="show one evidence passage"
    )
    show_evidence.add_argument("evidence_id", type=UUID)

    update_evidence = evidence_actions.add_parser(
        "update", help="update one evidence passage"
    )
    update_evidence.add_argument("evidence_id", type=UUID)
    update_evidence.add_argument(
        "--relationship", choices=[item.value for item in EvidenceRelationship]
    )
    update_evidence.add_argument("--location")
    update_evidence.add_argument("--excerpt")
    update_evidence.add_argument("--notes")
    update_evidence.add_argument("--clear-location", action="store_true")
    update_evidence.add_argument("--clear-excerpt", action="store_true")
    update_evidence.add_argument("--clear-notes", action="store_true")

    detach = evidence_actions.add_parser("detach", help="remove one evidence passage")
    detach.add_argument("evidence_id", type=UUID)

    listing = evidence_actions.add_parser(
        "list", help="list a claim's evidence passages"
    )
    listing.add_argument("claim_id", type=UUID)
    listing.add_argument(
        "--relationship", choices=[item.value for item in EvidenceRelationship]
    )
    listing.add_argument("--limit", type=int, default=50)
    listing.add_argument("--offset", type=int, default=0)

    source_listing = evidence_actions.add_parser(
        "source-list", help="list evidence passages recorded for a source"
    )
    source_listing.add_argument("source_id", type=UUID)
    source_listing.add_argument("--limit", type=int, default=50)
    source_listing.add_argument("--offset", type=int, default=0)

    summary = evidence_actions.add_parser(
        "summary", help="show descriptive evidence and distinct-source counts"
    )
    summary.add_argument("claim_id", type=UUID)

    project = actions.add_parser("project", help="manage claims attached to projects")
    project_actions = project.add_subparsers(
        dest="claim_project_command", required=True
    )
    project_attach = project_actions.add_parser(
        "attach", help="attach a claim to a project"
    )
    project_attach.add_argument("project_id", type=UUID)
    project_attach.add_argument("claim_id", type=UUID)
    project_attach.add_argument("--notes")
    project_detach = project_actions.add_parser(
        "detach", help="detach a claim from a project"
    )
    project_detach.add_argument("project_id", type=UUID)
    project_detach.add_argument("claim_id", type=UUID)
    project_list = project_actions.add_parser("list", help="list a project's claims")
    project_list.add_argument("project_id", type=UUID)


def handle_claim_command(arguments: argparse.Namespace) -> int:
    service = ClaimService(ClaimRepository(arguments.database))
    action = arguments.claim_command

    if action == "add":
        try:
            claim = service.create_claim(arguments.statement, context=arguments.context)
        except (TypeError, ValueError) as exc:
            print(f"Error creating claim: {exc}", file=sys.stderr)
            return 2
        print("Claim created successfully.")
        print(f"Claim ID: {claim.claim_id}")
        print(f"Statement: {claim.statement}")
        return 0

    if action == "update":
        claim = service.get_claim(arguments.claim_id)
        if claim is None:
            print(f"Claim {arguments.claim_id} not found.", file=sys.stderr)
            return 1
        changes = {}
        if arguments.statement is not None:
            changes["statement"] = arguments.statement
        if arguments.context is not None:
            changes["context"] = arguments.context
        elif arguments.clear_context:
            changes["context"] = None
        if not changes:
            print(
                "Error updating claim: provide at least one field to change.",
                file=sys.stderr,
            )
            return 2
        try:
            updated = service.save_claim(replace(claim, **changes))
        except (TypeError, ValueError) as exc:
            print(f"Error updating claim: {exc}", file=sys.stderr)
            return 2
        print("Claim updated successfully.")
        print(f"Claim ID: {updated.claim_id}")
        print(f"Statement: {updated.statement}")
        return 0

    if action == "show":
        claim = service.get_claim(arguments.claim_id)
        if claim is None:
            print(f"Claim {arguments.claim_id} not found.", file=sys.stderr)
            return 1
        print(f"Claim ID: {claim.claim_id}")
        print(f"Statement: {claim.statement}")
        print(f"Context: {claim.context or '-'}")
        print(f"Evidence Summary: {service.evidence_summary(claim.claim_id).value}")
        print(f"Created At: {claim.created_at.isoformat()}")
        print(f"Updated At: {claim.updated_at.isoformat()}")
        return 0

    if action == "search":
        try:
            claims = service.search_claims(
                arguments.query,
                limit=arguments.limit,
                offset=arguments.offset,
            )
        except (TypeError, ValueError) as exc:
            print(f"Error searching claims: {exc}", file=sys.stderr)
            return 2
        if not claims:
            print("No claims found.")
            return 0
        for claim in claims:
            print(f"Statement: {claim.statement}")
            print(f"Claim ID: {claim.claim_id}")
            print()
        return 0

    if action == "evidence":
        command = arguments.evidence_command
        if command in ("add", "attach"):
            try:
                item = service.add_evidence_passage(
                    arguments.claim_id,
                    arguments.source_id,
                    relationship=EvidenceRelationship(arguments.relationship),
                    location=arguments.location,
                    excerpt_text=arguments.excerpt,
                    notes=arguments.notes,
                )
            except (
                ClaimNotFoundError,
                ClaimSourceNotFoundError,
                TypeError,
                ValueError,
            ) as exc:
                print(f"Error adding evidence passage: {exc}", file=sys.stderr)
                return 1
            print("Evidence passage recorded successfully.")
            print(f"Evidence ID: {item.evidence_id}")
            print(f"Claim ID: {item.claim_id}")
            print(f"Source ID: {item.source_id}")
            print(f"Relationship: {item.relationship.value}")
            print(f"Location: {item.location or '-'}")
            return 0

        if command == "show":
            item = service.get_evidence_passage(arguments.evidence_id)
            if item is None:
                print(
                    f"Evidence passage {arguments.evidence_id} not found.",
                    file=sys.stderr,
                )
                return 1
            print(f"Evidence ID: {item.evidence_id}")
            print(f"Claim ID: {item.claim_id}")
            print(f"Source ID: {item.source_id}")
            print(f"Relationship: {item.relationship.value}")
            print(f"Location: {item.location or '-'}")
            print(f"Excerpt: {item.excerpt_text or '-'}")
            print(f"Notes: {item.notes or '-'}")
            print(f"Added At: {item.added_at.isoformat()}")
            print(f"Updated At: {item.updated_at.isoformat()}")
            return 0

        if command == "update":
            for value, clear, name in (
                (arguments.location, arguments.clear_location, "location"),
                (arguments.excerpt, arguments.clear_excerpt, "excerpt"),
                (arguments.notes, arguments.clear_notes, "notes"),
            ):
                if value is not None and clear:
                    print(
                        f"Error updating evidence: --{name} and --clear-{name} "
                        "cannot be combined.",
                        file=sys.stderr,
                    )
                    return 2
            changes = {}
            if arguments.relationship is not None:
                changes["relationship"] = EvidenceRelationship(arguments.relationship)
            if arguments.location is not None:
                changes["location"] = arguments.location
            elif arguments.clear_location:
                changes["location"] = ""
            if arguments.excerpt is not None:
                changes["excerpt_text"] = arguments.excerpt
            elif arguments.clear_excerpt:
                changes["excerpt_text"] = None
            if arguments.notes is not None:
                changes["notes"] = arguments.notes
            elif arguments.clear_notes:
                changes["notes"] = None
            if not changes:
                print(
                    "Error updating evidence: provide at least one change.",
                    file=sys.stderr,
                )
                return 2
            try:
                item = service.update_evidence_passage(arguments.evidence_id, **changes)
            except (TypeError, ValueError, LookupError) as exc:
                print(f"Error updating evidence: {exc}", file=sys.stderr)
                return 1
            print("Evidence passage updated successfully.")
            print(f"Evidence ID: {item.evidence_id}")
            print(f"Updated At: {item.updated_at.isoformat()}")
            return 0

        if command == "detach":
            if service.detach_evidence_passage(arguments.evidence_id):
                print("Evidence passage detached successfully.")
                return 0
            print("Evidence passage not found.", file=sys.stderr)
            return 1

        if command == "source-list":
            try:
                items = service.list_evidence_passages_for_source(
                    arguments.source_id, limit=arguments.limit, offset=arguments.offset
                )
            except (TypeError, ValueError) as exc:
                print(f"Error listing source evidence: {exc}", file=sys.stderr)
                return 2
        elif command == "summary":
            try:
                items = []
                offset = 0
                while True:
                    batch = service.list_evidence_passages(
                        arguments.claim_id, limit=500, offset=offset
                    )
                    items.extend(batch)
                    if len(batch) < 500:
                        break
                    offset += len(batch)
                summary_value = service.evidence_summary(arguments.claim_id)
            except ClaimNotFoundError as exc:
                print(f"Error summarizing evidence: {exc}", file=sys.stderr)
                return 1
            print(f"Evidence Summary: {summary_value.value}")
            print(f"Passage Count: {len(items)}")
            print(f"Source Count: {len({item.source_id for item in items})}")
            print(
                "Counts describe recorded passages and sources, not truth or "
                "independent corroboration."
            )
            return 0
        else:
            try:
                items = service.list_evidence_passages(
                    arguments.claim_id,
                    relationship=(
                        EvidenceRelationship(arguments.relationship)
                        if arguments.relationship
                        else None
                    ),
                    limit=arguments.limit,
                    offset=arguments.offset,
                )
            except (ClaimNotFoundError, TypeError, ValueError) as exc:
                print(f"Error listing evidence: {exc}", file=sys.stderr)
                return 1

        if not items:
            print("No evidence passages found.")
            return 0
        for item in items:
            print(f"Evidence ID: {item.evidence_id}")
            print(f"Claim ID: {item.claim_id}")
            print(f"Source ID: {item.source_id}")
            print(f"Relationship: {item.relationship.value}")
            print(f"Location: {item.location or '-'}")
            print(f"Excerpt Present: {'yes' if item.excerpt_text else 'no'}")
            print(f"Notes: {item.notes or '-'}")
            print()
        print(f"Passage Count: {len(items)}")
        print(f"Source Count: {len({item.source_id for item in items})}")
        return 0

    if arguments.claim_project_command == "attach":
        try:
            item = service.attach_to_project(
                arguments.project_id,
                arguments.claim_id,
                notes=arguments.notes,
            )
        except (
            ClaimNotFoundError,
            ClaimProjectNotFoundError,
            TypeError,
            ValueError,
        ) as exc:
            print(f"Error attaching claim: {exc}", file=sys.stderr)
            return 1
        print("Claim attached to project successfully.")
        print(f"Project ID: {item.project_id}")
        print(f"Claim ID: {item.claim_id}")
        return 0
    if arguments.claim_project_command == "detach":
        if service.detach_from_project(arguments.project_id, arguments.claim_id):
            print("Claim detached from project successfully.")
            return 0
        print("Project-claim association not found.", file=sys.stderr)
        return 1
    items = service.list_for_project(arguments.project_id)
    if not items:
        print("No claims attached to this project.")
        return 0
    for item in items:
        claim = service.get_claim(item.claim_id)
        print(f"Statement: {claim.statement if claim else '[missing claim]'}")
        print(f"Claim ID: {item.claim_id}")
        print(f"Notes: {item.notes or '-'}")
        print()
    return 0
