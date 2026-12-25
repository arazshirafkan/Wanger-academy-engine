"""CLI for deterministic render-manifest creation and local FFmpeg execution."""

import argparse
from pathlib import Path
from uuid import UUID

from wanger_academy_engine.infrastructure import open_file_store
from wanger_academy_engine.motion_graphics import load_motion_timeline
from wanger_academy_engine.rendering import (
    build_render_manifest,
    execute_render_manifest,
    save_render_manifest,
)
from wanger_academy_engine.storage import default_database_path


def add_render_parser(commands: argparse._SubParsersAction) -> None:
    render = commands.add_parser(
        "render", help="plan and render a local MP4 from approved production inputs"
    )
    actions = render.add_subparsers(dest="render_command", required=True)

    plan = actions.add_parser(
        "plan", help="create a reproducible manifest without rendering media"
    )
    plan.add_argument("storyboard_id", type=UUID)
    plan.add_argument("narration_track_id", type=UUID)
    plan.add_argument("audio_asset_id", type=UUID)
    plan.add_argument("--output", type=Path, required=True, help="new .mp4 output path")
    plan.add_argument(
        "--manifest",
        type=Path,
        help="new manifest path (defaults to OUTPUT.render.json)",
    )
    plan.add_argument("--width", type=int, default=1920)
    plan.add_argument("--height", type=int, default=1080)
    plan.add_argument("--fps", type=int, default=30)
    plan.add_argument(
        "--motion-timeline", type=Path, help="validated motion timeline JSON file"
    )

    run = actions.add_parser(
        "run", help="execute a verified render manifest with local FFmpeg"
    )
    run.add_argument("manifest", type=Path)
    run.add_argument("--ffmpeg", default="ffmpeg")
    run.add_argument("--timeout-seconds", type=int, default=3600)
    run.add_argument("--threads", type=int, default=2)


def handle_render_command(args: argparse.Namespace) -> int:
    try:
        media_store = open_file_store(args.database or default_database_path())
        if args.render_command == "plan":
            manifest = build_render_manifest(
                args.database,
                args.storyboard_id,
                args.narration_track_id,
                args.audio_asset_id,
                args.output,
                width=args.width,
                height=args.height,
                fps=args.fps,
                motion_timeline=(
                    load_motion_timeline(args.motion_timeline)
                    if args.motion_timeline
                    else None
                ),
                media_store=media_store,
            )
            manifest_path = args.manifest or args.output.with_suffix(".render.json")
            saved = save_render_manifest(manifest, manifest_path)
            print(f"Render manifest: {saved}")
            print(f"Manifest SHA-256: {manifest['manifest_sha256']}")
            print(f"Scenes: {len(manifest['scenes'])}")
            print(f"Duration: {manifest['duration_ms']} ms")
            print(f"Output: {manifest['output_path']}")
            print("No media was rendered or modified.")
            return 0

        output = execute_render_manifest(
            args.manifest,
            ffmpeg_executable=args.ffmpeg,
            timeout_seconds=args.timeout_seconds,
            threads=args.threads,
            media_store=media_store,
        )
        print(f"Video rendered: {output}")
        print(f"Size: {output.stat().st_size} bytes")
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Render error: {exc}")
        return 2
