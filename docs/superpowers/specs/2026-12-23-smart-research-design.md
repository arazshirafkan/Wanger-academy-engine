# Phase 1: Smart Research Engine

**Status:** Completed (Phase 1 v1)  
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
- Persist normalized provider metadata snapshots rather than raw provider payloads, which may be subject to size and licensing limits.
- Persist run IDs, timestamps, query variants, provider identifiers, result order, source IDs, artifact hashes, extraction-method versions, and review decisions. The first release does not persist raw response digests or external API version identifiers; exact provider responses cannot be reconstructed.
- All generated candidate claims, conflict flags, and recommendations must be traceable to their input passages and source records.
- No credentials, personal tokens, private source content, or downloaded research documents may enter Git.

## Security and responsible acquisition

- External metadata and documents are untrusted input.
- SSRF protection must include redirect denial, hostname policy, DNS resolution checks, rejection of non-global IP addresses, bounded streaming reads, and response validation.
- Do not fetch arbitrary user URLs as a side effect of registering them.
- Acquire only from documented repository hosts after explicit user acknowledgement of open-access rights. The downloader does not bypass paywalls or independently verify licence/terms status; users remain responsible for confirming permitted use.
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

## Shipped implementation snapshot (Phase 1 v1)

The current draft implements the first end-to-end slice:

- OpenAlex and Crossref scholarly search adapters with provider isolation,
  deterministic ranking/deduplication, Persian-English query expansion, and
  immutable search-run/result history in schema v16.
- Transparent metadata-completeness signals using DOI, source type, citation
  metadata, publication date, authors, publisher/venue, and available URLs.
  These are not peer-review or scientific-validity scores.
- DOI metadata handoff to the existing intake service.
- User-confirmed direct PDF download from a strict repository host allowlist
  (`arxiv.org`, `export.arxiv.org`, `europepmc.org`,
  `pmc.ncbi.nlm.nih.gov`, `zenodo.org`, and `figshare.com`). DNS checks
  reject every non-global address and HTTPS sockets are pinned to validated IPs.
  Redirects, non-PDF content, and oversized responses are rejected. The CLI
  requires an explicit `--confirm-open-access` user acknowledgement; it does
  not bypass paywalls or independently certify licensing.
- Downloaded PDFs retain original URL/provider provenance and reuse existing
  content-addressed storage and page extraction.
- Persian/English factual and technical sentence candidates retain source/intake
  IDs, extraction-method version, confidence rationale, page numbers, and
  page-local character offsets.
- Candidate claims, potential cross-source conflicts, evidence-gap
  recommendations, and concrete scholarly source suggestions are persisted.
- Contradiction checks cover explicit negation and normalized numeric values
  across common SI/Persian length, pressure, force, mass, and percentage units.
  Overlapping ranges and incompatible dimensions are handled conservatively.
- Human review precedes candidate acceptance and conflict confirmation. CLI
  commands list and inspect candidates, conflicts, and recommendations.
- Accepted candidates can be promoted into the canonical claim/evidence model.
  Exact matching claims are reused, promotion is idempotent, and promotion is
  audited.

The sentence extraction and contradiction rules remain deterministic
heuristics, not scientific verification. Scanned PDFs/OCR, figures, tables,
equations, engineering drawings, full semantic claim understanding, temporal/
population/geographic scope reasoning, and source-dependency analysis are
future extensions, not capabilities claimed by Phase 1 v1.
