"""Deterministic offline export of immutable document revisions."""

import ctypes
import errno
import hashlib
import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from wanger_academy_engine.citation_models import (
    DocumentRevision,
    RevisionBibliographySource,
    RevisionCitation,
    RevisionEvidence,
)


@dataclass(frozen=True, slots=True)
class RevisionExportResult:
    """Immutable summary of a successfully published revision package."""

    revision_id: UUID
    output_directory: Path
    file_names: tuple[str, ...]
    checksums: tuple[tuple[str, str], ...]


def _datetime(value):
    return value.isoformat() if value is not None else None


def _evidence_data(item: RevisionEvidence) -> dict:
    return {
        "revision_citation_evidence_id": str(item.revision_citation_evidence_id),
        "original_evidence_id": str(item.original_evidence_id),
        "source_id": str(item.source_id),
        "relationship": item.relationship,
        "location": item.location,
        "excerpt_text": item.excerpt_text,
        "notes": item.notes,
        "added_at": _datetime(item.added_at),
        "updated_at": _datetime(item.updated_at),
    }


def _citation_data(item: RevisionCitation) -> dict:
    return {
        "revision_citation_id": str(item.revision_citation_id),
        "original_citation_id": str(item.original_citation_id),
        "original_claim_id": str(item.original_claim_id),
        "claim_statement": item.claim_statement,
        "locator": item.locator,
        "note": item.note,
        "position": item.position,
        "evidence": [_evidence_data(value) for value in item.evidence],
    }


def _bibliography_data(item: RevisionBibliographySource) -> dict:
    return {
        "source_id": str(item.source_id),
        "title": item.title,
        "source_type": item.source_type,
        "authors": list(item.authors),
        "publisher": item.publisher,
        "publication_date": item.publication_date,
        "doi": item.doi,
        "url": item.url,
        "language": item.language,
        "abstract": item.abstract,
        "accessed_at": _datetime(item.accessed_at),
        "source_created_at": _datetime(item.source_created_at),
        "source_updated_at": _datetime(item.source_updated_at),
    }


def revision_snapshot_data(revision: DocumentRevision) -> dict:
    """Return every persisted revision snapshot field in a JSON-safe shape."""
    if not isinstance(revision, DocumentRevision):
        raise TypeError("revision must be a DocumentRevision")
    if revision.evidence_snapshot_version not in (0, 1):
        raise ValueError("unsupported evidence snapshot version")
    if revision.evidence_snapshot_version == 0 and (
        revision.bibliography
        or any(
            citation.evidence
            for section in revision.sections
            for citation in section.citations
        )
    ):
        raise ValueError(
            "legacy revisions cannot contain evidence or bibliography snapshots"
        )

    return {
        "revision_id": str(revision.revision_id),
        "document_id": str(revision.document_id),
        "revision_number": revision.revision_number,
        "title": revision.title,
        "language": revision.language,
        "document_type": revision.document_type.value,
        "change_note": revision.change_note,
        "created_at": _datetime(revision.created_at),
        "evidence_snapshot_version": revision.evidence_snapshot_version,
        "sections": [
            {
                "revision_section_id": str(section.revision_section_id),
                "original_section_id": str(section.original_section_id),
                "section_key": section.section_key,
                "title": section.title,
                "body": section.body,
                "position": section.position,
                "citations": [
                    _citation_data(citation) for citation in section.citations
                ],
            }
            for section in revision.sections
        ],
        "bibliography": [
            _bibliography_data(source) for source in revision.bibliography
        ],
    }


def _json_bytes(value: dict) -> bytes:
    text = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return (text + "\n").encode("utf-8")


def _markdown_text(value: str) -> str:
    flattened = value.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    return (
        flattened.replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("`", "\\`")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _markdown_body(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _render_markdown(revision: DocumentRevision) -> bytes:
    lines = [
        f"# {_markdown_text(revision.title)}",
        "",
        f"- Language: {revision.language}",
        f"- Document type: {revision.document_type.value}",
        f"- Revision: {revision.revision_number}",
        f"- Revision ID: {revision.revision_id}",
        "",
    ]
    if revision.change_note:
        lines.extend((f"Change note: {_markdown_text(revision.change_note)}", ""))
    for section in revision.sections:
        lines.extend(
            (
                f"## {_markdown_text(section.title)}",
                "",
                f"Section key: `{_markdown_text(section.section_key)}`",
                "",
            )
        )
        body = _markdown_body(section.body)
        if body:
            lines.append(body)
            if not body.endswith("\\n"):
                lines.append("")

    cited_sections = tuple(
        section for section in revision.sections if section.citations
    )
    if cited_sections:
        lines.extend(("## Research notes by section", ""))
        for section in cited_sections:
            lines.extend((f"### {_markdown_text(section.title)}", ""))
            for occurrence, citation in enumerate(section.citations, start=1):
                lines.extend(
                    (
                        f"#### Citation occurrence {occurrence}",
                        "",
                        f"- Claim: {_markdown_text(citation.claim_statement)}",
                        f"- Citation ID: {citation.original_citation_id}",
                        f"- Locator: {_markdown_text(citation.locator) or '-'}",
                        f"- Note: {_markdown_text(citation.note or '') or '-'}",
                    )
                )
                for evidence in citation.evidence:
                    lines.extend(
                        (
                            f"- Evidence ID: {evidence.original_evidence_id}",
                            f"  - Source ID: {evidence.source_id}",
                            f"  - Relationship: {evidence.relationship}",
                            f"  - Location: {_markdown_text(evidence.location) or '-'}",
                            "- Excerpt: "
                            f"{_markdown_text(evidence.excerpt_text or '') or '-'}",
                            f"  - Notes: {_markdown_text(evidence.notes or '') or '-'}",
                        )
                    )
                lines.append("")

    if revision.evidence_snapshot_version == 0:
        lines.extend(
            (
                "## Evidence and bibliography availability",
                "",
                "Evidence and bibliography snapshots are unavailable because "
                "this revision predates snapshot support.",
                "",
            )
        )
    else:
        lines.extend(("## Bibliography snapshot", ""))
        if not revision.bibliography:
            lines.extend(
                ("No bibliography sources were captured in this revision.", "")
            )
        for source in revision.bibliography:
            authors = ", ".join(source.authors) or "Unknown author"
            lines.extend(
                (
                    f"### {_markdown_text(source.title)}",
                    "",
                    f"- Source ID: {source.source_id}",
                    f"- Type: {source.source_type}",
                    f"- Authors: {_markdown_text(authors)}",
                    f"- Publisher: {_markdown_text(source.publisher or '') or '-'}",
                    f"- Publication date: {source.publication_date or '-'}",
                    f"- DOI: {_markdown_text(source.doi or '') or '-'}",
                    f"- URL: {_markdown_text(source.url or '') or '-'}",
                    f"- Language: {source.language or '-'}",
                    f"- Abstract: {_markdown_text(source.abstract or '') or '-'}",
                    "",
                )
            )
    return ("\\n".join(lines).rstrip("\\n") + "\\n").encode("utf-8")


def _publish_directory_no_replace(source: Path, destination: Path) -> None:
    """Atomically rename a directory without replacing an existing path."""
    if os.name == "nt":
        os.rename(source, destination)
        return
    if not sys.platform.startswith("linux"):
        raise OSError(
            errno.ENOTSUP,
            "atomic no-replace directory publication is unsupported on this platform",
            str(destination),
        )

    libc = ctypes.CDLL(None, use_errno=True)
    renameat2 = getattr(libc, "renameat2", None)
    if renameat2 is None:
        raise OSError(
            errno.ENOTSUP,
            "renameat2 is unavailable; refusing unsafe directory publication",
            str(destination),
        )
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
        os.fsencode(source),
        -100,
        os.fsencode(destination),
        1,
    )
    if result != 0:
        error_number = ctypes.get_errno()
        raise OSError(error_number, os.strerror(error_number), str(destination))


def export_revision(
    revision: DocumentRevision, output_directory: str | Path
) -> RevisionExportResult:
    """Write and atomically publish a deterministic immutable revision package."""
    snapshot = revision_snapshot_data(revision)
    destination_input = Path(output_directory).expanduser()
    if destination_input.name in ("", ".", ".."):
        raise ValueError("output directory must name a new child directory")

    parent = destination_input.parent.resolve(strict=True)
    if not parent.is_dir():
        raise NotADirectoryError(f"output parent is not a directory: {parent}")
    destination = parent / destination_input.name
    if os.path.lexists(destination):
        raise FileExistsError(f"output directory already exists: {destination}")

    document_bytes = _render_markdown(revision)
    revision_bytes = _json_bytes(snapshot)
    checksums = {
        "document.md": hashlib.sha256(document_bytes).hexdigest(),
        "revision.json": hashlib.sha256(revision_bytes).hexdigest(),
    }
    manifest = {
        "format_id": "wanger-academy-revision-export",
        "format_version": 1,
        "revision_id": str(revision.revision_id),
        "revision_number": revision.revision_number,
        "language": revision.language,
        "document_type": revision.document_type.value,
        "evidence_snapshot_version": revision.evidence_snapshot_version,
        "checksum_algorithm": "sha256",
        "checksums": checksums,
    }
    manifest_bytes = _json_bytes(manifest)

    temporary = Path(tempfile.mkdtemp(prefix=f".{destination.name}.", dir=parent))
    try:
        payloads = {
            "document.md": document_bytes,
            "revision.json": revision_bytes,
            "manifest.json": manifest_bytes,
        }
        for name, content in payloads.items():
            with (temporary / name).open("xb") as stream:
                stream.write(content)

        for name, expected in checksums.items():
            actual = hashlib.sha256((temporary / name).read_bytes()).hexdigest()
            if actual != expected:
                raise OSError(f"checksum verification failed for {name}")

        _publish_directory_no_replace(temporary, destination)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise

    return RevisionExportResult(
        revision_id=revision.revision_id,
        output_directory=destination,
        file_names=("document.md", "revision.json", "manifest.json"),
        checksums=tuple(sorted(checksums.items())),
    )
