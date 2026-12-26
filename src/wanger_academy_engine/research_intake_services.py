"""Controlled DOI, URL-reference, and local PDF research intake workflows."""

import hashlib
import io
import json
import os
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import UUID

from pypdf import PdfReader

from wanger_academy_engine import __version__
from wanger_academy_engine.models import ResearchSource, SourceType, normalize_doi
from wanger_academy_engine.repositories import (
    DuplicateDOIError,
    ResearchSourceRepository,
)
from wanger_academy_engine.research_intake_models import (
    ExtractionStatus,
    ResearchIntake,
    ResearchIntakeKind,
    ResearchReviewStatus,
)
from wanger_academy_engine.research_intake_repositories import ResearchIntakeRepository
from wanger_academy_engine.storage import default_database_path

MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_PDF_PAGES = 1000
MAX_EXTRACTED_CHARACTERS = 10_000_000
MAX_METADATA_RESPONSE_BYTES = 2 * 1024 * 1024


class ResearchIntakeError(RuntimeError):
    """Base error for an intake operation that cannot be completed safely."""


class MetadataNotFoundError(ResearchIntakeError):
    """Raised when neither supported DOI registry has a public record."""


class MetadataProviderError(ResearchIntakeError):
    """Raised when a metadata provider is unavailable or returns invalid data."""


class PDFIntakeError(ResearchIntakeError):
    """Raised when a local PDF cannot be safely stored or extracted."""


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _input_key(value: str) -> str:
    return _sha256(value.encode("utf-8"))


def normalize_reference_url(value: str) -> str:
    """Normalize a supplied URL for stable local deduplication; never fetch it."""
    if not isinstance(value, str):
        raise TypeError("url must be a string")
    parsed = urllib.parse.urlsplit(value.strip())
    if (
        parsed.scheme.lower() not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("URL must be an absolute HTTP(S) URL without credentials")
    host = parsed.hostname.encode("idna").decode("ascii").lower()
    port = parsed.port
    if port is not None and not (
        (parsed.scheme.lower() == "https" and port == 443)
        or (parsed.scheme.lower() == "http" and port == 80)
    ):
        raise ValueError("URL must use the standard HTTP or HTTPS port")
    netloc = host if port is None or port in (80, 443) else f"{host}:{port}"
    if ":" in host and not host.startswith("["):
        netloc = f"[{host}]"
    path = parsed.path or "/"
    return urllib.parse.urlunsplit(
        (parsed.scheme.lower(), netloc, path, parsed.query, "")
    )


def _default_http_get(url: str) -> bytes | None:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": (
                f"WangerAcademyEngine/{__version__} (public research metadata lookup)"
            ),
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            content_type = response.headers.get_content_type()
            if content_type not in (
                "application/json",
                "application/vnd.api+json",
            ) and not content_type.endswith("+json"):
                raise MetadataProviderError(
                    "Metadata provider returned unexpected content type "
                    f"{content_type!r}"
                )
            payload = response.read(MAX_METADATA_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        if exc.code == 429:
            raise MetadataProviderError(
                "Metadata provider rate limit reached; retry later."
            ) from exc
        raise MetadataProviderError(
            f"Metadata provider returned HTTP {exc.code}."
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise MetadataProviderError(f"Metadata provider request failed: {exc}") from exc
    if len(payload) > MAX_METADATA_RESPONSE_BYTES:
        raise MetadataProviderError("Metadata response exceeded the 2 MiB safety limit")
    return payload


def _first_text(value: object) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    return value.strip() if isinstance(value, str) and value.strip() else None


def _parse_publication_date(value: object) -> date | None:
    if not isinstance(value, dict):
        return None
    parts = value.get("date-parts")
    if not isinstance(parts, list) or not parts or not isinstance(parts[0], list):
        return None
    numbers = parts[0]
    try:
        year = int(numbers[0])
        month = int(numbers[1]) if len(numbers) > 1 else 1
        day = int(numbers[2]) if len(numbers) > 2 else 1
        return date(year, month, day)
    except (IndexError, TypeError, ValueError):
        return None


def _crossref_source(message: dict[str, object], doi: str) -> ResearchSource:
    returned_doi = message.get("DOI")
    if not isinstance(returned_doi, str) or normalize_doi(returned_doi) != doi:
        raise MetadataProviderError("Crossref returned metadata for a different DOI")
    title = _first_text(message.get("title"))
    if title is None:
        raise MetadataProviderError("Crossref record does not contain a title")
    authors_data = message.get("author", [])
    authors = []
    if isinstance(authors_data, list):
        for author in authors_data:
            if not isinstance(author, dict):
                continue
            name = author.get("name")
            if not isinstance(name, str) or not name.strip():
                given = author.get("given", "")
                family = author.get("family", "")
                name = f"{given} {family}".strip()
            if isinstance(name, str) and name.strip():
                authors.append(name.strip())
    type_map = {
        "journal-article": SourceType.JOURNAL_ARTICLE,
        "book": SourceType.BOOK,
        "book-chapter": SourceType.BOOK_CHAPTER,
        "proceedings-article": SourceType.CONFERENCE_PAPER,
        "report": SourceType.TECHNICAL_REPORT,
        "report-series": SourceType.TECHNICAL_REPORT,
        "dissertation": SourceType.THESIS,
        "dataset": SourceType.DATASET,
        "standard": SourceType.STANDARD,
    }
    raw_type = message.get("type")
    if not isinstance(raw_type, str):
        raw_type = ""
    source_type = type_map.get(raw_type, SourceType.OTHER)
    language = message.get("language")
    language = (
        language[:2].lower()
        if isinstance(language, str) and len(language) >= 2
        else None
    )
    if language and re.fullmatch(r"[a-z]{2}", language) is None:
        language = None
    return ResearchSource(
        title=title,
        source_type=source_type,
        authors=tuple(authors),
        publisher=(
            message.get("publisher")
            if isinstance(message.get("publisher"), str)
            else None
        ),
        publication_date=(
            _parse_publication_date(message.get("published-print"))
            or _parse_publication_date(message.get("published-online"))
            or _parse_publication_date(message.get("issued"))
        ),
        doi=returned_doi,
        url=message.get("URL") if isinstance(message.get("URL"), str) else None,
        language=language,
    )


def _datacite_source(data: dict[str, object], doi: str) -> ResearchSource:
    attributes = data.get("attributes")
    if not isinstance(attributes, dict):
        raise MetadataProviderError("DataCite response does not contain attributes")
    returned_doi = attributes.get("doi") or data.get("id")
    if not isinstance(returned_doi, str) or normalize_doi(returned_doi) != doi:
        raise MetadataProviderError("DataCite returned metadata for a different DOI")
    titles = attributes.get("titles")
    title = None
    if isinstance(titles, list):
        for item in titles:
            if isinstance(item, dict) and isinstance(item.get("title"), str):
                title = item["title"].strip()
                if title:
                    break
    if not title:
        raise MetadataProviderError("DataCite record does not contain a title")
    creators = attributes.get("creators", [])
    authors = []
    if isinstance(creators, list):
        for creator in creators:
            if not isinstance(creator, dict):
                continue
            name = creator.get("name")
            if not isinstance(name, str) or not name.strip():
                given = creator.get("givenName", "")
                family = creator.get("familyName", "")
                name = f"{given} {family}".strip()
            if isinstance(name, str) and name.strip():
                authors.append(name.strip())
    types = attributes.get("types")
    raw_type = types.get("resourceTypeGeneral") if isinstance(types, dict) else None
    if not isinstance(raw_type, str):
        raw_type = ""
    type_map = {
        "Dataset": SourceType.DATASET,
        "Book": SourceType.BOOK,
        "BookChapter": SourceType.BOOK_CHAPTER,
        "JournalArticle": SourceType.JOURNAL_ARTICLE,
        "ConferencePaper": SourceType.CONFERENCE_PAPER,
        "Standard": SourceType.STANDARD,
        "Dissertation": SourceType.THESIS,
        "Report": SourceType.TECHNICAL_REPORT,
    }
    publication_date = None
    language = attributes.get("language")
    language = (
        language[:2].lower()
        if isinstance(language, str) and len(language) >= 2
        else None
    )
    if language and re.fullmatch(r"[a-z]{2}", language) is None:
        language = None
    return ResearchSource(
        title=title,
        source_type=type_map.get(raw_type, SourceType.OTHER),
        authors=tuple(authors),
        publisher=(
            attributes.get("publisher")
            if isinstance(attributes.get("publisher"), str)
            else None
        ),
        publication_date=publication_date,
        doi=returned_doi,
        url=attributes.get("url") if isinstance(attributes.get("url"), str) else None,
        language=language,
    )


class ResearchIntakeService:
    """Import metadata and local PDF text while preserving source provenance."""

    def __init__(
        self,
        source_repository: ResearchSourceRepository,
        intake_repository: ResearchIntakeRepository,
        database_path: str | Path | None = None,
        *,
        http_get: Callable[[str], bytes | None] | None = None,
    ) -> None:
        self._sources = source_repository
        self._intakes = intake_repository
        self._database_path = database_path
        self._http_get = http_get or _default_http_get

    @property
    def artifact_directory(self) -> Path:
        database = (
            Path(self._database_path)
            if self._database_path
            else default_database_path()
        )
        return database.parent / "research-intake"

    def import_doi(self, doi_value: str) -> ResearchIntake:
        doi = normalize_doi(doi_value)
        key = _input_key(doi)
        existing_intake = self._intakes.get_by_input(ResearchIntakeKind.DOI, key)
        if existing_intake is not None:
            return existing_intake
        existing_source = self._sources.find_by_doi(doi)
        provider = "existing_catalogue"
        if existing_source is None:
            encoded = urllib.parse.quote(doi, safe="/")
            crossref_payload = self._http_get(
                f"https://api.crossref.org/works/{encoded}"
            )
            if crossref_payload is not None:
                try:
                    response = json.loads(crossref_payload)
                    message = (
                        response.get("message") if isinstance(response, dict) else None
                    )
                    if not isinstance(message, dict):
                        raise MetadataProviderError(
                            "Crossref response has no message object"
                        )
                    source = _crossref_source(message, doi)
                    provider = "crossref"
                except (
                    UnicodeDecodeError,
                    json.JSONDecodeError,
                    TypeError,
                    ValueError,
                ) as exc:
                    raise MetadataProviderError(
                        f"Invalid Crossref metadata: {exc}"
                    ) from exc
            else:
                datacite_payload = self._http_get(
                    f"https://api.datacite.org/dois/{encoded}"
                )
                if datacite_payload is None:
                    raise MetadataNotFoundError(
                        f"DOI {doi} was not found in Crossref or the "
                        "public DataCite API."
                    )
                try:
                    response = json.loads(datacite_payload)
                    data = response.get("data") if isinstance(response, dict) else None
                    if not isinstance(data, dict):
                        raise MetadataProviderError(
                            "DataCite response has no data object"
                        )
                    source = _datacite_source(data, doi)
                    provider = "datacite"
                except (
                    UnicodeDecodeError,
                    json.JSONDecodeError,
                    TypeError,
                    ValueError,
                ) as exc:
                    raise MetadataProviderError(
                        f"Invalid DataCite metadata: {exc}"
                    ) from exc
            try:
                self._sources.save_source(source)
            except DuplicateDOIError:
                existing_source = self._sources.find_by_doi(doi)
                if existing_source is None:
                    raise
            else:
                existing_source = source
        intake = ResearchIntake(
            source_id=existing_source.source_id,
            kind=ResearchIntakeKind.DOI,
            input_key=key,
            submitted_value=doi_value.strip(),
            provider=provider,
            retrieved_at=datetime.now(UTC),
        )
        return self._intakes.save(intake)

    def import_url(
        self,
        url: str,
        *,
        title: str,
        authors: tuple[str, ...] = (),
        publisher: str | None = None,
        publication_date: date | None = None,
        language: str | None = None,
    ) -> ResearchIntake:
        normalized_url = normalize_reference_url(url)
        key = _input_key(normalized_url)
        existing = self._intakes.get_by_input(ResearchIntakeKind.URL, key)
        if existing is not None:
            return existing
        source = ResearchSource(
            title=title,
            source_type=SourceType.WEBSITE,
            authors=authors,
            publisher=publisher,
            publication_date=publication_date,
            url=normalized_url,
            language=language,
        )
        self._sources.save_source(source)
        intake = ResearchIntake(
            source_id=source.source_id,
            kind=ResearchIntakeKind.URL,
            input_key=key,
            submitted_value=url,
            provider="user_supplied",
            retrieved_at=datetime.now(UTC),
        )
        return self._intakes.save(intake)

    def import_pdf(
        self,
        path: str | Path,
        *,
        title: str | None = None,
        source_type: SourceType = SourceType.OTHER,
        authors: tuple[str, ...] = (),
        doi: str | None = None,
        url: str | None = None,
        publisher: str | None = None,
        language: str | None = None,
        submitted_value: str | None = None,
        provider: str = "pypdf",
    ) -> ResearchIntake:
        if submitted_value is not None and not submitted_value.strip():
            raise PDFIntakeError("Submitted PDF provenance value cannot be empty")
        if not provider.strip():
            raise PDFIntakeError("PDF intake provider cannot be empty")
        original = Path(path).expanduser()
        if not original.is_file():
            raise PDFIntakeError(f"PDF file does not exist: {original}")
        try:
            size = original.stat().st_size
            if size <= 0 or size > MAX_PDF_BYTES:
                raise PDFIntakeError("PDF size must be between 1 byte and 50 MiB")
            payload = original.read_bytes()
            if len(payload) > MAX_PDF_BYTES:
                raise PDFIntakeError("PDF size must not exceed 50 MiB")
        except OSError as exc:
            raise PDFIntakeError(f"Could not read PDF file: {exc}") from exc
        if b"%PDF-" not in payload[:1024]:
            raise PDFIntakeError("Input file does not have a valid PDF header")
        digest = _sha256(payload)
        key = digest
        existing = self._intakes.get_by_input(ResearchIntakeKind.PDF, key)
        if existing is not None:
            return existing
        try:
            reader = PdfReader(io.BytesIO(payload), strict=False)
            if reader.is_encrypted:
                raise PDFIntakeError("Encrypted PDFs are not supported in this phase")
            page_count = len(reader.pages)
            if page_count < 1 or page_count > MAX_PDF_PAGES:
                raise PDFIntakeError("PDF must contain between 1 and 1000 pages")
            page_text = []
            total_characters = 0
            for page in reader.pages:
                extracted = page.extract_text() or ""
                total_characters += len(extracted)
                if total_characters > MAX_EXTRACTED_CHARACTERS:
                    raise PDFIntakeError(
                        "Extracted PDF text exceeded the 10-million-character "
                        "safety limit"
                    )
                page_text.append(extracted)
            extracted_text = "\n\n".join(page_text).strip()
            metadata = reader.metadata
        except PDFIntakeError:
            raise
        except Exception as exc:
            raise PDFIntakeError(f"Could not parse PDF: {exc}") from exc

        resolved_title = title or (
            str(metadata.title).strip()
            if metadata and metadata.title and str(metadata.title).strip()
            else original.stem
        )
        resolved_authors = authors
        if not resolved_authors and metadata and metadata.author:
            resolved_authors = (str(metadata.author).strip(),)
        source = ResearchSource(
            title=resolved_title,
            source_type=source_type,
            authors=resolved_authors,
            publisher=publisher,
            doi=doi,
            url=url,
            language=language,
        )
        stored_name = f"{digest}.pdf"
        text_name = f"{digest}.txt"
        self.artifact_directory.mkdir(parents=True, exist_ok=True)
        pdf_path = self.artifact_directory / stored_name
        text_path = self.artifact_directory / text_name
        created_pdf = self._write_content_addressed(pdf_path, payload)
        created_text = False
        try:
            if extracted_text:
                created_text = self._write_content_addressed(
                    text_path, extracted_text.encode("utf-8")
                )
            existing_source = (
                self._sources.find_by_doi(doi) if doi is not None else None
            )
            if existing_source is not None:
                source = existing_source
            else:
                try:
                    self._sources.save_source(source)
                except DuplicateDOIError:
                    if doi is None:
                        raise
                    existing_source = self._sources.find_by_doi(doi)
                    if existing_source is None:
                        raise
                    source = existing_source
            intake = ResearchIntake(
                source_id=source.source_id,
                kind=ResearchIntakeKind.PDF,
                input_key=key,
                submitted_value=submitted_value or str(original),
                provider=provider,
                retrieved_at=datetime.now(UTC),
                original_filename=original.name,
                sha256=digest,
                file_path=f"research-intake/{stored_name}",
                extracted_text_path=(
                    f"research-intake/{text_name}" if extracted_text else None
                ),
                page_count=page_count,
                extraction_status=(
                    ExtractionStatus.COMPLETE
                    if extracted_text
                    else ExtractionStatus.EMPTY
                ),
            )
            return self._intakes.save(intake)
        except Exception:
            if created_pdf:
                pdf_path.unlink(missing_ok=True)
            if created_text:
                text_path.unlink(missing_ok=True)
            raise

    @staticmethod
    def _write_content_addressed(path: Path, payload: bytes) -> bool:
        if path.exists():
            if _sha256(path.read_bytes()) != _sha256(payload):
                raise PDFIntakeError(
                    "Content-addressed artifact does not match its digest"
                )
            return False
        temporary_name = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=path.parent, prefix=".intake-", delete=False
            ) as temporary:
                temporary_name = temporary.name
                temporary.write(payload)
                temporary.flush()
                os.fsync(temporary.fileno())
            try:
                os.link(temporary_name, path)
            except FileExistsError as exc:
                if _sha256(path.read_bytes()) != _sha256(payload):
                    raise PDFIntakeError(
                        "Conflicting content-addressed artifact"
                    ) from exc
                return False
            return True
        finally:
            if temporary_name:
                Path(temporary_name).unlink(missing_ok=True)

    def get_intake(self, intake_id: UUID) -> ResearchIntake | None:
        return self._intakes.get(intake_id)

    def list_intakes(
        self,
        *,
        review_status: ResearchReviewStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[ResearchIntake, ...]:
        return self._intakes.list_intakes(
            review_status=review_status, limit=limit, offset=offset
        )

    def review_intake(
        self, intake_id: UUID, decision: ResearchReviewStatus
    ) -> ResearchIntake | None:
        return self._intakes.review(intake_id, decision, datetime.now(UTC))

    def read_extracted_pages(self, intake_id: UUID) -> tuple[str, ...]:
        """Re-extract page-separated text from the immutable stored PDF artifact."""
        intake = self._intakes.get(intake_id)
        if intake is None:
            raise ResearchIntakeError(f"Research intake {intake_id} was not found")
        if intake.kind is not ResearchIntakeKind.PDF or intake.file_path is None:
            raise ResearchIntakeError("This intake is not a stored PDF")
        path = self.artifact_directory / Path(intake.file_path).name
        try:
            payload = path.read_bytes()
            if _sha256(payload) != intake.sha256:
                raise PDFIntakeError("Stored PDF failed its SHA-256 integrity check")
            reader = PdfReader(io.BytesIO(payload), strict=False)
            if reader.is_encrypted or len(reader.pages) != intake.page_count:
                raise PDFIntakeError("Stored PDF metadata no longer matches its intake")
            pages = []
            total_characters = 0
            for page in reader.pages:
                page_text = page.extract_text() or ""
                total_characters += len(page_text)
                if total_characters > MAX_EXTRACTED_CHARACTERS:
                    raise PDFIntakeError(
                        "Extracted PDF text exceeded the 10-million-character limit"
                    )
                pages.append(page_text)
            return tuple(pages)
        except ResearchIntakeError:
            raise
        except Exception as exc:
            raise PDFIntakeError(f"Could not re-read stored PDF pages: {exc}") from exc

    def read_extracted_text(self, intake_id: UUID) -> str:
        intake = self._intakes.get(intake_id)
        if intake is None:
            raise ResearchIntakeError(f"Research intake {intake_id} was not found")
        if intake.extracted_text_path is None:
            raise ResearchIntakeError("This intake has no extractable PDF text")
        path = self.artifact_directory / Path(intake.extracted_text_path).name
        try:
            return path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ResearchIntakeError(f"Could not read extracted text: {exc}") from exc
