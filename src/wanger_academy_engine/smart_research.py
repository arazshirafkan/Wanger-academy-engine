"""Provider-neutral scholarly discovery and deterministic evidence analysis.

This module deliberately labels extracted statements as candidates. It does not
perform scientific verification or silently promote generated material.
"""

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from wanger_academy_engine import __version__
from wanger_academy_engine.models import ResearchSource, SourceType, normalize_doi

MAX_SEARCH_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_SEARCH_RESULTS = 50
MAX_DOCUMENT_CHARACTERS = 10_000_000
_NEGATIONS = frozenset(
    {
        "not",
        "no",
        "never",
        "neither",
        "without",
        "cannot",
        "نیست",
        "نیستند",
        "ندارد",
        "ندارند",
        "نبود",
        "نبوده",
        "بدون",
        "هرگز",
    }
)
_NEGATION_PATTERN = re.compile(
    r"\b(?:not|no|never|neither|without|cannot)\b|"
    r"نیست(?:ند)?|ندار(?:د|ند)|نبود(?:ه)?|بدون|هرگز|نمی(?:‌|\s)?شود",
    re.IGNORECASE,
)
_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_MEASUREMENT_UNITS = {
    "mm": ("length", 0.001),
    "cm": ("length", 0.01),
    "m": ("length", 1.0),
    "km": ("length", 1000.0),
    "pa": ("pressure", 1.0),
    "kpa": ("pressure", 1000.0),
    "mpa": ("pressure", 1_000_000.0),
    "gpa": ("pressure", 1_000_000_000.0),
    "n/m2": ("pressure", 1.0),
    "n/m²": ("pressure", 1.0),
    "kn/m2": ("pressure", 1000.0),
    "kn/m²": ("pressure", 1000.0),
    "n": ("force", 1.0),
    "kn": ("force", 1000.0),
    "mn": ("force", 1_000_000.0),
    "g": ("mass", 0.001),
    "kg": ("mass", 1.0),
    "t": ("mass", 1000.0),
    "ton": ("mass", 1000.0),
    "tons": ("mass", 1000.0),
    "tonne": ("mass", 1000.0),
    "tonnes": ("mass", 1000.0),
    "%": ("percentage", 0.01),
    "میلی متر": ("length", 0.001),
    "سانتی متر": ("length", 0.01),
    "متر": ("length", 1.0),
    "کیلومتر": ("length", 1000.0),
    "پاسکال": ("pressure", 1.0),
    "کیلوپاسکال": ("pressure", 1000.0),
    "مگاپاسکال": ("pressure", 1_000_000.0),
    "گیگاپاسکال": ("pressure", 1_000_000_000.0),
    "نیوتن": ("force", 1.0),
    "کیلونیوتن": ("force", 1000.0),
    "مگانیوتن": ("force", 1_000_000.0),
    "گرم": ("mass", 0.001),
    "کیلوگرم": ("mass", 1.0),
    "تن": ("mass", 1000.0),
    "درصد": ("percentage", 0.01),
}
_MEASUREMENT_PATTERN = re.compile(
    r"(?<![\w.])(?P<start>-?\d+(?:,\d{3})*(?:\.\d+)?)"
    r"(?:\s*(?:-|–|—|to)\s*(?P<end>-?\d+(?:,\d{3})*(?:\.\d+)?))?"
    r"\s*(?P<unit>میلی متر|سانتی متر|کیلوپاسکال|مگاپاسکال|گیگاپاسکال|"
    r"کیلونیوتن|مگانیوتن|کیلوگرم|کیلومتر|پاسکال|نیوتن|درصد|گرم|متر|تن|"
    r"kN/m(?:2|²)|N/m(?:2|²)|tonnes?|tons?|MPa|GPa|kPa|Pa|"
    r"MN|kN|N|km|cm|mm|kg|g|m|t|%)?(?!\w)",
    re.IGNORECASE,
)
_DATE_PATTERN = re.compile(r"\b\d{4}-\d{1,2}-\d{1,2}\b")
_CLAIM_CUES = (
    "is",
    "are",
    "was",
    "were",
    "has",
    "have",
    "increases",
    "decreases",
    "causes",
    "caused",
    "reduces",
    "improves",
    "require",
    "requires",
    "reached",
    "measure",
    "measures",
    "measured",
    "found",
    "shows",
    "demonstrates",
    "approximately",
    "است",
    "هست",
    "بود",
    "دارد",
    "دارند",
    "داشت",
    "شامل",
    "باعث",
    "افزایش",
    "کاهش",
    "اندازه‌گیری",
    "اندازه گیری",
    "نشان می‌دهد",
    "گزارش می‌کند",
    "نیاز دارد",
    "می‌شود",
    "می‌گردد",
    "رسید",
    "برابر است",
    "میانگین",
    "ظرفیت",
    "مقاومت",
    "فشار",
    "سرعت",
    "درصد",
)
_STOP_WORDS = frozenset(
    "a an and are as at be been by for from in into is it of on or that the "
    "their this to was were with without study results using based "
    "does do has have و یا از به در که این آن برای با را تا بر یک نیز "
    "می شود شده است هستند بود بوده دارد دارند بدون اگر اما بنابراین "
    "همچنین می تواند میتواند".split()
)
_BILINGUAL_TERM_PAIRS = (
    ("reinforced concrete", "بتن مسلح"),
    ("civil engineering", "مهندسی عمران"),
    ("structural engineering", "مهندسی سازه"),
    ("engineering", "مهندسی"),
    ("earthquake engineering", "مهندسی زلزله"),
    ("bearing capacity", "ظرفیت باربری"),
    ("soil testing", "آزمایش خاک"),
    ("sustainable architecture", "معماری پایدار"),
    ("architecture", "معماری"),
    ("bridge", "پل"),
    ("concrete", "بتن"),
    ("steel", "فولاد"),
    ("foundation", "پی"),
    ("soil", "خاک"),
    ("geotechnical", "ژئوتکنیک"),
    ("seismic", "لرزه ای"),
    ("earthquake", "زلزله"),
    ("structural", "سازه ای"),
    ("structure", "سازه"),
    ("tunnel", "تونل"),
    ("dam", "سد"),
    ("wind", "باد"),
    ("strength", "مقاومت"),
    ("durability", "دوام"),
    ("construction", "ساخت"),
    ("sustainable", "پایدار"),
    ("facade", "نما"),
    ("design", "طراحی"),
    ("building", "ساختمان"),
    ("materials", "مصالح"),
    ("crack", "ترک"),
    ("settlement", "نشست"),
    ("seismic retrofit", "بهسازی لرزه ای"),
    ("seismic isolation", "جداسازی لرزه ای"),
    ("base isolation", "جداسازی پایه"),
    ("shear walls", "دیوارهای برشی"),
    ("shear wall", "دیوار برشی"),
    ("moment frame", "قاب خمشی"),
    ("braced frame", "قاب مهاربندی شده"),
    ("post-tensioned concrete", "بتن پس تنیده"),
    ("prestressed concrete", "بتن پیش تنیده"),
    ("compressive strength", "مقاومت فشاری"),
    ("tensile strength", "مقاومت کششی"),
    ("shear strength", "مقاومت برشی"),
    ("elastic modulus", "مدول الاستیسیته"),
    ("ductility", "شکل پذیری"),
    ("liquefaction", "روانگرایی"),
    ("slope stability", "پایداری شیب"),
    ("retaining wall", "دیوار حائل"),
    ("pile foundation", "پی شمعی"),
    ("shallow foundation", "پی سطحی"),
    ("deep foundation", "پی عمیق"),
    ("ground improvement", "بهسازی خاک"),
    ("soil settlement", "نشست خاک"),
    ("finite element", "اجزای محدود"),
    ("structural health monitoring", "پایش سلامت سازه"),
    ("life cycle assessment", "ارزیابی چرخه عمر"),
    ("embodied carbon", "کربن نهفته"),
    ("building envelope", "پوسته ساختمان"),
    ("thermal insulation", "عایق حرارتی"),
    ("daylighting", "نور روز"),
    ("ventilation", "تهویه"),
    ("acoustics", "آکوستیک"),
    ("masonry", "بنایی"),
    ("timber", "چوب"),
    ("urban planning", "برنامه ریزی شهری"),
    ("facade system", "سامانه نما"),
)


class SmartResearchError(RuntimeError):
    """Base error for smart-research operations."""


class SearchProviderError(SmartResearchError):
    """A search provider returned an unusable response."""


@dataclass(frozen=True, slots=True)
class SearchHit:
    """Normalized scholarly search result; not yet a reviewed source."""

    title: str
    provider: str
    url: str | None = None
    pdf_url: str | None = None
    doi: str | None = None
    authors: tuple[str, ...] = ()
    publication_date: date | None = None
    source_type: SourceType = SourceType.OTHER
    cited_by_count: int | None = None
    publisher: str | None = None


@dataclass(frozen=True, slots=True)
class SourceQualityAssessment:
    """Transparent metadata signals; not a certification of source credibility."""

    score: int
    signals: tuple[str, ...]
    warnings: tuple[str, ...]


_SOURCE_TYPE_WEIGHTS = {
    SourceType.JOURNAL_ARTICLE: 25,
    SourceType.CONFERENCE_PAPER: 20,
    SourceType.BOOK: 20,
    SourceType.BOOK_CHAPTER: 18,
    SourceType.TECHNICAL_REPORT: 18,
    SourceType.STANDARD: 20,
    SourceType.THESIS: 12,
    SourceType.DATASET: 10,
    SourceType.WEBSITE: 3,
    SourceType.OTHER: 0,
}


def assess_source_quality(hit: SearchHit) -> SourceQualityAssessment:
    """Score metadata completeness and publication signals without claiming truth."""
    if not isinstance(hit, SearchHit):
        raise TypeError("hit must be a SearchHit")
    score = 0
    signals = []
    warnings = []
    if hit.doi:
        score += 15
        signals.append("DOI metadata present")
    else:
        warnings.append("No DOI metadata")
    source_weight = _SOURCE_TYPE_WEIGHTS.get(hit.source_type, 0)
    if source_weight:
        score += source_weight
        signals.append(f"Recognized source type: {hit.source_type.value}")
    else:
        warnings.append("Source type is unclassified")
    if hit.cited_by_count is None:
        warnings.append("Citation metadata unavailable")
    elif type(hit.cited_by_count) is int and hit.cited_by_count >= 0:
        citations = hit.cited_by_count
        score += min(20, int(math.log10(citations + 1) * 5))
        signals.append(f"Citation metadata available: {citations}")
    else:
        warnings.append("Citation metadata is invalid")
    if hit.publication_date is not None:
        score += 10
        signals.append("Publication date present")
    else:
        warnings.append("Publication date missing")
    if hit.authors:
        score += 10
        signals.append("Author metadata present")
    else:
        warnings.append("Author metadata missing")
    if hit.publisher:
        score += 10
        signals.append("Publisher or venue metadata present")
    else:
        warnings.append("Publisher or venue metadata missing")
    if hit.url:
        score += 5
        signals.append("Source landing page available")
    if hit.pdf_url:
        score += 5
        signals.append("PDF URL advertised; access rights not verified")
    return SourceQualityAssessment(min(score, 100), tuple(signals), tuple(warnings))


class SearchProvider(Protocol):
    """Small adapter contract implemented by scholarly search providers."""

    name: str

    def search(self, query: str, limit: int) -> list[SearchHit]: ...


@dataclass(frozen=True, slots=True)
class ProviderFailure:
    provider: str
    message: str


@dataclass(frozen=True, slots=True)
class SearchReport:
    query: str
    results: tuple[SearchHit, ...]
    failures: tuple[ProviderFailure, ...]
    query_variants: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CandidateEvidence:
    page: int
    start: int
    end: int
    text: str
    source_id: str | None = None
    intake_id: str | None = None


@dataclass(frozen=True, slots=True)
class CandidateClaim:
    text: str
    evidence: CandidateEvidence
    method: str = "rule_based_sentence_candidate_v1"
    confidence_rationale: str = (
        "Matched a configured factual/technical sentence cue; no semantic "
        "or scientific verification was performed."
    )


@dataclass(frozen=True, slots=True)
class PotentialContradiction:
    first: CandidateClaim
    second: CandidateClaim
    reason: str
    review_required: bool = True


@dataclass(frozen=True, slots=True)
class ResearchRecommendation:
    term: str
    reason: str
    evidence_pages: tuple[int, ...]
    evidence_sources: tuple[str, ...] = ()
    suggested_sources: tuple[SearchHit, ...] = ()


def _http_get(url: str) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": f"WangerAcademyEngine/{__version__} (scholarly discovery)",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            if response.status != 200:
                raise SearchProviderError(
                    f"Provider returned HTTP status {response.status}"
                )
            if response.headers.get_content_type() not in (
                "application/json",
                "application/vnd.api+json",
            ):
                raise SearchProviderError("Provider returned a non-JSON response")
            payload = response.read(MAX_SEARCH_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise SearchProviderError(f"Provider returned HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SearchProviderError(f"Provider request failed: {exc}") from exc
    if len(payload) > MAX_SEARCH_RESPONSE_BYTES:
        raise SearchProviderError("Provider response exceeded the 2 MiB limit")
    return payload


def _date_from_parts(value: object) -> date | None:
    if not isinstance(value, list) or not value or not isinstance(value[0], list):
        return None
    parts = value[0]
    try:
        return date(
            int(parts[0]),
            int(parts[1]) if len(parts) > 1 else 1,
            int(parts[2]) if len(parts) > 2 else 1,
        )
    except (IndexError, TypeError, ValueError):
        return None


def _date_from_iso(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _normalise_hit(hit: SearchHit) -> SearchHit:
    if not isinstance(hit, SearchHit):
        raise TypeError("provider results must be SearchHit values")
    doi = normalize_doi(hit.doi) if hit.doi else None
    return SearchHit(
        title=hit.title.strip(),
        provider=hit.provider,
        url=hit.url.strip() if hit.url else None,
        pdf_url=hit.pdf_url.strip() if hit.pdf_url else None,
        publisher=hit.publisher.strip() if hit.publisher else None,
        doi=doi,
        authors=tuple(author.strip() for author in hit.authors if author.strip()),
        publication_date=hit.publication_date,
        source_type=hit.source_type,
        cited_by_count=(
            hit.cited_by_count
            if type(hit.cited_by_count) is int and hit.cited_by_count >= 0
            else None
        ),
    )


class CrossrefSearchProvider:
    """Anonymous Crossref bibliographic search adapter."""

    name = "crossref"

    def __init__(self, http_get: Callable[[str], bytes] = _http_get) -> None:
        self._http_get = http_get

    def search(self, query: str, limit: int) -> list[SearchHit]:
        url = "https://api.crossref.org/works?" + urllib.parse.urlencode(
            {
                "query": query,
                "rows": min(limit, 50),
                "select": "DOI,title,author,publisher,published,URL,type,link",
            }
        )
        try:
            payload = json.loads(self._http_get(url))
            items = payload["message"]["items"]
        except (KeyError, TypeError, ValueError) as exc:
            raise SearchProviderError(
                f"Invalid Crossref search response: {exc}"
            ) from exc
        results = []
        for item in items:
            if not isinstance(item, dict):
                continue
            titles = item.get("title")
            title = titles[0].strip() if isinstance(titles, list) and titles else ""
            if not title:
                continue
            authors = []
            for author in item.get("author", []):
                if isinstance(author, dict):
                    name = " ".join(
                        part
                        for part in (author.get("given"), author.get("family"))
                        if isinstance(part, str) and part.strip()
                    )
                    if name:
                        authors.append(name)
            kind = item.get("type")
            source_type = {
                "journal-article": SourceType.JOURNAL_ARTICLE,
                "book": SourceType.BOOK,
                "book-chapter": SourceType.BOOK_CHAPTER,
                "proceedings-article": SourceType.CONFERENCE_PAPER,
                "report": SourceType.TECHNICAL_REPORT,
            }.get(kind, SourceType.OTHER)
            links = item.get("link")
            if not isinstance(links, list):
                links = []
            pdf_url = next(
                (
                    link.get("URL")
                    for link in links
                    if isinstance(link, dict)
                    and link.get("content-type") == "application/pdf"
                    and isinstance(link.get("URL"), str)
                ),
                None,
            )
            results.append(
                _normalise_hit(
                    SearchHit(
                        title=title,
                        provider=self.name,
                        doi=item.get("DOI"),
                        url=item.get("URL"),
                        pdf_url=pdf_url,
                        publisher=item.get("publisher"),
                        authors=tuple(authors),
                        publication_date=_date_from_parts(
                            item.get("published", {}).get("date-parts")
                            if isinstance(item.get("published"), dict)
                            else None
                        ),
                        source_type=source_type,
                    )
                )
            )
        return results[:limit]


class OpenAlexSearchProvider:
    """Public OpenAlex works search adapter; no API key is required."""

    name = "openalex"

    def __init__(self, http_get: Callable[[str], bytes] = _http_get) -> None:
        self._http_get = http_get

    def search(self, query: str, limit: int) -> list[SearchHit]:
        url = "https://api.openalex.org/works?" + urllib.parse.urlencode(
            {
                "search": query,
                "per-page": min(limit, 50),
                "select": (
                    "id,doi,title,publication_date,authorships,"
                    "primary_location,best_oa_location,cited_by_count,type"
                ),
            }
        )
        try:
            payload = json.loads(self._http_get(url))
            items = payload["results"]
        except (KeyError, TypeError, ValueError) as exc:
            raise SearchProviderError(
                f"Invalid OpenAlex search response: {exc}"
            ) from exc
        results = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("title"), str):
                continue
            authors = []
            for authorship in item.get("authorships", []):
                author = (
                    authorship.get("author") if isinstance(authorship, dict) else None
                )
                name = author.get("display_name") if isinstance(author, dict) else None
                if isinstance(name, str) and name.strip():
                    authors.append(name.strip())
            location = item.get("primary_location")
            best_location = item.get("best_oa_location")
            source = (
                location.get("landing_page_url") if isinstance(location, dict) else None
            )
            pdf_url = (
                best_location.get("pdf_url")
                if isinstance(best_location, dict)
                else None
            )
            if not isinstance(pdf_url, str) and isinstance(location, dict):
                pdf_url = location.get("pdf_url")
            venue = location.get("source") if isinstance(location, dict) else None
            publisher = venue.get("display_name") if isinstance(venue, dict) else None
            results.append(
                _normalise_hit(
                    SearchHit(
                        title=item["title"],
                        provider=self.name,
                        doi=item.get("doi"),
                        url=source or item.get("id"),
                        pdf_url=pdf_url if isinstance(pdf_url, str) else None,
                        publisher=publisher if isinstance(publisher, str) else None,
                        authors=tuple(authors),
                        publication_date=_date_from_iso(item.get("publication_date")),
                        cited_by_count=(
                            item.get("cited_by_count")
                            if isinstance(item.get("cited_by_count"), int)
                            else None
                        ),
                    )
                )
            )
        return results[:limit]


def build_bilingual_query_variants(query: str) -> tuple[str, ...]:
    """Return the original query and one conservative lexicon-based translation."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")
    original = query.strip()
    normalized = original.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    translations = {}
    for english, persian in _BILINGUAL_TERM_PAIRS:
        translations[english.casefold()] = persian
        translations[persian.casefold()] = english
    alternatives = sorted(translations, key=len, reverse=True)
    pattern = re.compile(
        r"(?<!\w)(" + "|".join(re.escape(term) for term in alternatives) + r")(?!\w)",
        re.IGNORECASE,
    )
    translated = pattern.sub(
        lambda match: translations[match.group(0).casefold()], normalized
    )
    if translated.casefold() == normalized.casefold():
        return (original,)
    return (original, translated)


class SmartResearchService:
    """Coordinate public providers and deterministic candidate analysis."""

    def __init__(
        self,
        providers: Iterable[SearchProvider] | None = None,
    ) -> None:
        self._providers = (
            tuple(providers)
            if providers is not None
            else (OpenAlexSearchProvider(), CrossrefSearchProvider())
        )

    def search(self, query: str, *, limit: int = 20) -> SearchReport:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must be a non-empty string")
        if type(limit) is not int or not 1 <= limit <= MAX_SEARCH_RESULTS:
            raise ValueError("limit must be between 1 and 50")
        query_variants = build_bilingual_query_variants(query)
        results: list[SearchHit] = []
        failures: list[ProviderFailure] = []
        for provider in self._providers:
            provider_errors = []
            for variant in query_variants:
                try:
                    provider_hits = provider.search(variant, limit)
                except SearchProviderError as exc:
                    provider_errors.append(f"query {variant!r}: {exc}")
                    continue
                for hit in provider_hits:
                    try:
                        results.append(_normalise_hit(hit))
                    except (AttributeError, TypeError, ValueError) as exc:
                        provider_errors.append(
                            f"query {variant!r}: invalid result: {exc}"
                        )
            if provider_errors:
                failures.append(
                    ProviderFailure(provider.name, "; ".join(provider_errors))
                )
        unique: dict[str, SearchHit] = {}
        for hit in results:
            key = (
                f"doi:{hit.doi}"
                if hit.doi
                else (f"url:{hit.url}" if hit.url else f"title:{hit.title.casefold()}")
            )
            current = unique.get(key)
            if current is None or (hit.cited_by_count or 0) > (
                current.cited_by_count or 0
            ):
                unique[key] = hit
        terms = set().union(*(_tokens(variant) for variant in query_variants))
        ranked = sorted(
            unique.values(),
            key=lambda hit: (
                -len(terms.intersection(_tokens(hit.title))),
                -assess_source_quality(hit).score,
                -(hit.cited_by_count or 0),
                hit.title.casefold(),
                hit.provider,
            ),
        )
        return SearchReport(
            query.strip(),
            tuple(ranked[:limit]),
            tuple(failures),
            query_variants,
        )

    def recommend_sources(
        self,
        query: str,
        claims: Iterable[CandidateClaim],
        *,
        limit: int = 3,
        sources_per_topic: int = 3,
    ) -> tuple[ResearchRecommendation, ...]:
        """Search evidence-gap topics and attach concrete scholarly suggestions."""
        if type(limit) is not int or not 1 <= limit <= 5:
            raise ValueError("limit must be between 1 and 5")
        if type(sources_per_topic) is not int or not 1 <= sources_per_topic <= 5:
            raise ValueError("sources_per_topic must be between 1 and 5")
        topics = recommend_complementary_topics(query, claims, limit=limit)
        seen: set[str] = set()
        recommendations = []
        for topic in topics:
            report = self.search(
                f"{query.strip()} {topic.term}", limit=sources_per_topic
            )
            selected = []
            for hit in report.results:
                if hit.doi:
                    key = f"doi:{hit.doi}"
                elif hit.url:
                    key = f"url:{hit.url}"
                else:
                    key = f"title:{hit.title.casefold()}"
                if key in seen:
                    continue
                seen.add(key)
                selected.append(hit)
            recommendations.append(
                ResearchRecommendation(
                    term=topic.term,
                    reason=topic.reason,
                    evidence_pages=topic.evidence_pages,
                    evidence_sources=topic.evidence_sources,
                    suggested_sources=tuple(selected),
                )
            )
        return tuple(recommendations)

    @staticmethod
    def to_source(hit: SearchHit) -> ResearchSource:
        """Convert reviewed search metadata into the existing catalogue model."""
        if not isinstance(hit, SearchHit):
            raise TypeError("hit must be a SearchHit")
        return ResearchSource(
            title=hit.title,
            source_type=hit.source_type,
            authors=hit.authors,
            publication_date=hit.publication_date,
            doi=hit.doi,
            url=hit.url,
        )


def _tokens(value: str) -> list[str]:
    normalized = (
        value.translate(_PERSIAN_DIGITS)
        .replace("ي", "ی")
        .replace("ك", "ک")
        .replace("\u200c", " ")
    )
    return [
        token.casefold()
        for token in re.findall(r"[\w-]{3,}", normalized, re.UNICODE)
        if token.casefold() not in _STOP_WORDS
    ]


def extract_candidate_claims(
    pages: Iterable[str],
    *,
    source_id: str | None = None,
    intake_id: str | None = None,
    max_characters: int = MAX_DOCUMENT_CHARACTERS,
) -> tuple[CandidateClaim, ...]:
    """Extract sentence candidates with exact page-local character offsets.

    The heuristic intentionally favours precision over recall. It does not
    paraphrase, infer missing context, or claim that a sentence is true.
    """
    claims: list[CandidateClaim] = []
    consumed = 0
    for page_number, page_text in enumerate(pages, start=1):
        if not isinstance(page_text, str):
            raise TypeError("each page must be text")
        consumed += len(page_text)
        if consumed > max_characters:
            raise ValueError("document text exceeds the configured character limit")
        for match in re.finditer(r"[^.!?؟؛\n]+[.!?؟؛]?", page_text):
            sentence = match.group().strip()
            if len(sentence) < 35 or len(sentence) > 1200:
                continue
            lowered = sentence.casefold()
            if not any(
                re.search(rf"\b{re.escape(cue)}\b", lowered) for cue in _CLAIM_CUES
            ):
                continue
            leading = len(match.group()) - len(match.group().lstrip())
            start = match.start() + leading
            end = start + len(sentence)
            claims.append(
                CandidateClaim(
                    sentence,
                    CandidateEvidence(
                        page=page_number,
                        start=start,
                        end=end,
                        text=sentence,
                        source_id=source_id,
                        intake_id=intake_id,
                    ),
                )
            )
    return tuple(claims)


def _claim_signature(
    text: str,
) -> tuple[set[str], dict[str, tuple[tuple[float, float], ...]], bool]:
    normalized_text = (
        text.translate(_PERSIAN_DIGITS)
        .replace("ي", "ی")
        .replace("ك", "ک")
        .replace("\u200c", " ")
        .replace("٬", ",")
        .replace("٫", ".")
    )
    without_dates = _DATE_PATTERN.sub(" ", normalized_text)
    measurements: dict[str, list[tuple[float, float]]] = {}
    numeric_tokens: set[str] = set()
    for match in _MEASUREMENT_PATTERN.finditer(without_dates):
        start_text = match.group("start")
        end_text = match.group("end")
        start_value = float(start_text.replace(",", ""))
        end_value = start_value
        if end_text is not None:
            end_value = float(end_text.replace(",", ""))
        unit = (match.group("unit") or "").casefold()
        dimension, scale = _MEASUREMENT_UNITS.get(unit, ("unitless", 1.0))
        if not unit and 1900 <= start_value <= 2100:
            continue
        lower, upper = sorted((start_value * scale, end_value * scale))
        measurements.setdefault(dimension, []).append(
            (round(lower, 9), round(upper, 9))
        )
        numeric_tokens.update(re.findall(r"\d+", start_text))
        numeric_tokens.add(start_text)
        if end_text is not None:
            numeric_tokens.update(re.findall(r"\d+", end_text))
            numeric_tokens.add(end_text)
        if unit:
            numeric_tokens.add(unit)
    tokens = set(_tokens(without_dates)) - numeric_tokens - _NEGATIONS
    negated = bool(_NEGATION_PATTERN.search(normalized_text.casefold()))
    return (
        tokens,
        {key: tuple(value) for key, value in measurements.items()},
        negated,
    )


def _measurements_conflict(
    first: dict[str, tuple[tuple[float, float], ...]],
    second: dict[str, tuple[tuple[float, float], ...]],
) -> str | None:
    for dimension in sorted(set(first) & set(second)):
        overlaps = any(
            first_start <= second_end and second_start <= first_end
            for first_start, first_end in first[dimension]
            for second_start, second_end in second[dimension]
        )
        if not overlaps:
            return dimension
    return None


def detect_potential_contradictions(
    claims: Iterable[CandidateClaim],
    *,
    minimum_similarity: float = 0.55,
    require_distinct_sources: bool = False,
) -> tuple[PotentialContradiction, ...]:
    """Flag possible polarity or numeric conflicts for human review."""
    items = tuple(claims)
    if not 0.0 <= minimum_similarity <= 1.0:
        raise ValueError("minimum_similarity must be between 0 and 1")
    conflicts = []
    for index, first in enumerate(items):
        first_tokens, first_numbers, first_negated = _claim_signature(first.text)
        for second in items[index + 1 :]:
            if require_distinct_sources and (
                first.evidence.source_id is None
                or second.evidence.source_id is None
                or first.evidence.source_id == second.evidence.source_id
            ):
                continue
            second_tokens, second_numbers, second_negated = _claim_signature(
                second.text
            )
            if not first_tokens or not second_tokens:
                continue
            similarity = len(first_tokens & second_tokens) / len(
                first_tokens | second_tokens
            )
            if similarity < minimum_similarity:
                continue
            reason = None
            if (
                first_negated != second_negated
                and len(first_tokens & second_tokens) >= 3
            ):
                reason = "similar statements have different explicit negation"
            else:
                conflicting_dimension = _measurements_conflict(
                    first_numbers, second_numbers
                )
                if conflicting_dimension is not None:
                    reason = (
                        "similar statements contain non-overlapping normalized "
                        f"numeric values for {conflicting_dimension}"
                    )
            if reason:
                conflicts.append(PotentialContradiction(first, second, reason))
    return tuple(conflicts)


def recommend_complementary_topics(
    query: str, claims: Iterable[CandidateClaim], *, limit: int = 8
) -> tuple[ResearchRecommendation, ...]:
    """Suggest underrepresented technical terms visible in extracted evidence."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")
    if type(limit) is not int or not 1 <= limit <= 30:
        raise ValueError("limit must be between 1 and 30")
    items = tuple(claims)
    query_terms = set(_tokens(query))
    frequencies: Counter[str] = Counter()
    pages: dict[str, set[int]] = {}
    sources: dict[str, set[str]] = {}
    for claim in items:
        for term in set(_tokens(claim.text)) - query_terms:
            frequencies[term] += 1
            pages.setdefault(term, set()).add(claim.evidence.page)
            if claim.evidence.source_id is not None:
                sources.setdefault(term, set()).add(claim.evidence.source_id)
    ranked = sorted(
        frequencies,
        key=lambda term: (-len(pages[term]), -frequencies[term], term),
    )
    return tuple(
        ResearchRecommendation(
            term=term,
            reason=(
                "appears in extracted claims but is not covered by the original query"
            ),
            evidence_pages=tuple(sorted(pages[term])),
            evidence_sources=tuple(sorted(sources.get(term, set()))),
        )
        for term in ranked[:limit]
    )
