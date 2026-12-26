"""Project-scoped document management, immutable file versions, extraction and OCR."""

from __future__ import annotations

import io
import mimetypes
import re
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from pypdf import PdfReader

from wanger_academy_engine.storage import ScopedConnection


class DocumentError(ValueError):
    """A document operation violates the document-management contract."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _json(row: sqlite3.Row) -> dict[str, object]:
    return {
        "id": row["document_id"],
        "project_id": row["project_id"],
        "title": row["title"],
        "filename": row["filename"],
        "content_type": row["content_type"],
        "size_bytes": row["size_bytes"],
        "sha256": row["sha256"],
        "version": row["version"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "extraction_status": row["extraction_status"],
        "text_length": row["text_length"],
        "storage_path": row["storage_path"],
        "deleted_at": row["deleted_at"],
    }


class DocumentStore:
    """Metadata catalogue backed by SQLite and bytes backed by the managed FileStore.

    The catalogue is intentionally a sidecar database so existing project schema
    migrations and user data remain untouched. Every version is immutable.
    """

    def __init__(self, database_path: str | Path, file_store):
        self.database_path = Path(database_path)
        self.file_store = file_store
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS managed_documents (
                    document_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    content_type TEXT NOT NULL,
                    current_version INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    deleted_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_managed_documents_project
                    ON managed_documents(project_id, deleted_at, updated_at DESC);
                CREATE TABLE IF NOT EXISTS managed_document_versions (
                    document_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    storage_path TEXT NOT NULL UNIQUE,
                    filename TEXT NOT NULL,
                    content_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    extraction_status TEXT NOT NULL DEFAULT 'pending',
                    extracted_text TEXT NOT NULL DEFAULT '',
                    extraction_error TEXT,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(document_id, version),
                    FOREIGN KEY(document_id) REFERENCES managed_documents(document_id)
                        ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_document_versions_hash
                    ON managed_document_versions(sha256);
                """
            )

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.database_path, timeout=30, factory=ScopedConnection)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _safe_filename(filename: str) -> str:
        if Path(filename).name != filename or "/" in filename or "\\" in filename:
            raise DocumentError("Filename must not contain a directory path")
        value = filename.strip()
        value = re.sub(r"[^\w.() -]", "_", value, flags=re.UNICODE)
        value = value.strip(" .")
        if not value or value in {".", ".."} or len(value) > 180:
            raise DocumentError("A valid filename is required")
        return value

    def _version_row(self, document_id: str, version: int):
        with self._connect() as db:
            row = db.execute(
                """
                SELECT d.*, v.version, v.storage_path,
                       v.filename AS version_filename,
                       v.content_type AS version_content_type,
                       v.size_bytes, v.sha256, v.extraction_status,
                       length(v.extracted_text) AS text_length
                FROM managed_documents d
                JOIN managed_document_versions v ON v.document_id=d.document_id
                WHERE d.document_id=? AND v.version=? AND d.deleted_at IS NULL
                """,
                (document_id, version),
            ).fetchone()
        if row is None:
            raise LookupError("Document version not found")
        return row

    def upload(
        self,
        project_id: UUID,
        filename: str,
        content_type: str,
        data: bytes,
        *,
        title: str | None = None,
    ) -> dict[str, object]:
        if not data:
            raise DocumentError("Empty files are not accepted")
        if len(data) > self.file_store.max_file_bytes:
            raise DocumentError("File exceeds configured storage size limit")
        safe_name = self._safe_filename(filename)
        media_type = (
            (
                content_type
                or mimetypes.guess_type(safe_name)[0]
                or "application/octet-stream"
            )
            .split(";")[0]
            .strip()
            .lower()
        )
        allowed = {
            "application/pdf",
            "image/png",
            "image/jpeg",
            "image/webp",
            "image/tiff",
            "text/plain",
            "text/markdown",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }
        if media_type not in allowed:
            raise DocumentError("Unsupported document type")
        document_id = str(uuid4())
        path = f"projects/{project_id}/documents/{document_id}/v1-{safe_name}"
        stored = self.file_store.put(path, data)
        now = _now()
        label = (title or Path(safe_name).stem).strip()[:300]
        if not label:
            self.file_store.delete(path)
            raise DocumentError("Document title is required")
        try:
            with self._connect() as db:
                db.execute(
                    """INSERT INTO managed_documents
                    (document_id, project_id, title, filename, content_type,
                     current_version, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 1, ?, ?)""",
                    (
                        document_id,
                        str(project_id),
                        label,
                        safe_name,
                        media_type,
                        now,
                        now,
                    ),
                )
                db.execute(
                    """INSERT INTO managed_document_versions
                    (document_id, version, storage_path, filename, content_type,
                     size_bytes, sha256, created_at)
                    VALUES (?, 1, ?, ?, ?, ?, ?, ?)""",
                    (
                        document_id,
                        path,
                        safe_name,
                        media_type,
                        stored["size"],
                        stored["sha256"],
                        now,
                    ),
                )
        except Exception:
            self.file_store.delete(path)
            raise
        return self.get(UUID(document_id))

    def create_version(
        self, document_id: UUID, filename: str, content_type: str, data: bytes
    ) -> dict[str, object]:
        current = self.get(document_id)
        if not data:
            raise DocumentError("Empty files are not accepted")
        if len(data) > self.file_store.max_file_bytes:
            raise DocumentError("File exceeds configured storage size limit")
        safe_name = self._safe_filename(filename)
        media_type = (
            (
                content_type
                or mimetypes.guess_type(safe_name)[0]
                or "application/octet-stream"
            )
            .split(";")[0]
            .strip()
            .lower()
        )
        if media_type not in {
            "application/pdf",
            "image/png",
            "image/jpeg",
            "image/webp",
            "image/tiff",
            "text/plain",
            "text/markdown",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }:
            raise DocumentError("Unsupported document type")
        version = int(current["version"]) + 1
        path = (
            f"projects/{current['project_id']}/documents/"
            f"{document_id}/v{version}-{safe_name}"
        )
        stored = self.file_store.put(path, data)
        now = _now()
        try:
            with self._connect() as db:
                db.execute(
                    """INSERT INTO managed_document_versions
                    (document_id, version, storage_path, filename, content_type,
                     size_bytes, sha256, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(document_id),
                        version,
                        path,
                        safe_name,
                        media_type,
                        stored["size"],
                        stored["sha256"],
                        now,
                    ),
                )
                db.execute(
                    """UPDATE managed_documents SET filename=?, content_type=?,
                    current_version=?, updated_at=?
                    WHERE document_id=? AND deleted_at IS NULL""",
                    (safe_name, media_type, version, now, str(document_id)),
                )
        except Exception:
            self.file_store.delete(path)
            raise
        return self.get(document_id)

    def get(self, document_id: UUID) -> dict[str, object]:
        with self._connect() as db:
            row = db.execute(
                """SELECT d.*, v.version, v.storage_path, v.filename, v.content_type,
                   v.size_bytes, v.sha256, v.extraction_status,
                   length(v.extracted_text) AS text_length
                   FROM managed_documents d JOIN managed_document_versions v
                   ON v.document_id=d.document_id AND v.version=d.current_version
                   WHERE d.document_id=? AND d.deleted_at IS NULL""",
                (str(document_id),),
            ).fetchone()
        if row is None:
            raise LookupError("Document not found")
        return _json(row)

    def list_project(self, project_id: UUID) -> list[dict[str, object]]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT d.*, v.version, v.storage_path, v.size_bytes, v.sha256,
                   v.extraction_status, length(v.extracted_text) AS text_length
                   FROM managed_documents d JOIN managed_document_versions v
                   ON v.document_id=d.document_id AND v.version=d.current_version
                   WHERE d.project_id=? AND d.deleted_at IS NULL
                   ORDER BY d.updated_at DESC""",
                (str(project_id),),
            ).fetchall()
        return [_json(row) for row in rows]

    def versions(self, document_id: UUID) -> list[dict[str, object]]:
        self.get(document_id)
        with self._connect() as db:
            rows = db.execute(
                """SELECT version, storage_path, filename, content_type,
                   size_bytes, sha256,
                   extraction_status, length(extracted_text) AS text_length, created_at
                   FROM managed_document_versions WHERE document_id=?
                   ORDER BY version DESC""",
                (str(document_id),),
            ).fetchall()
        return [dict(row) for row in rows]

    def read_version(self, document_id: UUID, version: int | None = None) -> bytes:
        item = (
            self.get(document_id)
            if version is None
            else self._version_row(str(document_id), version)
        )
        return self.file_store.read(str(item["storage_path"]))

    def preview_info(self, document_id: UUID, version: int | None = None):
        item = (
            self.get(document_id)
            if version is None
            else self._version_row(str(document_id), version)
        )
        return item

    def delete(self, document_id: UUID) -> None:
        self.get(document_id)
        with self._connect() as db:
            db.execute(
                "UPDATE managed_documents SET deleted_at=?, updated_at=? "
                "WHERE document_id=?",
                (_now(), _now(), str(document_id)),
            )

    def _set_extraction(
        self, document_id: UUID, version: int, status: str, text: str, error: str | None
    ) -> None:
        with self._connect() as db:
            db.execute(
                """UPDATE managed_document_versions SET extraction_status=?,
                extracted_text=?, extraction_error=?
                WHERE document_id=? AND version=?""",
                (status, text, error, str(document_id), version),
            )

    def extract(
        self, document_id: UUID, version: int | None = None
    ) -> dict[str, object]:
        item = (
            self.get(document_id)
            if version is None
            else self._version_row(str(document_id), version)
        )
        data = self.file_store.read(str(item["storage_path"]))
        media_type = (
            str(item["version_content_type"])
            if "version_content_type" in item.keys()
            else str(item["content_type"])
        )
        try:
            if media_type == "application/pdf":
                reader = PdfReader(io.BytesIO(data))
                pages = [
                    {"page": index + 1, "text": page.extract_text() or ""}
                    for index, page in enumerate(reader.pages)
                ]
                extracted = "\n\n".join(
                    f"[Page {page['page']}]\n{page['text']}" for page in pages
                ).strip()
                status = "complete" if extracted else "empty"
            elif media_type in {"text/plain", "text/markdown"}:
                extracted = data.decode("utf-8-sig")
                pages = [{"page": 1, "text": extracted}]
                status = "complete"
            elif media_type == (
                "application/vnd.openxmlformats-officedocument."
                "wordprocessingml.document"
            ):
                from docx import Document

                doc = Document(io.BytesIO(data))
                extracted = "\n".join(p.text for p in doc.paragraphs).strip()
                pages = [{"page": 1, "text": extracted}]
                status = "complete" if extracted else "empty"
            else:
                extracted = ""
                pages = []
                status = "ocr_required"
            self._set_extraction(
                document_id, int(item["version"]), status, extracted, None
            )
        except Exception as exc:
            self._set_extraction(
                document_id, int(item["version"]), "failed", "", type(exc).__name__
            )
            raise DocumentError(
                f"Text extraction failed: {type(exc).__name__}"
            ) from exc
        return {
            "document_id": str(document_id),
            "version": int(item["version"]),
            "status": status,
            "text": extracted,
            "pages": pages,
        }

    def ocr(
        self, document_id: UUID, version: int | None = None, language: str = "eng"
    ) -> dict[str, object]:
        item = (
            self.get(document_id)
            if version is None
            else self._version_row(str(document_id), version)
        )
        data = self.file_store.read(str(item["storage_path"]))
        try:
            import pytesseract
            from PIL import Image
        except ImportError as exc:
            raise DocumentError(
                "OCR dependencies are optional. Install the ocr extra and "
                "the Tesseract binary."
            ) from exc
        try:
            media_type = (
                str(item["version_content_type"])
                if "version_content_type" in item.keys()
                else str(item["content_type"])
            )
            if media_type == "application/pdf":
                try:
                    import pypdfium2 as pdfium
                except ImportError as exc:
                    raise DocumentError(
                        "Scanned-PDF OCR requires the optional pypdfium2 package."
                    ) from exc
                pdf = pdfium.PdfDocument(data)
                pages = []
                for index in range(len(pdf)):
                    page = pdf[index]
                    image = page.render(scale=2).to_pil()
                    pages.append(
                        {
                            "page": index + 1,
                            "text": pytesseract.image_to_string(image, lang=language),
                        }
                    )
            else:
                image = Image.open(io.BytesIO(data))
                pages = [
                    {
                        "page": 1,
                        "text": pytesseract.image_to_string(image, lang=language),
                    }
                ]
            extracted = "\n\n".join(
                f"[Page {page['page']}]\n{page['text']}" for page in pages
            ).strip()
            self._set_extraction(
                document_id,
                int(item["version"]),
                "ocr_complete" if extracted else "empty",
                extracted,
                None,
            )
        except DocumentError:
            raise
        except Exception as exc:
            self._set_extraction(
                document_id, int(item["version"]), "ocr_failed", "", type(exc).__name__
            )
            raise DocumentError(f"OCR failed: {type(exc).__name__}") from exc
        return {
            "document_id": str(document_id),
            "version": int(item["version"]),
            "status": "ocr_complete" if extracted else "empty",
            "text": extracted,
            "pages": pages,
            "language": language,
        }

    def search(
        self, project_id: UUID, query: str, limit: int = 30
    ) -> list[dict[str, object]]:
        term = query.strip()
        if not term:
            return []
        limit = max(1, min(limit, 100))
        with self._connect() as db:
            rows = db.execute(
                """SELECT d.document_id AS id, d.document_id, d.title,
                   d.filename, d.content_type, d.updated_at, v.version,
                   v.sha256, v.extraction_status,
                   substr(
                       v.extracted_text,
                       max(1, instr(lower(v.extracted_text), lower(?)) - 120),
                       320
                   )
                     AS excerpt
                   FROM managed_documents d JOIN managed_document_versions v
                   ON v.document_id=d.document_id AND v.version=d.current_version
                   WHERE d.project_id=? AND d.deleted_at IS NULL
                     AND (lower(d.title) LIKE ? OR lower(d.filename) LIKE ?
                          OR lower(v.extracted_text) LIKE ?)
                   ORDER BY d.updated_at DESC LIMIT ?""",
                (
                    term,
                    str(project_id),
                    f"%{term.lower()}%",
                    f"%{term.lower()}%",
                    f"%{term.lower()}%",
                    limit,
                ),
            ).fetchall()
        return [dict(row) for row in rows]

    def analyze_technical(
        self, document_id: UUID, version: int | None = None
    ) -> dict[str, object]:
        item = (
            self.get(document_id)
            if version is None
            else self._version_row(str(document_id), version)
        )
        with self._connect() as db:
            row = db.execute(
                """SELECT extracted_text FROM managed_document_versions
                WHERE document_id=? AND version=?""",
                (str(document_id), int(item["version"])),
            ).fetchone()
        extracted_text = row["extracted_text"] if row is not None else ""
        if not extracted_text:
            extracted_text = self.extract(document_id, version)["text"]
        text = str(extracted_text)
        dimension_pattern = re.compile(
            r"(?<!\w)(\d+(?:[.,]\d+)?)\s*(mm|cm|m|km|MPa|kPa|Pa|GPa|kg|kN|N|°|%)(?!\w)",
            re.IGNORECASE,
        )
        dimensions = [
            {"value": match.group(1), "unit": match.group(2)}
            for match in dimension_pattern.finditer(text)
        ]
        terms = {
            "structural": [
                "beam",
                "column",
                "slab",
                "foundation",
                "rebar",
                "steel",
                "بتن",
                "ستون",
                "تیر",
                "فونداسیون",
                "آرماتور",
            ],
            "architectural": [
                "plan",
                "elevation",
                "section",
                "facade",
                "floor",
                "پلان",
                "نما",
                "مقطع",
                "طبقه",
            ],
            "mechanical": ["duct", "pipe", "hvac", "مکانیک", "لوله", "کانال"],
            "electrical": ["circuit", "conduit", "panel", "برق", "مدار", "تابلو"],
        }
        lower = text.lower()
        categories = [
            name
            for name, vocabulary in terms.items()
            if any(word.lower() in lower for word in vocabulary)
        ]
        scale_pattern = (
            r"(?i)\bscale\s*[:=]?\s*(1\s*[:/]\s*\d+)\b"
            r"|مقیاس\s*[:=]?\s*(1\s*[:/]\s*\d+)"
        )
        scale_matches = re.findall(scale_pattern, text)
        return {
            "document_id": str(document_id),
            "version": int(item["version"]),
            "text_length": len(text),
            "detected_disciplines": categories,
            "dimensions_and_units": dimensions[:500],
            "scales": [
                next(value for value in match if value) for match in scale_matches
            ],
            "page_count": max(1, text.count("[Page ")) if text else 0,
            "limitations": [
                "This is rule-based text analysis, not a certified engineering review.",
                "Geometry, symbols, load paths, code compliance and drawing scale "
                "are not validated.",
            ],
        }
