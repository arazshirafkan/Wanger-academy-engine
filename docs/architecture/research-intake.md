# Research Intake Architecture

**Status:** Implemented in Phase 1  
**Schema:** v10  
**Runtime:** Python standard library plus the open-source `pypdf` package  
**External metadata providers:** public Crossref REST API and public DataCite REST API

## 1. Purpose

Research Intake turns user-supplied DOI identifiers, web references, and local
PDF files into reusable catalogue records while preserving where the metadata
came from, when it was retrieved, and whether a person has reviewed it.

An intake record is provenance and workflow state. It is not a scientific
verification result. A metadata lookup succeeding does not prove that a paper
is sound, peer reviewed, current, or relevant.

## 2. Supported intake modes

### 2.1 DOI metadata lookup

`research intake doi <doi>` looks up a DOI in this order:

1. Reuse an existing catalogue source with the normalized DOI, without making
   a network request.
2. Request one record from the public Crossref REST API.
3. If Crossref returns not found, request the public DataCite REST API.
4. If neither public registry has a findable record, return a clear not-found
   result and do not create a placeholder source.

Only HTTPS GET requests are made. No API key, account, paid tier, or email
address is required. Requests are sequential, have a 10-second timeout, use a
descriptive User-Agent, and reject responses larger than 2 MiB. HTTP 429 is
reported as a retryable provider limit. The DOI input is URL-encoded.

Crossref's anonymous public pool is used to avoid collecting a personal
contact address. DataCite's public API is used without authentication.
Provider results are cached by the existing normalized DOI catalogue key and
by the unique intake input key, so repeat imports do not repeatedly call the
providers.

Imported fields are limited to bibliographic metadata: title, creators,
publisher, publication date where supplied, DOI, landing URL, language, and
resource type. Abstracts are intentionally not imported because publisher or
author copyright may apply to abstract text. Missing provider fields remain
missing; the importer does not guess them.

The public DataCite API exposes Findable records. A DOI not found in these
public endpoints may still exist in a non-public or non-findable state.

### 2.2 URL reference registration

`research intake url <url> --title <title>` registers a user-supplied web
reference as a `website` catalogue source. Optional authors, publisher,
publication date, and language are explicitly user-supplied.

URL intake does not fetch the remote page, follow redirects, scrape metadata,
download files, or execute page content. It accepts absolute HTTP(S) URLs
without embedded credentials and rejects non-standard ports. The URL is
normalized for stable deduplication and its original submitted form is kept in
the intake provenance record.

This boundary is deliberate: arbitrary page fetching needs a separate SSRF,
DNS rebinding, redirect, content-type, size, robots/terms, and copyright
policy. It is not silently enabled by accepting a URL.

### 2.3 Local PDF intake

`research intake pdf <path>` reads a local PDF and stores a content-addressed
copy under `research-intake/` beside the selected SQLite database. The
filename is the SHA-256 digest, so identical files share one stored artifact.
The original filename and submitted local path are retained in the intake
record. The database stores relative artifact paths, not machine-specific
absolute storage paths.

The importer extracts selectable text locally with `pypdf` and stores it as
UTF-8 text beside the PDF. It can use an explicit title or fall back to the
embedded PDF title and then the original filename. Embedded author metadata is
used only when the user did not supply authors.

Safety limits:
- Maximum input size: 50 MiB.
- Maximum page count: 1,000.
- Maximum extracted text: 10 million characters.
- Reject non-PDF headers and encrypted PDFs.
- Write content-addressed artifacts through a temporary file and an exclusive
  hard-link publication step, without replacing an existing artifact.

If the PDF contains no selectable text, the intake is retained with extraction
status `empty`. This does not claim OCR was performed. Scanned documents,
handwriting, figures, tables, and engineering drawings may require separate
OCR or visual extraction work and human checking.

## 3. Persistence and provenance

Schema v10 adds `research_intakes`, separate from `research_sources`.

Each row stores:
- Stable intake UUID and the referenced reusable source UUID.
- Intake kind and SHA-256 input key for idempotency.
- Submitted input value and provider identifier.
- Retrieval and creation timestamps.
- Human review status and optional review timestamp.
- For PDFs: original filename, content SHA-256, relative stored path,
  extracted-text path, page count, and extraction status.

The unique key `(intake_kind, input_key)` prevents duplicate intake records
for the same normalized DOI, normalized URL, or PDF bytes. A source may have
multiple intake records from different origins or intake kinds. Source
catalogue identity remains governed by the existing normalized DOI uniqueness
rule.

Migration v9 to v10 is transactional, creates indexes for source and review
lookups, and checks foreign-key integrity. Existing catalogue, project,
claim, evidence, document, and revision records are preserved.

## 4. Human review semantics

Every new intake starts as `pending`. A user can mark it `accepted` or
`rejected` with the review command.

This status means only that a person reviewed the imported metadata or
extraction. It does not certify scientific truth, peer review, source
authenticity, licensing, or suitability for publication. The original source
record remains in the reusable catalogue regardless of the review decision.
A rejected record is retained for auditability rather than silently deleted.

Imported source records remain separate from evidence passages and claims.
Extracted PDF text is not automatically converted into claims, excerpts,
citations, or trusted evidence.

## 5. Layer boundaries

- `research_intake_models.py`: immutable intake, kind, extraction, and review
  domain types.
- `research_intake_repositories.py`: SQLite persistence and deterministic
  listing/review operations.
- `research_intake_services.py`: DOI providers, URL normalization, local PDF
  parsing, artifact storage, and intake orchestration.
- `research_intake_cli.py`: scriptable command parsing and output.
- `storage.py`: schema-v10 migration.
- `models.py` and `repositories.py`: existing source catalogue remains the
  canonical bibliographic source store.

Provider access is behind one injectable HTTP GET boundary so provider
responses and failure modes can be tested without live network calls. Local
PDF parsing is performed without uploading document bytes.

## 6. CLI contract

```text
wanger-academy research intake doi <doi>
wanger-academy research intake url <url> --title <title> [metadata options]
wanger-academy research intake pdf <path> [metadata options]
wanger-academy research intake list [--review-status pending|accepted|rejected]
wanger-academy research intake show <intake-uuid>
wanger-academy research intake review <intake-uuid> --decision accept|reject
wanger-academy research intake text <intake-uuid>
```

The global `--database` option remains before the command. PDF artifacts are
stored beside that database, not in the Git repository.

## 7. Explicit non-goals and limitations

- No arbitrary website fetching, scraping, crawling, or redirect following.
- No DOI search/discovery; the user supplies the DOI.
- No Crossref/DataCite writes, DOI registration, or authenticated endpoints.
- No automatic abstract import, AI summaries, claim extraction, or fact checks.
- No OCR, image recognition, table extraction, or engineering drawing parsing.
- No PDF password handling or decryption.
- No full-text indexing, semantic search, or external search engine.
- No automatic promotion from intake review to scientific verification.
- No mandatory cloud storage, paid service, API key, or third-party upload.

## 8. Validation strategy

Tests cover:
- Schema-v9-to-v10 migration, preservation, foreign keys, and rollback.
- Crossref lookup, DataCite fallback, missing records, invalid provider data,
  and normalized DOI idempotency.
- Existing-catalogue caching and no unnecessary network calls.
- URL normalization, invalid URL rejection, and the no-fetch boundary.
- PDF header validation, encrypted-file rejection, extraction, empty-text
  handling, content-addressed storage, and duplicate intake behavior.
- Human review transitions and CLI success/failure output.

The GitHub Actions matrix runs Ruff lint, Ruff formatting, and the complete
pytest suite on Ubuntu and Windows with Python 3.11 and 3.14.
