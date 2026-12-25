"""Command-line interface for offline YouTube release packaging."""

import argparse
import json
import sys
from pathlib import Path

from wanger_academy_engine.storage import default_database_path
from wanger_academy_engine.youtube_packaging import build_release_package
from wanger_academy_engine.youtube_publishing import (
    GoogleYouTubeProvider,
    PublishingError,
    get_upload_state,
    start_upload,
    upload_state_database_path,
)


def add_youtube_parser(commands: argparse._SubParsersAction) -> None:
    youtube = commands.add_parser("youtube", help="prepare and review YouTube releases")
    actions = youtube.add_subparsers(dest="youtube_command", required=True)
    package = actions.add_parser("package", help="build an offline release package")
    package.add_argument("render_manifest", type=Path)
    package.add_argument("video", type=Path)
    package.add_argument(
        "--metadata", type=Path, required=True, help="UTF-8 JSON metadata file"
    )
    package.add_argument(
        "--output", type=Path, required=True, help="new output directory"
    )
    package.add_argument("--thumbnail", type=Path)
    package.add_argument("--subtitles", type=Path)
    upload = actions.add_parser("upload", help="upload an approved package to YouTube")
    upload_actions = upload.add_subparsers(dest="upload_command", required=True)
    state_db_help = "upload-state database (default: DATABASE.youtube.sqlite3)"
    start = upload_actions.add_parser("start", help="start or resume an upload")
    start.add_argument("package", type=Path)
    start.add_argument("--client-secrets", type=Path, required=True)
    start.add_argument("--state-db", type=Path, help=state_db_help)
    start.add_argument(
        "--visibility",
        choices=("private", "unlisted", "public"),
        default="private",
    )
    start.add_argument(
        "--approve",
        action="store_true",
        help="explicitly approve this release and visibility",
    )
    start.add_argument(
        "--account-key", default="default", help="OS keyring account label"
    )
    start.add_argument(
        "--schedule-at",
        help="future RFC3339 publication time; upload remains private until then",
    )
    start.add_argument(
        "--upload-captions",
        action="store_true",
        help="also upload subtitle tracks (requires broader YouTube permission)",
    )
    status = upload_actions.add_parser(
        "status", help="inspect local upload state without contacting YouTube"
    )
    status.add_argument("package", type=Path)
    status.add_argument("--state-db", type=Path, help=state_db_help)


def handle_youtube_command(args: argparse.Namespace) -> int:
    try:
        if args.youtube_command == "upload":
            state_db = args.state_db or upload_state_database_path(
                args.database or default_database_path()
            )
            if args.upload_command == "status":
                state = get_upload_state(args.package, state_db)
                if state is None:
                    print("Upload status: not started")
                    return 0
                print(f"Upload status: {state.status}")
                print(f"YouTube video ID: {state.video_id}")
                print(f"Bytes uploaded: {state.bytes_uploaded}")
                print(f"Visibility: {state.visibility}")
                print(f"Scheduled at: {state.scheduled_at}")
                return 0
            if args.upload_command != "start":
                return 2
            if not args.approve:
                raise ValueError("upload requires the explicit --approve flag")
            if args.client_secrets.is_symlink() or not args.client_secrets.is_file():
                raise ValueError(
                    "OAuth client secrets must be an existing regular, non-symlink file"
                )
            credentials = GoogleYouTubeProvider.authenticate(
                str(args.client_secrets),
                args.account_key,
                include_captions=args.upload_captions,
            )
            provider = GoogleYouTubeProvider(
                credentials, upload_captions=args.upload_captions
            )
            state = start_upload(
                args.package,
                state_db,
                provider,
                approved=True,
                visibility=args.visibility,
                schedule_at=args.schedule_at,
            )
            print(f"Upload status: {state.status}")
            print(f"YouTube video ID: {state.video_id}")
            return 0 if state.status == "uploaded" else 2
        if args.youtube_command != "package":
            return 2
        if args.metadata.is_symlink() or not args.metadata.is_file():
            raise ValueError("metadata must be an existing regular, non-symlink file")
        if args.metadata.stat().st_size > 2 * 1024 * 1024:
            raise ValueError("metadata JSON exceeds the 2 MiB limit")
        metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
        output = build_release_package(
            args.render_manifest,
            args.video,
            metadata,
            args.output,
            thumbnail_path=args.thumbnail,
            subtitle_path=args.subtitles,
        )
        print(f"Release package created: {output}")
        print("Visibility: private (not uploaded or published)")
        print("Human review required: REVIEW.md")
        return 0
    except (
        OSError,
        ValueError,
        TypeError,
        json.JSONDecodeError,
        PublishingError,
    ) as exc:
        print(f"YouTube packaging error: {exc}", file=sys.stderr)
        return 2
