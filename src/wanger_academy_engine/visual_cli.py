"""CLI for storyboards and visual asset provenance."""

import argparse
from uuid import UUID

from wanger_academy_engine.visual_models import RightsStatus, VisualAssetType
from wanger_academy_engine.visual_repositories import VisualRepository
from wanger_academy_engine.visual_services import VisualPlanningService


def add_visual_parser(commands: argparse._SubParsersAction) -> None:
    visual = commands.add_parser(
        "visual", help="plan scenes and track visual assets and rights"
    )
    actions = visual.add_subparsers(dest="visual_command", required=True)

    asset = actions.add_parser("asset", help="manage project visual assets")
    asset_actions = asset.add_subparsers(dest="asset_command", required=True)
    add = asset_actions.add_parser(
        "add", help="register an asset without copying its file"
    )
    add.add_argument("project_id", type=UUID)
    add.add_argument("title")
    add.add_argument(
        "--type",
        dest="asset_type",
        choices=[item.value for item in VisualAssetType],
        required=True,
    )
    add.add_argument("--source-uri")
    add.add_argument("--local-path")
    add.add_argument("--sha256")
    add.add_argument("--creator")
    add.add_argument("--rights-holder")
    add.add_argument("--license")
    add.add_argument("--license-url")
    add.add_argument("--attribution")
    add.add_argument(
        "--rights-status",
        choices=[item.value for item in RightsStatus],
        default=RightsStatus.PENDING.value,
    )
    add.add_argument("--notes")

    listing = asset_actions.add_parser("list", help="list project assets")
    listing.add_argument("project_id", type=UUID)
    rights = asset_actions.add_parser("rights", help="record a human rights review")
    rights.add_argument("asset_id", type=UUID)
    rights.add_argument("status", choices=[item.value for item in RightsStatus])
    rights.add_argument("--note", required=True)

    storyboard = actions.add_parser("storyboard", help="manage script storyboards")
    storyboard_actions = storyboard.add_subparsers(
        dest="storyboard_command", required=True
    )
    create = storyboard_actions.add_parser(
        "create", help="create a storyboard from an approved script"
    )
    create.add_argument("script_id", type=UUID)
    create.add_argument("title")
    show = storyboard_actions.add_parser("show", help="show storyboard scenes")
    show.add_argument("storyboard_id", type=UUID)
    readiness = storyboard_actions.add_parser(
        "readiness", help="check storyboard and asset rights readiness"
    )
    readiness.add_argument("storyboard_id", type=UUID)

    scene = actions.add_parser("scene", help="manage storyboard scenes")
    scene_actions = scene.add_subparsers(dest="scene_command", required=True)
    scene_add = scene_actions.add_parser(
        "add", help="add a visual scene linked to a script section"
    )
    scene_add.add_argument("storyboard_id", type=UUID)
    scene_add.add_argument("section_id", type=UUID)
    scene_add.add_argument("scene_key")
    scene_add.add_argument("title")
    scene_add.add_argument("--visual-brief", required=True)
    scene_add.add_argument("--shot-type", default="unspecified")
    scene_add.add_argument("--animation-brief")
    scene_add.add_argument("--narration-cue")
    scene_add.add_argument("--position", type=int, default=0)

    attach = scene_actions.add_parser("attach-asset", help="attach an asset to a scene")
    attach.add_argument("scene_id", type=UUID)
    attach.add_argument("asset_id", type=UUID)
    attach.add_argument("--role", default="primary")
    attach.add_argument("--notes")

    link = scene_actions.add_parser("link-claim", help="link a cited claim to a scene")
    link.add_argument("scene_id", type=UUID)
    link.add_argument("claim_id", type=UUID)


def handle_visual_command(args: argparse.Namespace) -> int:
    service = VisualPlanningService(VisualRepository(args.database))
    try:
        if args.visual_command == "asset":
            if args.asset_command == "add":
                item = service.register_asset(
                    args.project_id,
                    title=args.title,
                    asset_type=VisualAssetType(args.asset_type),
                    source_uri=args.source_uri,
                    local_path=args.local_path,
                    sha256=args.sha256,
                    creator=args.creator,
                    rights_holder=args.rights_holder,
                    license_name=args.license,
                    license_url=args.license_url,
                    attribution_text=args.attribution,
                    rights_status=RightsStatus(args.rights_status),
                    notes=args.notes,
                )
                print(f"Visual asset registered: {item.asset_id}")
                print(f"Rights status: {item.rights_status.value}")
                print("File bytes were not copied or uploaded.")
                return 0
            if args.asset_command == "list":
                for item in service.list_assets(args.project_id):
                    print(
                        f"{item.asset_id} | {item.asset_type.value} | "
                        f"{item.rights_status.value} | {item.title}"
                    )
                return 0
            item = service.set_rights(
                args.asset_id, RightsStatus(args.status), note=args.note
            )
            print(f"Rights status updated: {item.rights_status.value}")
            return 0

        if args.visual_command == "storyboard":
            if args.storyboard_command == "create":
                item = service.create_storyboard(args.script_id, args.title)
                print(f"Storyboard created: {item.storyboard_id}")
                print(f"Language: {item.language}")
                return 0
            if args.storyboard_command == "show":
                item = service.get_storyboard(args.storyboard_id)
                if item is None:
                    print("Storyboard not found.")
                    return 1
                print(
                    f"Storyboard: {item.title} | {item.language} | "
                    f"{item.status.value}"
                )
                for scene in service.list_scenes(item.storyboard_id):
                    print(
                        f"{scene.position}. {scene.scene_key}: {scene.title} "
                        f"[{scene.shot_type}]"
                    )
                return 0
            findings = service.readiness(args.storyboard_id)
            if not findings:
                print("No readiness findings.")
                return 0
            for finding in findings:
                print(
                    f"{finding['severity']} | {finding['code']} | "
                    f"{finding['message']}"
                )
            return (
                1
                if any(item["severity"] == "blocker" for item in findings)
                else 0
            )

        if args.visual_command == "scene":
            if args.scene_command == "add":
                item = service.add_scene(
                    args.storyboard_id,
                    args.section_id,
                    scene_key=args.scene_key,
                    title=args.title,
                    visual_brief=args.visual_brief,
                    shot_type=args.shot_type,
                    animation_brief=args.animation_brief,
                    narration_cue=args.narration_cue,
                    position=args.position,
                )
                print(f"Scene created: {item.scene_id}")
                return 0
            if args.scene_command == "attach-asset":
                service.attach_asset(
                    args.scene_id,
                    args.asset_id,
                    role=args.role,
                    notes=args.notes,
                )
                print("Asset attached to scene.")
                return 0
            service.link_claim(args.scene_id, args.claim_id)
            print("Claim linked to scene.")
            return 0
    except (LookupError, ValueError) as exc:
        print(f"Error: {exc}")
        return 2
    return 2
