# Phase 1: Smart Research Engine

**Status:** In progress  
**Target schema:** v16+  
**Baseline:** main at b8187f976e19c12be0777d152dc8221dceb53072

## Objective

Extend the existing controlled Research Intake foundation into a reproducible research workflow that discovers scholarly and technical sources, acquires permitted documents, extracts page-addressable evidence and candidate claims, detects review-worthy conflicts, and recommends research gaps. The engine must remain useful without paid APIs, hosted services, model keys, or mandatory cloud infrastructure.

This phase is an evidence-assistance system, not an autonomous scientific authority. Extracted claims are candidates; contradiction flags are review leads; source scores are transparent heuristics. Nothing is silently treated as verified truth.

## Existing capabilities to reuse

- `ResearchSourceRepository` remains the canonical bibliographic catalogue.
- `ResearchIntakeService` remains the provenance-aware DOI, URL-registration, and local-PDF intake boundary.
- Existing `claims`, `claim_evidence_passages`, source relationships, and citation workflows remain canonical downstream editorial records.
- Existing SQLite migration discipline, immutable snapshots, CLI layering, and human review semantics remain mandatory.

Do not duplicate source records, DOI normalization, PDF storage, or existing evidence/citation entities.

## Functional workstreams

### 1. Discovery and search

- Provider adapters with a narrow, injectable contract.
- Initial public scholarly providers: OpenAlex and Crossref; provider failures are isolated and reported independently.
- Query normalization, language-aware query variants, bounded result counts, deterministic ranking, DOI/URL deduplication, and provider provenance.
- Persist search runs and result snapshots so a search can be reproduced and audited.
- Search results must distinguish provider metadata from user-reviewed source records.
- No scraping of arbitrary search-result pages and no provider credentials.

### 2. Source acquisition

- Reuse existing DOI metadata import and local PDF intake.
- Fetch full text only from explicit, documented, permitted acquisition routes.
- HTTPS-only, strict host policy, no credentials, no redirects, DNS/IP checks, content-type verification, byte/time/page/text limits, and SHA-256 verification.
- Never execute downloaded content or follow links embedded in documents.
- Unsupported or inaccessible full text remains a metadata-only source with a clear reason; do not bypass paywalls or access controls.

### 3. Document extraction

- Preserve page boundaries and source offsets.
- Extract selectable PDF text locally.
- Record extraction quality and empty/scanned-document status.
- Tables, figures, equations, OCR, and engineering drawings must be represented as unsupported or pending until a separately tested extractor exists; never silently claim they were parsed.
- Keep the original PDF and extracted text content-addressed and immutable.

### 4. Candidate claim and evidence extraction

- Extract candidate factual/technical statements from document text with exact page and passage provenance.
- Preserve verbatim evidence spans separately from normalized candidate claims.
- Record extraction method/version and confidence rationale.
- Avoid fabricated paraphrases, invented page numbers, unsupported citations, and automatic scientific approval.
- Allow multiple evidence passages to support or challenge one claim.

### 5. Contradiction analysis

- Compare high-overlap candidate statements from distinct source records.
- Flag explicit polarity conflicts and non-overlapping numeric intervals for supported, normalized unit dimensions.
- Treat equivalent unit conversions, overlapping ranges, and incompatible dimensions conservatively to reduce false positives.
- Do not infer date, population, geographic, or engineering-scope equivalence; these remain explicit human-review limitations.
- Show both original passages and source/page provenance.
- Never collapse disagreement into a single “correct” answer; human review resolves it.

### 6. Complementary-source recommendations

- Recommend missing source types, alternative search terms, relevant standards, datasets, reviews, and independent corroboration.
- Explain why each recommendation was produced and which evidence gap it addresses.
- Deduplicate recommendations and avoid treating provider popularity as scientific quality.
- Keep recommendations separate from accepted sources until reviewed.

## Data and architecture

- Add schema migrations transactionally and preserve all v15 data.
- Keep provider adapters, discovery orchestration, acquisition, extraction, analysis, repositories, and CLI separate.
- Store provider payload snapshots only when licensing and size constraints permit; otherwise store normalized metadata and a response digest.
- Persist run IDs, timestamps, query variants, provider versions, source IDs, artifact hashes, extraction versions, and review decisions.
- All generated candidate claims, conflict flags, and recommendations must be traceable to their input passages and source records.
- No credentials, personal tokens, private source content, or downloaded research documents may enter Git.

## Security and responsible acquisition

- External metadata and documents are untrusted input.
- SSRF protection must include redirect denial, hostname policy, DNS resolution checks, rejection of non-global IP addresses, bounded streaming reads, and response validation.
- Do not fetch arbitrary user URLs as a side effect of registering them.
- Respect publisher access controls, robots/terms where applicable, copyright, and repository licences. No paywall circumvention.
- Network operations require timeouts, response caps, retryable error classification, and deterministic tests with injected transports.

## CLI acceptance surface

The final command names may be refined during implementation, but must support:
- Search a topic and inspect provider-specific results.
- Import selected metadata into the existing catalogue.
- Acquire a permitted full-text PDF and preserve provenance.
- Inspect extracted text by page.
- List and inspect candidate claims and evidence passages.
- Review candidate claims and conflict flags.
- Inspect complementary-source recommendations and mark them reviewed/ignored.

## Definition of done

- All six workstreams above are implemented to their stated boundaries.
- Every search/provider and acquisition path has deterministic injected-transport tests, including malformed payloads, timeouts, rate limits, redirects, DNS/IP rejection, oversized bodies, duplicate results, and partial provider failure.
- PDF extraction tests cover page provenance, empty/scanned documents, malformed/encrypted PDFs, limits, and immutable artifact reuse.
- Claim/evidence tests prove exact source/page/offset traceability and prevent fabricated locations.
- Contradiction tests cover polarity, common unit conversions, numeric ranges, incompatible dimensions, same-source suppression, and source/candidate review gates.
- Recommendation tests prove gap rationale, deterministic ordering, and deduplication.
- Migration tests prove v15-to-current preservation and rollback.
- CLI tests cover success, validation errors, partial provider failures, and human review.
- Ruff lint/format and the full Ubuntu/Windows × Python 3.11/3.14 CI matrix pass.
- Documentation and README match shipped behavior.
- Changes are reviewed through a PR; no production upload, publishing, paid service, or secret is introduced.

## Current implementation snapshot (work in progress)

The current draft implements the first end-to-end slice:

- OpenAlex and Crossref search adapters, including available PDF links with access status kept separate.
- Search-run/result snapshots in schema v16, with immutable run and result records.
- DOI metadata handoff to the existing intake service.
- Direct PDF download from a strict repository host allowlist
  (`arxiv.org`, `export.arxiv.org`, `europepmc.org`,
  `pmc.ncbi.nlm.nih.gov`, `zenodo.org`, and `figshare.com`).
- DNS resolution checks reject every non-global address and the HTTPS socket is
  pinned to the selected validated IP. Redirects, non-PDF content, and
  oversized responses are rejected. The CLI requires an explicit
  `--confirm-open-access` acknowledgement.
- Downloaded PDFs retain the original URL/provider provenance and reuse the
  existing content-addressed PDF storage and page extraction.
- Candidate claims retain intake/source IDs, page numbers, and page-local
  character offsets. Candidate records, potential conflicts, and complementary
  topic recommendations are persisted in SQLite.
- Source intake review precedes candidate acceptance; both accepted sources and
  accepted candidates are required before confirming a potential contradiction.
- Accepted candidates can be explicitly promoted into the canonical claim and
  evidence-passage catalogue. Promotion reuses exact matching claims and is
  idempotent.

Still incomplete: richer candidate extraction; population-, date-, and
time-aware contradiction analysis; broader unit coverage and engineering
context; false-positive controls across technical contexts; independent-source/
dependency analysis; broader bilingual terminology beyond the initial curated
lexicon; and deeper end-to-end coverage. The current
sentence extraction and contradiction rules remain deterministic heuristics,
not scientific verification.

The first contradiction detector now compares a limited set of normalized SI
measurements (length, pressure, force, mass, and percentage) and respects
overlapping numeric intervals. It deliberately avoids comparing incompatible
dimensions. This remains a review heuristic, not a complete engineering
unit/context solver.
