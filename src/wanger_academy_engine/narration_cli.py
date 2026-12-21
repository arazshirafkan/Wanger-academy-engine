"""CLI commands for narration, pronunciation review, and subtitle export."""

import argparse
import sys
from pathlib import Path
from uuid import UUID

from wanger_academy_engine.narration_models import (
    NarrationStatus,
    PronunciationNotation,
)
from wanger_academy_engine.narration_repositories import NarrationRepository
from wanger_academy_engine.narration_services import NarrationService


def add_narration_parser(commands: argparse._SubParsersAction) -> None:
    narration = commands.add_parser(
        "narration", help="prepare narration, pronunciation, timing, and subtitles"
    )
    actions = narration.add_subparsers(dest="narration_command", required=True)

    track = actions.add_parser("track", help="manage revision-bound narration tracks")
    track_actions = track.add_subparsers(dest="track_command", required=True)
    create = track_actions.add_parser(
        "create", help="create a narration snapshot from an approved script revision"
    )
    create.add_argument("revision_id", type=UUID)
    create.add_argument("--words-per-minute", type=int, default=130)
    listing = track_actions.add_parser(
        "list", help="list narration tracks for a project"
    )
    listing.add_argument("project_id", type=UUID)
    show = track_actions.add_parser("show", help="show narration segments")
    show.add_argument("track_id", type=UUID)
    readiness = track_actions.add_parser(
        "readiness", help="check narration, pronunciation, and subtitle timing"
    )
    readiness.add_argument("track_id", type=UUID)
    status = track_actions.add_parser("status", help="change narration review status")
    status.add_argument("track_id", type=UUID)
    status.add_argument("status", choices=[item.value for item in NarrationStatus])
    status.add_argument("--note")

    timing = actions.add_parser("timing", help="adjust subtitle cue timing")
    timing_actions = timing.add_subparsers(dest="timing_command", required=True)
    timing_set = timing_actions.add_parser(
        "set", help="set a cue time range in milliseconds"
    )
    timing_set.add_argument("segment_id", type=UUID)
    timing_set.add_argument("--start-ms", type=int, required=True)
    timing_set.add_argument("--end-ms", type=int, required=True)
    timing_set.add_argument("--note")

    pronunciation = actions.add_parser(
        "pronunciation", help="manage project pronunciation dictionaries"
    )
    pronunciation_actions = pronunciation.add_subparsers(
        dest="pronunciation_command", required=True
    )
    pron_add = pronunciation_actions.add_parser(
        "add", help="add a pending pronunciation"
    )
    pron_add.add_argument("project_id", type=UUID)
    pron_add.add_argument("language", choices=("en", "fa"))
    pron_add.add_argument("term")
    pron_add.add_argument("pronunciation")
    pron_add.add_argument(
        "--notation",
        choices=[item.value for item in PronunciationNotation],
        default=PronunciationNotation.IPA.value,
    )
    pron_add.add_argument("--notes")
    pron_list = pronunciation_actions.add_parser("list", help="list dictionary entries")
    pron_list.add_argument("project_id", type=UUID)
    pron_list.add_argument("--language", choices=("en", "fa"))
    track_list = pronunciation_actions.add_parser(
        "track-list", help="list pronunciation snapshots captured by a narration track"
    )
    track_list.add_argument("track_id", type=UUID)
    pron_update = pronunciation_actions.add_parser(
        "update", help="update pronunciation and reset its review status"
    )
    pron_update.add_argument("entry_id", type=UUID)
    pron_update.add_argument("--pronunciation", required=True)
    pron_update.add_argument(
        "--notation", choices=[item.value for item in PronunciationNotation]
    )
    pron_update.add_argument("--notes")
    pron_review = pronunciation_actions.add_parser(
        "review", help="record human review of a dictionary entry"
    )
    pron_review.add_argument("entry_id", type=UUID)
    pron_review.add_argument("--note", required=True)
    track_review = pronunciation_actions.add_parser(
        "track-review",
        help="review the exact pronunciation captured by a narration track",
    )
    track_review.add_argument("track_id", type=UUID)
    track_review.add_argument("entry_id", type=UUID)
    track_review.add_argument("--note", required=True)

    subtitle = actions.add_parser(
        "subtitle", help="export deterministic subtitle files"
    )
    subtitle_actions = subtitle.add_subparsers(dest="subtitle_command", required=True)
    export = subtitle_actions.add_parser(
        "export", help="export SRT or WebVTT subtitles"
    )
    export.add_argument("track_id", type=UUID)
    export.add_argument("--format", choices=("srt", "vtt"), required=True)
    export.add_argument("--output", type=Path)

    history = actions.add_parser("history", help="show narration review history")
    history.add_argument("track_id", type=UUID)


def handle_narration_command(args: argparse.Namespace) -> int:
    service = NarrationService(NarrationRepository(args.database))
    try:
        if args.narration_command == "track":
            if args.track_command == "create":
                item = service.create_track(
                    args.revision_id, words_per_minute=args.words_per_minute
                )
                print(f"Narration track created: {item.track_id}")
                print(f"Source revision: {item.revision_id}")
                print(f"Language: {item.language}")
                print(f"Words per minute: {item.words_per_minute}")
                print("Subtitle timing is estimated until reviewed against audio.")
                return 0
            if args.track_command == "list":
                items = service.list_tracks(args.project_id)
                if not items:
                    print("No narration tracks found.")
                    return 0
                for item in items:
                    print(
                        f"{item.track_id} | {item.language} | "
                        f"{item.status.value} | revision {item.revision_id}"
                    )
                return 0
            if args.track_command == "show":
                item = service.get_track(args.track_id)
                if item is None:
                    print("Narration track not found.")
                    return 1
                print(f"Track: {item.track_id} | {item.title}")
                print(f"Status: {item.status.value} | Language: {item.language}")
                for segment in service.list_segments(item.track_id):
                    print(
                        f"{segment.position}. {segment.section_key} | "
                        f"{segment.start_ms}-{segment.end_ms} ms | "
                        f"{segment.timing_source} | {segment.text}"
                    )
                return 0
            if args.track_command == "readiness":
                findings = service.readiness(args.track_id)
                if not findings:
                    print("No narration readiness findings.")
                    return 0
                for item in findings:
                    print(f"{item.severity} | {item.code} | {item.message}")
                return 1 if any(item.severity == "blocker" for item in findings) else 0
            item = service.set_status(
                args.track_id, NarrationStatus(args.status), note=args.note
            )
            print(f"Narration status updated: {item.status.value}")
            return 0

        if args.narration_command == "timing":
            item = service.set_timing(
                args.segment_id,
                args.start_ms,
                args.end_ms,
                note=args.note,
            )
            print(
                f"Timing updated: {item.start_ms}-{item.end_ms} ms "
                f"({item.timing_source})."
            )
            return 0

        if args.narration_command == "pronunciation":
            if args.pronunciation_command == "add":
                item = service.add_pronunciation(
                    args.project_id,
                    args.language,
                    args.term,
                    args.pronunciation,
                    notation=PronunciationNotation(args.notation),
                    notes=args.notes,
                )
                print(f"Pronunciation entry created: {item.entry_id}")
                print("Review status: pending")
                return 0
            if args.pronunciation_command == "list":
                items = service.list_pronunciations(
                    args.project_id, language=args.language
                )
                if not items:
                    print("No pronunciation entries found.")
                    return 0
                for item in items:
                    print(
                        f"{item.entry_id} | {item.language} | {item.term} | "
                        f"{item.pronunciation} | {item.notation.value} | "
                        f"{item.review_status.value}"
                    )
                return 0
            if args.pronunciation_command == "track-list":
                items = service.list_track_pronunciations(args.track_id)
                if not items:
                    print("No pronunciation snapshots found.")
                    return 0
                for item in items:
                    print(
                        f"{item.source_entry_id} | {item.term} | "
                        f"{item.pronunciation} | {item.notation.value} | "
                        f"{item.review_status.value}"
                    )
                return 0
            if args.pronunciation_command == "update":
                item = service.update_pronunciation(
                    args.entry_id,
                    args.pronunciation,
                    notation=(
                        PronunciationNotation(args.notation) if args.notation else None
                    ),
                    notes=args.notes,
                )
                print(f"Pronunciation updated: {item.entry_id}")
                print("Review status reset to pending.")
                return 0
            if args.pronunciation_command == "review":
                item = service.review_pronunciation(args.entry_id, note=args.note)
                print(f"Pronunciation reviewed: {item.term}")
                return 0
            service.review_track_pronunciation(
                args.track_id, args.entry_id, note=args.note
            )
            print("Track pronunciation snapshot reviewed.")
            return 0

        if args.narration_command == "subtitle":
            content = service.export_subtitles(
                args.track_id, subtitle_format=args.format
            )
            if args.output is None:
                sys.stdout.write(content)
            else:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(content, encoding="utf-8", newline="\n")
                print(f"Subtitle file written: {args.output}")
            return 0

        for event in service.history(args.track_id):
            print(
                f"{event['occurred_at']} | {event['event_type']} | "
                f"{event['from_status'] or '-'} -> {event['to_status'] or '-'} | "
                f"{event['note'] or '-'}"
            )
        return 0
    except (LookupError, ValueError, TypeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
