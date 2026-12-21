"""Deterministic, offline export of immutable document revision snapshots."""

import ctypes
import errno
import hashlib
import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from wanger_academy_engine.citation_models import (
    DocumentRevision,
    RevisionBibliographySource,
    RevisionCitation,
    RevisionEvidence,
    RevisionSection,
)


class RevisionExportError(ValueError):
    """Raised when a revision cannot be exported without weakening safety."""


@dataclass(frozen=True, slots=True)
class RevisionExportResult:
    """Immutable details about a successfully published revision package."""

    revision_id: UUID
    output_directory: Path
    filenames: tuple[str, ...]
    checksums: tuple[tuple[str, str], ...]


def _uuid(value: UUID) -> str:
    if not isinstance(value, UUID):
        raise RevisionExportError("Revision snapshot contains an invalid UUID.")
    return str(value)


def _timestamp(value: datetime | None, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, datetime):
        raise RevisionExportError("Revision snapshot contains an invalid timestamp.")
    if value.tzinfo is None or value.utcoffset() is None:
        raise RevisionExportError("Revision timestamps must be timezone-aware.")
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace(
        "+00:00", "Z"
    )


def _evidence_dict(item: RevisionEvidence) -> dict[str, object]:
    return {
        "revision_citation_evidence_id": _uuid(
            item.revision_citation_evidence_id
        ),
        "original_evidence_id": _uuid(item.original_evidence_id),
        "source_id": _uuid(item.source_id),
        "relationship": item.relationship,
        "location": item.location,
        "excerpt_text": item.excerpt_text,
        "notes": item.notes,
        "added_at": _timestamp(item.added_at),
        "updated_at": _timestamp(item.updated_at),
    }


def _bibliography_dict(item: RevisionBibliographySource) -> dict[str, object]:
    return {
        "source_id": _uuid(item.source_id),
        "title": item.title,
        "source_type": item.source_type,
        "authors": list(item.authors),
        "publisher": item.publisher,
        "publication_date": item.publication_date,
        "doi": item.doi,
        "url": item.url,
        "language": item.language,
        "abstract": item.abstract,
        "accessed_at": _timestamp(item.accessed_at, nullable=True),
        "source_created_at": _timestamp(item.source_created_at),
        "source_updated_at": _timestamp(item.source_updated_at),
    }


def _citation_dict(item: RevisionCitation) -> dict[str, object]:
    return {
        "revision_citation_id": _uuid(item.revision_citation_id),
        "original_citation_id": _uuid(item.original_citation_id),
        "original_claim_id": _uuid(item.original_claim_id),
        "claim_statement": item.claim_statement,
        "locator": item.locator,
        "note": item.note,
        "position": item.position,
        "evidence": [_evidence_dict(evidence) for evidence in item.evidence],
    }


def _section_dict(item: RevisionSection) -> dict[str, object]:
    return {
        "revision_section_id": _uuid(item.revision_section_id),
        "original_section_id": _uuid(item.original_section_id),
        "section_key": item.section_key,
        "title": item.title,
        "body": item.body,
        "position": item.position,
        "citations": [_citation_dict(citation) for citation in item.citations],
    }


def _revision_dict(revision: DocumentRevision) -> dict[str, object]:
    if revision.evidence_snapshot_version not in (0, 1):
        raise RevisionExportError("Unsupported evidence snapshot version.")
    return {
        "revision_id": _uuid(revision.revision_id),
        "document_id": _uuid(revision.document_id),
        "revision_number": revision.revision_number,
        "title": revision.title,
        "language": revision.language,
        "document_type": revision.document_type.value,
        "change_note": revision.change_note,
        "created_at": _timestamp(revision.created_at),
        "evidence_snapshot_version": revision.evidence_snapshot_version,
        "sections": [_section_dict(section) for section in revision.sections],
        "bibliography": [
            _bibliography_dict(source) for source in revision.bibliography
        ],
    }


def _json_bytes(value: object) -> bytes:
    serialized = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return serialized.encode("utf-8") + b"\n"


def _lf(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _markdown(revision: DocumentRevision) -> bytes:
    sources: dict[UUID, RevisionBibliographySource] = {}
    for source in revision.bibliography:
        if source.source_id in sources:
            raise RevisionExportError(
                f"Duplicate bibliography source ID in revision snapshot: "
                f"{source.source_id}"
            )
        sources[source.source_id] = source

    lines = [
        f"# {revision.title}",
        "",
        f"- Revision: {revision.revision_number}",
        f"- Revision ID: {revision.revision_id}",
        f"- Language: {revision.language}",
        f"- Document type: {revision.document_type.value}",
        f"- Created at: {_timestamp(revision.created_at)}",
    ]
    if revision.change_note is not None:
        lines.extend(["- Change note:", "", revision.change_note])
    lines.append("")

    for section in revision.sections:
        lines.extend([f"## {section.position + 1}. {section.title}", ""])
        body = _lf(section.body)
        if body:
            lines.extend([body, ""])
        else:
            lines.extend(["_(Empty section.)_", ""])

    lines.extend(["# Research notes (not inline citations)", ""])
    if revision.evidence_snapshot_version == 0:
        lines.extend(
            [
                "Historical evidence and bibliography snapshots are unavailable "
                "because this revision predates snapshot support.",
                "",
            ]
        )
    else:
        found_citations = False
        for section in revision.sections:
            for citation in section.citations:
                found_citations = True
                lines.extend(
                    [
                        f"## {section.title}: claim {citation.position + 1}",
                        "",
                        citation.claim_statement,
                        "",
                        f"- Locator: {citation.locator or 'Not specified'}",
                    ]
                )
                if citation.note is not None:
                    lines.extend(["- Citation note:", "", citation.note])
                lines.append("")
                if not citation.evidence:
                    lines.extend(["No evidence passages in this snapshot.", ""])
                for evidence in citation.evidence:
                    source = sources.get(evidence.source_id)
                    if source is None:
                        raise RevisionExportError(
                            "Evidence references a source missing from the "
                            f"revision bibliography snapshot: {evidence.source_id}"
                        )
                    lines.extend(
                        [
                            f"### {source.title}",
                            "",
                            f"- Source ID: {evidence.source_id}",
                            f"- Relationship: {evidence.relationship}",
                            f"- Location: {evidence.location or 'Not specified'}",
                        ]
                    )
                    if evidence.excerpt_text is not None:
                        lines.extend(["- Excerpt:", "", _lf(evidence.excerpt_text)])
                    if evidence.notes is not None:
                        lines.extend(["- Evidence notes:", "", _lf(evidence.notes)])
                    lines.append("")
        if not found_citations:
            lines.extend(["No citation occurrences in this revision.", ""])

    return _lf("\n".join(lines)).encode("utf-8") + b"\n"


def _destination_path(destination: str | os.PathLike[str]) -> Path:
    requested = Path(destination).expanduser()
    final_name = requested.name
    if not final_name or final_name in {".", ".."} or "\x00" in final_name:
        raise RevisionExportError("Output must name a final directory.")
    try:
        parent = requested.parent.resolve(strict=True)
    except OSError as exc:
        raise RevisionExportError(
            "Output parent directory must already exist."
        ) from exc
    if not parent.is_dir():
        raise RevisionExportError("Output parent must be a directory.")
    final_path = parent / final_name
    if final_path == Path(final_path.anchor):
        raise RevisionExportError("The filesystem root cannot be an output directory.")
    if os.path.lexists(final_path):
        raise FileExistsError(f"Output destination already exists: {final_path}")
    return final_path


def _publish_linux(staging: Path, destination: Path) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        renameat2 = libc.renameat2
    except AttributeError as exc:
        raise RevisionExportError(
            "This Linux system does not expose renameat2; export failed safely."
        ) from exc

    renameat2.argtypes = (
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    )
    renameat2.restype = ctypes.c_int
    result = renameat2(
        -100,
        os.fsencode(staging),
        -100,
        os.fsencode(destination),
        1,
    )
    if result == 0:
        return

    error_number = ctypes.get_errno()
    if error_number == errno.EEXIST:
        raise FileExistsError(
            error_number, os.strerror(error_number), str(destination)
        )
    unsupported = {
        errno.ENOSYS,
        errno.EINVAL,
        getattr(errno, "EOPNOTSUPP", errno.ENOSYS),
        getattr(errno, "ENOTSUP", errno.ENOSYS),
    }
    if error_number in unsupported:
        raise RevisionExportError(
            "Atomic no-replace directory publication is unsupported by this "
            "Linux kernel or filesystem."
        )
    raise OSError(error_number, os.strerror(error_number), str(destination))


def _publish(staging: Path, destination: Path) -> None:
    if sys.platform == "win32":
        os.rename(staging, destination)
    elif sys.platform.startswith("linux"):
        _publish_linux(staging, destination)
    else:
        raise RevisionExportError(
            f"Atomic no-replace export is not supported on {sys.platform}."
        )


class RevisionExportService:
    """Build and atomically publish an offline package from one revision."""

    def export(
        self,
        revision: DocumentRevision,
        destination: str | os.PathLike[str],
    ) -> RevisionExportResult:
        if not isinstance(revision, DocumentRevision):
            raise TypeError("revision must be a DocumentRevision.")
        final_path = _destination_path(destination)
        staging = Path(
            tempfile.mkdtemp(
                prefix=f".{final_path.name}.staging-",
                dir=final_path.parent,
            )
        )
        published = False
        try:
            document_bytes = _markdown(revision)
            revision_bytes = _json_bytes(
                {
                    "format": "wanger-academy-revision-export",
                    "format_version": 1,
                    "revision": _revision_dict(revision),
                }
            )
            payloads = {
                "document.md": document_bytes,
                "revision.json": revision_bytes,
            }
            checksums: dict[str, str] = {}
            for filename, content in payloads.items():
                file_path = staging / filename
                with file_path.open("xb") as stream:
                    stream.write(content)
                    stream.flush()
                written = file_path.read_bytes()
                checksums[filename] = hashlib.sha256(written).hexdigest()
                if written != content:
                    raise RevisionExportError(
                        f"Written payload verification failed: {filename}"
                    )

            manifest = {
                "format": "wanger-academy-revision-export",
                "format_version": 1,
                "revision_id": _uuid(revision.revision_id),
                "revision_number": revision.revision_number,
                "language": revision.language,
                "document_type": revision.document_type.value,
                "evidence_snapshot_version": revision.evidence_snapshot_version,
                "checksum_algorithm": "sha256",
                "files": checksums,
            }
            manifest_path = staging / "manifest.json"
            with manifest_path.open("xb") as stream:
                stream.write(_json_bytes(manifest))
                stream.flush()

            for filename, expected in checksums.items():
                actual = hashlib.sha256((staging / filename).read_bytes()).hexdigest()
                if actual != expected:
                    raise RevisionExportError(
                        f"Checksum verification failed: {filename}"
                    )

            _publish(staging, final_path)
            published = True
            return RevisionExportResult(
                revision_id=revision.revision_id,
                output_directory=final_path,
                filenames=("document.md", "revision.json", "manifest.json"),
                checksums=tuple(sorted(checksums.items())),
            )
        finally:
            if not published and staging.exists():
                shutil.rmtree(staging)
