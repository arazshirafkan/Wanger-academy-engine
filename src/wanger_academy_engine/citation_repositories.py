"""SQLite persistence for documents, sections, and claim citations."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from wanger_academy_engine.citation_models import (
    Citation,
    ContentDocument,
    DocumentRevision,
    DocumentSection,
    DocumentType,
    RevisionBibliographySource,
    RevisionCitation,
    RevisionEvidence,
    RevisionSection,
)
from wanger_academy_engine.repositories import _datetime_to_text
from wanger_academy_engine.storage import database_connection, initialize_database


class MissingDocumentError(LookupError):
    """A requested content document does not exist."""


class MissingSectionError(LookupError):
    """A requested document section does not exist."""


class MissingCitationClaimError(LookupError):
    """A requested claim does not exist."""


class CitationRepository:
    def __init__(self, database_path: str | Path | None = None) -> None:
        self._database_path = database_path
        initialize_database(database_path)

    def create_document(self, document: ContentDocument) -> ContentDocument:
        with database_connection(self._database_path) as connection:
            exists = connection.execute(
                "SELECT 1 FROM projects WHERE project_id=?", (str(document.project_id),)
            ).fetchone()
            if exists is None:
                raise MissingDocumentError(
                    f"Project {document.project_id} was not found."
                )
            connection.execute(
                """INSERT INTO content_documents
                (document_id, project_id, title, language, document_type,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(document.document_id),
                    str(document.project_id),
                    document.title,
                    document.language,
                    document.document_type.value,
                    _datetime_to_text(document.created_at),
                    _datetime_to_text(document.updated_at),
                ),
            )
        return document

    def create_document_bundle(
        self,
        document: ContentDocument,
        sections: tuple[DocumentSection, ...],
        citations: tuple[Citation, ...],
        *,
        origin_plan_id: UUID | None = None,
    ) -> ContentDocument:
        """Create a document, its sections, and citations in one transaction."""
        section_ids = {section.section_id for section in sections}
        if any(section.document_id != document.document_id for section in sections):
            raise ValueError("all sections must belong to the supplied document")
        if any(citation.section_id not in section_ids for citation in citations):
            raise ValueError("all citations must belong to a supplied section")
        if (
            origin_plan_id is not None
            and document.document_type is not DocumentType.SCRIPT
        ):
            raise ValueError("only script documents can have a content-plan origin")

        with database_connection(self._database_path) as connection:
            exists = connection.execute(
                "SELECT 1 FROM projects WHERE project_id=?",
                (str(document.project_id),),
            ).fetchone()
            if exists is None:
                raise MissingDocumentError(
                    f"Project {document.project_id} was not found."
                )
            connection.execute(
                """INSERT INTO content_documents
                (document_id, project_id, title, language, document_type,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(document.document_id),
                    str(document.project_id),
                    document.title,
                    document.language,
                    document.document_type.value,
                    _datetime_to_text(document.created_at),
                    _datetime_to_text(document.updated_at),
                ),
            )
            if origin_plan_id is not None:
                plan_exists = connection.execute(
                    "SELECT 1 FROM content_plans WHERE plan_id = ?",
                    (str(origin_plan_id),),
                ).fetchone()
                if plan_exists is None:
                    raise LookupError(f"Content plan {origin_plan_id} was not found.")
                connection.execute(
                    """INSERT INTO script_document_origins
                    (document_id, plan_id, created_at) VALUES (?, ?, ?)""",
                    (
                        str(document.document_id),
                        str(origin_plan_id),
                        _datetime_to_text(document.created_at),
                    ),
                )
            for section in sections:
                connection.execute(
                    """INSERT INTO document_sections
                    (section_id, document_id, section_key, title, body, position,
                     created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(section.section_id),
                        str(section.document_id),
                        section.section_key,
                        section.title,
                        section.body,
                        section.position,
                        _datetime_to_text(section.created_at),
                        _datetime_to_text(section.updated_at),
                    ),
                )
            for citation in citations:
                claim_exists = connection.execute(
                    "SELECT 1 FROM claims WHERE claim_id=?",
                    (str(citation.claim_id),),
                ).fetchone()
                if claim_exists is None:
                    raise MissingCitationClaimError(
                        f"Claim {citation.claim_id} was not found."
                    )
                connection.execute(
                    """INSERT INTO citations
                    (citation_id, section_id, claim_id, locator, note, position,
                     created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(citation.citation_id),
                        str(citation.section_id),
                        str(citation.claim_id),
                        citation.locator,
                        citation.note,
                        citation.position,
                        _datetime_to_text(citation.created_at),
                    ),
                )
        return document

    def get_document(self, document_id: UUID) -> ContentDocument | None:
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM content_documents WHERE document_id=?",
                (str(document_id),),
            ).fetchone()
        return _document(row) if row else None

    def update_document(self, document: ContentDocument) -> ContentDocument:
        """Update editable document metadata without changing its identity."""
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            cursor = connection.execute(
                """UPDATE content_documents
                SET title = ?, language = ?, document_type = ?, updated_at = ?
                WHERE document_id = ?""",
                (
                    document.title,
                    document.language,
                    document.document_type.value,
                    _datetime_to_text(document.updated_at),
                    str(document.document_id),
                ),
            )
            if cursor.rowcount == 0:
                raise MissingDocumentError(
                    f"Document {document.document_id} was not found."
                )
            row = connection.execute(
                "SELECT * FROM content_documents WHERE document_id = ?",
                (str(document.document_id),),
            ).fetchone()
        return _document(row)

    def list_documents(self, project_id: UUID) -> tuple[ContentDocument, ...]:
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                (
                    "SELECT * FROM content_documents WHERE project_id=? "
                    "ORDER BY title COLLATE NOCASE, document_id"
                ),
                (str(project_id),),
            ).fetchall()
        return tuple(_document(row) for row in rows)

    def add_section(self, section: DocumentSection) -> DocumentSection:
        with database_connection(self._database_path) as connection:
            if (
                connection.execute(
                    "SELECT 1 FROM content_documents WHERE document_id=?",
                    (str(section.document_id),),
                ).fetchone()
                is None
            ):
                raise MissingDocumentError(
                    f"Document {section.document_id} was not found."
                )
            connection.execute(
                """INSERT INTO document_sections
                (section_id, document_id, section_key, title, body, position,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(section.section_id),
                    str(section.document_id),
                    section.section_key,
                    section.title,
                    section.body,
                    section.position,
                    _datetime_to_text(section.created_at),
                    _datetime_to_text(section.updated_at),
                ),
            )
        return section

    def get_section(self, section_id: UUID) -> DocumentSection | None:
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM document_sections WHERE section_id=?", (str(section_id),)
            ).fetchone()
        return _section(row) if row else None

    def update_section(
        self, section: DocumentSection, *, reorder: bool = False
    ) -> DocumentSection:
        """Update section content and optionally reorder siblings safely."""
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """SELECT document_id, position FROM document_sections
                WHERE section_id = ?""",
                (str(section.section_id),),
            ).fetchone()
            if row is None:
                raise MissingSectionError(
                    f"Section {section.section_id} was not found."
                )
            if reorder:
                document_id = row["document_id"]
                rows = connection.execute(
                    """SELECT section_id, position FROM document_sections
                    WHERE document_id = ? ORDER BY position, section_id""",
                    (document_id,),
                ).fetchall()
                original_positions = {
                    item["section_id"]: item["position"] for item in rows
                }
                ordered_ids = [item["section_id"] for item in rows]
                ordered_ids.remove(str(section.section_id))
                if section.position >= len(ordered_ids) + 1:
                    raise ValueError("position must identify an existing section slot")
                ordered_ids.insert(section.position, str(section.section_id))
                offset = len(ordered_ids) + max(original_positions.values()) + 1
                connection.execute(
                    "UPDATE document_sections SET position = position + ? "
                    "WHERE document_id = ?",
                    (offset, document_id),
                )
                for position, section_id in enumerate(ordered_ids):
                    if original_positions[section_id] != position:
                        connection.execute(
                            """UPDATE document_sections
                            SET position = ?, updated_at = ? WHERE section_id = ?""",
                            (
                                position,
                                _datetime_to_text(section.updated_at),
                                section_id,
                            ),
                        )
                    else:
                        connection.execute(
                            "UPDATE document_sections SET position = ? "
                            "WHERE section_id = ?",
                            (position, section_id),
                        )
            connection.execute(
                """UPDATE document_sections
                SET title = ?, body = ?, updated_at = ?
                WHERE section_id = ?""",
                (
                    section.title,
                    section.body,
                    _datetime_to_text(section.updated_at),
                    str(section.section_id),
                ),
            )
            updated = connection.execute(
                "SELECT * FROM document_sections WHERE section_id = ?",
                (str(section.section_id),),
            ).fetchone()
        return _section(updated)

    def list_sections(self, document_id: UUID) -> tuple[DocumentSection, ...]:
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                (
                    "SELECT * FROM document_sections WHERE document_id=? "
                    "ORDER BY position, section_id"
                ),
                (str(document_id),),
            ).fetchall()
        return tuple(_section(row) for row in rows)

    def attach_citation(self, citation: Citation) -> Citation:
        with database_connection(self._database_path) as connection:
            if (
                connection.execute(
                    "SELECT 1 FROM document_sections WHERE section_id=?",
                    (str(citation.section_id),),
                ).fetchone()
                is None
            ):
                raise MissingSectionError(
                    f"Section {citation.section_id} was not found."
                )
            if (
                connection.execute(
                    "SELECT 1 FROM claims WHERE claim_id=?", (str(citation.claim_id),)
                ).fetchone()
                is None
            ):
                raise MissingCitationClaimError(
                    f"Claim {citation.claim_id} was not found."
                )
            connection.execute(
                """INSERT INTO citations
                (citation_id, section_id, claim_id, locator, note, position, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(citation.citation_id),
                    str(citation.section_id),
                    str(citation.claim_id),
                    citation.locator,
                    citation.note,
                    citation.position,
                    _datetime_to_text(citation.created_at),
                ),
            )
        return citation

    def list_citations(self, section_id: UUID) -> tuple[Citation, ...]:
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                (
                    "SELECT * FROM citations WHERE section_id=? "
                    "ORDER BY position, citation_id"
                ),
                (str(section_id),),
            ).fetchall()
        return tuple(_citation(row) for row in rows)

    def list_document_citations(self, document_id: UUID) -> tuple[Citation, ...]:
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """SELECT c.* FROM citations c
                JOIN document_sections s ON s.section_id=c.section_id
                WHERE s.document_id=? ORDER BY s.position, c.position, c.citation_id""",
                (str(document_id),),
            ).fetchall()
        return tuple(_citation(row) for row in rows)

    def detach_citation(self, citation_id: UUID) -> bool:
        with database_connection(self._database_path) as connection:
            cursor = connection.execute(
                "DELETE FROM citations WHERE citation_id=?", (str(citation_id),)
            )
        return cursor.rowcount > 0

    def create_revision(
        self, document_id: UUID, *, change_note: str | None = None
    ) -> DocumentRevision:
        """Atomically append a complete immutable snapshot of the working document."""
        if not isinstance(document_id, UUID):
            raise TypeError("document_id must be a UUID")
        if change_note is not None:
            if not isinstance(change_note, str):
                raise TypeError("change_note must be a string or None")
            change_note = change_note.strip() or None
        now = datetime.now(UTC)
        revision_id = uuid4()
        with database_connection(self._database_path, immediate=True) as connection:
            connection.row_factory = sqlite3.Row
            document = connection.execute(
                "SELECT * FROM content_documents WHERE document_id = ?",
                (str(document_id),),
            ).fetchone()
            if document is None:
                raise MissingDocumentError(f"Document {document_id} was not found.")
            number = connection.execute(
                """SELECT COALESCE(MAX(revision_number), 0) + 1
                FROM document_revisions WHERE document_id = ?""",
                (str(document_id),),
            ).fetchone()[0]
            connection.execute(
                """INSERT INTO document_revisions
                (revision_id, document_id, revision_number, title, language,
                 document_type, change_note, created_at, evidence_snapshot_version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (
                    str(revision_id),
                    str(document_id),
                    number,
                    document["title"],
                    document["language"],
                    document["document_type"],
                    change_note,
                    _datetime_to_text(now),
                ),
            )
            expected_evidence_occurrences = 0
            expected_source_ids: set[str] = set()
            sections = connection.execute(
                """SELECT * FROM document_sections WHERE document_id = ?
                ORDER BY position, section_id""",
                (str(document_id),),
            ).fetchall()
            for section in sections:
                revision_section_id = uuid4()
                connection.execute(
                    """INSERT INTO document_revision_sections
                    (revision_section_id, revision_id, original_section_id,
                     section_key, title, body, position)
                    VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(revision_section_id),
                        str(revision_id),
                        section["section_id"],
                        section["section_key"],
                        section["title"],
                        section["body"],
                        section["position"],
                    ),
                )
                citations = connection.execute(
                    """SELECT c.*, cl.statement AS claim_statement
                    FROM citations c JOIN claims cl ON cl.claim_id = c.claim_id
                    WHERE c.section_id = ?
                    ORDER BY c.position, c.citation_id""",
                    (section["section_id"],),
                ).fetchall()
                for citation in citations:
                    connection.execute(
                        """INSERT INTO document_revision_citations
                        (revision_citation_id, revision_section_id,
                         original_citation_id, original_claim_id,
                         claim_statement_snapshot, locator, note, position)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            str(uuid4()),
                            str(revision_section_id),
                            citation["citation_id"],
                            citation["claim_id"],
                            citation["claim_statement"],
                            citation["locator"],
                            citation["note"],
                            citation["position"],
                        ),
                    )

                    passages = connection.execute(
                        """SELECT e.*, s.title AS source_title,
                                  s.source_type, s.authors_json, s.publisher,
                                  s.publication_date, s.doi, s.url, s.language,
                                  s.abstract, s.accessed_at,
                                  s.created_at AS source_created_at,
                                  s.updated_at AS source_updated_at
                           FROM claim_evidence_passages e
                           LEFT JOIN research_sources s ON s.source_id = e.source_id
                           WHERE e.claim_id = ?
                           ORDER BY s.title COLLATE NOCASE, e.added_at, e.evidence_id
                           """,
                        (citation["claim_id"],),
                    ).fetchall()
                    for passage in passages:
                        expected_evidence_occurrences += 1
                        expected_source_ids.add(passage["source_id"])
                        if passage["source_title"] is None:
                            raise sqlite3.IntegrityError(
                                "Evidence passage references a missing research source."
                            )
                        connection.execute(
                            """INSERT OR IGNORE INTO revision_bibliography_sources (
                                revision_id, source_id, title, source_type,
                                authors_json,
                                publisher, publication_date, doi, url, language,
                                abstract, accessed_at, source_created_at,
                                source_updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                str(revision_id),
                                passage["source_id"],
                                passage["source_title"],
                                passage["source_type"],
                                passage["authors_json"],
                                passage["publisher"],
                                passage["publication_date"],
                                passage["doi"],
                                passage["url"],
                                passage["language"],
                                passage["abstract"],
                                passage["accessed_at"],
                                passage["source_created_at"],
                                passage["source_updated_at"],
                            ),
                        )
                        connection.execute(
                            """INSERT INTO revision_citation_evidence (
                                revision_citation_evidence_id, revision_id,
                                revision_section_id, original_citation_id,
                                original_claim_id, original_evidence_id, source_id,
                                relationship, location, excerpt_text, notes,
                                evidence_added_at, evidence_updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                str(uuid4()),
                                str(revision_id),
                                str(revision_section_id),
                                citation["citation_id"],
                                citation["claim_id"],
                                passage["evidence_id"],
                                passage["source_id"],
                                passage["relationship"],
                                passage["location"],
                                passage["excerpt_text"],
                                passage["notes"],
                                passage["added_at"],
                                passage["updated_at"],
                            ),
                        )
            actual_evidence_occurrences = connection.execute(
                """SELECT COUNT(*) FROM revision_citation_evidence
                WHERE revision_id = ?""",
                (str(revision_id),),
            ).fetchone()[0]
            actual_bibliography_sources = connection.execute(
                """SELECT COUNT(*) FROM revision_bibliography_sources
                WHERE revision_id = ?""",
                (str(revision_id),),
            ).fetchone()[0]
            expected_counts = (
                expected_evidence_occurrences,
                len(expected_source_ids),
            )
            actual_counts = (
                actual_evidence_occurrences,
                actual_bibliography_sources,
            )
            if actual_counts != expected_counts:
                raise sqlite3.IntegrityError(
                    "Revision evidence snapshot count mismatch: "
                    f"expected {expected_counts}, found {actual_counts}."
                )
            return self._get_revision(connection, revision_id)

    def get_revision(self, revision_id: UUID) -> DocumentRevision | None:
        if not isinstance(revision_id, UUID):
            raise TypeError("revision_id must be a UUID")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            return self._get_revision(connection, revision_id)

    def list_revisions(self, document_id: UUID) -> tuple[DocumentRevision, ...]:
        if not isinstance(document_id, UUID):
            raise TypeError("document_id must be a UUID")
        with database_connection(self._database_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """SELECT revision_id FROM document_revisions
                WHERE document_id = ? ORDER BY revision_number""",
                (str(document_id),),
            ).fetchall()
            return tuple(
                self._get_revision(
                    connection,
                    UUID(row["revision_id"]),
                )
                for row in rows
            )

    @staticmethod
    def _get_revision(
        connection: sqlite3.Connection, revision_id: UUID
    ) -> DocumentRevision | None:
        row = connection.execute(
            "SELECT * FROM document_revisions WHERE revision_id = ?",
            (str(revision_id),),
        ).fetchone()
        if row is None:
            return None
        section_rows = connection.execute(
            """SELECT * FROM document_revision_sections
            WHERE revision_id = ? ORDER BY position, revision_section_id""",
            (str(revision_id),),
        ).fetchall()
        sections = []
        for section in section_rows:
            citation_rows = connection.execute(
                """SELECT * FROM document_revision_citations
                WHERE revision_section_id = ?
                ORDER BY position, revision_citation_id""",
                (section["revision_section_id"],),
            ).fetchall()
            citation_items = []
            for item in citation_rows:
                evidence_rows = connection.execute(
                    """SELECT e.* FROM revision_citation_evidence e
                    JOIN revision_bibliography_sources b
                      ON b.revision_id = e.revision_id
                     AND b.source_id = e.source_id
                    WHERE e.revision_id = ? AND e.revision_section_id = ?
                      AND e.original_citation_id = ?
                    ORDER BY b.title COLLATE NOCASE, e.source_id,
                             e.evidence_added_at, e.original_evidence_id,
                             e.revision_citation_evidence_id""",
                    (
                        str(revision_id),
                        section["revision_section_id"],
                        item["original_citation_id"],
                    ),
                ).fetchall()
                evidence = tuple(
                    RevisionEvidence(
                        revision_citation_evidence_id=UUID(
                            evidence_row["revision_citation_evidence_id"]
                        ),
                        original_evidence_id=UUID(evidence_row["original_evidence_id"]),
                        source_id=UUID(evidence_row["source_id"]),
                        relationship=evidence_row["relationship"],
                        location=evidence_row["location"],
                        excerpt_text=evidence_row["excerpt_text"],
                        notes=evidence_row["notes"],
                        added_at=_parse_dt(evidence_row["evidence_added_at"]),
                        updated_at=_parse_dt(evidence_row["evidence_updated_at"]),
                    )
                    for evidence_row in evidence_rows
                )
                citation_items.append(
                    RevisionCitation(
                        revision_citation_id=UUID(item["revision_citation_id"]),
                        original_citation_id=UUID(item["original_citation_id"]),
                        original_claim_id=UUID(item["original_claim_id"]),
                        claim_statement=item["claim_statement_snapshot"],
                        locator=item["locator"],
                        note=item["note"],
                        position=item["position"],
                        evidence=evidence,
                    )
                )
            citations = tuple(citation_items)
            sections.append(
                RevisionSection(
                    revision_section_id=UUID(section["revision_section_id"]),
                    original_section_id=UUID(section["original_section_id"]),
                    section_key=section["section_key"],
                    title=section["title"],
                    body=section["body"],
                    position=section["position"],
                    citations=citations,
                )
            )
        bibliography_rows = connection.execute(
            """SELECT * FROM revision_bibliography_sources
            WHERE revision_id = ?
            ORDER BY title COLLATE NOCASE, source_id""",
            (str(revision_id),),
        ).fetchall()
        bibliography = tuple(
            RevisionBibliographySource(
                source_id=UUID(source["source_id"]),
                title=source["title"],
                source_type=source["source_type"],
                authors=tuple(json.loads(source["authors_json"])),
                publisher=source["publisher"],
                publication_date=source["publication_date"],
                doi=source["doi"],
                url=source["url"],
                language=source["language"],
                abstract=source["abstract"],
                accessed_at=(
                    _parse_dt(source["accessed_at"]) if source["accessed_at"] else None
                ),
                source_created_at=_parse_dt(source["source_created_at"]),
                source_updated_at=_parse_dt(source["source_updated_at"]),
            )
            for source in bibliography_rows
        )
        return DocumentRevision(
            revision_id=UUID(row["revision_id"]),
            document_id=UUID(row["document_id"]),
            revision_number=row["revision_number"],
            title=row["title"],
            language=row["language"],
            document_type=DocumentType(row["document_type"]),
            change_note=row["change_note"],
            created_at=_parse_dt(row["created_at"]),
            sections=tuple(sections),
            evidence_snapshot_version=row["evidence_snapshot_version"],
            bibliography=bibliography,
        )

    def section_count(self, document_id: UUID) -> int:
        with database_connection(self._database_path) as connection:
            return connection.execute(
                "SELECT count(*) FROM document_sections WHERE document_id=?",
                (str(document_id),),
            ).fetchone()[0]


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _document(row: sqlite3.Row) -> ContentDocument:
    try:
        return ContentDocument(
            document_id=UUID(row["document_id"]),
            project_id=UUID(row["project_id"]),
            title=row["title"],
            language=row["language"],
            document_type=DocumentType(row["document_type"]),
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Stored content document is invalid.") from exc


def _section(row: sqlite3.Row) -> DocumentSection:
    try:
        return DocumentSection(
            section_id=UUID(row["section_id"]),
            document_id=UUID(row["document_id"]),
            section_key=row["section_key"],
            title=row["title"],
            position=row["position"],
            body=row["body"],
            created_at=_parse_dt(row["created_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Stored document section is invalid.") from exc


def _citation(row: sqlite3.Row) -> Citation:
    try:
        return Citation(
            citation_id=UUID(row["citation_id"]),
            section_id=UUID(row["section_id"]),
            claim_id=UUID(row["claim_id"]),
            locator=row["locator"],
            note=row["note"],
            position=row["position"],
            created_at=_parse_dt(row["created_at"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Stored citation is invalid.") from exc
