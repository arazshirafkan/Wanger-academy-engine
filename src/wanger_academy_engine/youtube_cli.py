"""Command-line interface for offline YouTube release packaging."""
import argparse
import json
import sys
from pathlib import Path

from wanger_academy_engine.youtube_packaging import build_release_package


def add_youtube_parser(commands: argparse._SubParsersAction) -> None:
    youtube = commands.add_parser("youtube", help="prepare and review YouTube releases")
    actions = youtube.add_subparsers(dest="youtube_command", required=True)
    package = actions.add_parser("package", help="build an offline release package")
    package.add_argument("render_manifest", type=Path)
    package.add_argument("video", type=Path)
    package.add_argument("--metadata", type=Path, required=True, help="UTF-8 JSON metadata file")
    package.add_argument("--output", type=Path, required=True, help="new output directory")
    package.add_argument("--thumbnail", type=Path)
    package.add_argument("--subtitles", type=Path)


def handle_youtube_command(args: argparse.Namespace) -> int:
    try:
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
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(f"YouTube packaging error: {exc}", file=sys.stderr)
        return 2
