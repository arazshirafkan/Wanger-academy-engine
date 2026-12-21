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
    claim = commands.add_parser(
        "claim", help="manage factual and technical claims"
    )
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

    evidence = actions.add_parser("evidence", help="manage claim evidence")
    evidence_actions = evidence.add_subparsers(
        dest="evidence_command", required=True
    )
    attach = evidence_actions.add_parser(
        "attach", help="attach a source to a claim"
    )
    attach.add_argument("claim_id", type=UUID)
    attach.add_argument("source_id", type=UUID)
    attach.add_argument(
        "--relationship",
        required=True,
        choices=[item.value for item in EvidenceRelationship],
    )
    attach.add_argument("--location")
    attach.add_argument("--notes")
    detach = evidence_actions.add_parser(
        "detach", help="remove a claim-source relationship"
    )
    detach.add_argument("claim_id", type=UUID)
    detach.add_argument("source_id", type=UUID)
    listing = evidence_actions.add_parser(
        "list", help="list a claim's evidence"
    )
    listing.add_argument("claim_id", type=UUID)

    project = actions.add_parser(
        "project", help="manage claims attached to projects"
    )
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
    project_list = project_actions.add_parser(
        "list", help="list a project's claims"
    )
    project_list.add_argument("project_id", type=UUID)


def handle_claim_command(arguments: argparse.Namespace) -> int:
    service = ClaimService(ClaimRepository(arguments.database))
    action = arguments.claim_command

    if action == "add":
        try:
            claim = service.create_claim(
                arguments.statement, context=arguments.context
            )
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
        print(
            "Evidence Summary: "
            f"{service.evidence_summary(claim.claim_id).value}"
        )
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
        if arguments.evidence_command == "attach":
            try:
                item = service.attach_evidence(
                    arguments.claim_id,
                    arguments.source_id,
                    relationship=EvidenceRelationship(arguments.relationship),
                    location=arguments.location,
                    notes=arguments.notes,
                )
            except (
                ClaimNotFoundError,
                ClaimSourceNotFoundError,
                TypeError,
                ValueError,
            ) as exc:
                print(f"Error attaching evidence: {exc}", file=sys.stderr)
                return 1
            print("Claim evidence attached successfully.")
            print(f"Claim ID: {item.claim_id}")
            print(f"Source ID: {item.source_id}")
            print(f"Relationship: {item.relationship.value}")
            return 0
        if arguments.evidence_command == "detach":
            if service.detach_evidence(
                arguments.claim_id, arguments.source_id
            ):
                print("Claim evidence detached successfully.")
                return 0
            print("Claim evidence relationship not found.", file=sys.stderr)
            return 1
        try:
            items = service.list_evidence(arguments.claim_id)
        except ClaimNotFoundError as exc:
            print(f"Error listing evidence: {exc}", file=sys.stderr)
            return 1
        if not items:
            print("No evidence linked to this claim.")
            return 0
        for item in items:
            print(f"Source ID: {item.source_id}")
            print(f"Relationship: {item.relationship.value}")
            print(f"Location: {item.location or '-'}")
            print(f"Notes: {item.notes or '-'}")
            print()
        print(
            "Evidence Summary: "
            f"{service.evidence_summary(arguments.claim_id).value}"
        )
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
        if service.detach_from_project(
            arguments.project_id, arguments.claim_id
        ):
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
