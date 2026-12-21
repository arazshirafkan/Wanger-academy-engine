# Milestone 11: Deterministic Revision Export Package

**Status:** Proposed design; not implemented.  
**Base schema:** v9 (no schema migration planned)  
**Runtime policy:** Python standard library only

## 1. Purpose

Milestones 8 and 10 make a document revision a durable historical record of its
content, citations, evidence passages, and bibliography metadata. The next
useful step is to make that immutable record portable for editorial review and
downstream production tools.

Milestone 11 defines a deterministic, offline export package generated from
one saved document revision. It prepares material for production and review;
it does not publish to YouTube or generate media.

## 2. Core decisions

### 2.1 Export source

- Export only a persisted `DocumentRevision`, never the mutable working copy.
- Read document content, citations, evidence, and bibliography exclusively
  through the revision snapshot APIs.
- Do not query current claims, live evidence passages, or live source records
  to fill historical fields.
- The selected revision is the complete scope of one export. Do not silently
  combine multiple revisions or current project metadata.

### 2.2 Package layout

The exporter creates a new directory containing exactly these files:

```text
<output-directory>/
  document.md
  revision.json
  manifest.json
```

- `document.md`: UTF-8 Markdown containing the revision title, language,
  document type, ordered section headings, and exact section bodies. Include
  citation/evidence notes in a clearly separated appendix, grouped by section
  and citation occurrence. Do not inject inline citation markers because the
  current model has no character offsets or explicit inline anchors.
- `revision.json`: deterministic machine-readable representation of the
  revision, including section/citation order, claim statement snapshots,
  evidence passages, bibliography metadata, and the snapshot completeness
  marker. Use stable key ordering, stable array ordering, UTF-8, and no
  insignificant whitespace.
- `manifest.json`: format identifier/version, revision ID/number, language,
  document type, snapshot completeness marker, and SHA-256 checksums for
  `document.md` and `revision.json`. The manifest does not checksum itself.

The package contains no generated images, audio, video, PDFs, network-fetched
metadata, secrets, database files, or unrelated project records.

### 2.3 Legacy revisions

A revision with `evidence_snapshot_version = 0` remains exportable, but the
package must preserve the distinction between unavailable historical
evidence and a genuinely empty evidence snapshot:

- `revision.json` records version 0 and empty evidence/bibliography arrays.
- `document.md` explicitly states that evidence and bibliography snapshots
  are unavailable because the revision predates snapshot support.
- `manifest.json` records the same completeness marker.

For version 1, empty evidence and bibliography arrays mean that the saved
revision genuinely had no evidence for its cited claims.

### 2.4 Determinism and integrity

- The same revision and exporter format version must produce identical bytes
  for all three files, independent of current live catalogue state.
- Do not include wall-clock export timestamps, random IDs, absolute paths,
  machine-specific paths, or platform-dependent line endings.
- Use UTF-8 and normalized LF line endings; preserve Persian and English text
  exactly as stored.
- Sort JSON object keys and use deterministic domain ordering already defined
  by the revision snapshot reader.
- Compute checksums over the exact bytes written for the two payload files.
- Validate generated checksums before reporting success.

### 2.5 Filesystem safety

- The output directory must not already exist; never overwrite user data.
- Build files in a temporary sibling directory and atomically rename it to the
  requested destination after all writes and checksum validation succeed.
- On failure, remove only the temporary directory created by this operation.
- Use fixed internal filenames. User input controls only the destination
  directory, never a package member path.
- Refuse destinations that resolve to an existing file or directory.
- Do not modify the database or revision snapshot during export.

## 3. CLI and API

Proposed command:

```text
wanger-academy document revision export <revision-id> --output <directory>
```

Expected behavior:

- Return a non-zero exit code for an unknown revision, existing destination,
  invalid destination, serialization failure, or filesystem failure.
- Print the revision ID and final output directory on success.
- Keep the export implementation in a small application service/module;
  domain models must not depend on filesystem APIs.
- The CLI delegates to the export service and does not implement serialization.

The export service accepts an immutable revision and a destination path. It
returns a small immutable result containing the revision ID, output directory,
and generated file names/checksums.

## 4. Compatibility and migration

- No database schema changes; schema remains v9.
- No new runtime dependencies; use `json`, `hashlib`, `pathlib`, `tempfile`,
  and standard-library filesystem primitives.
- Existing document, citation, revision, and evidence APIs remain unchanged.
- Export format receives an explicit version (`1`) in the manifest so future
  format changes can be introduced without silently changing old consumers.
- Export is a copy operation and never archives, deletes, publishes, or edits
  a document or revision.

## 5. Explicit non-goals

- YouTube upload, scheduling, authentication, or publishing.
- PDF, DOCX, HTML, subtitle, or screenplay-specific rendering.
- Citation-style conversion (APA, IEEE, Chicago, etc.) or invented inline
  citation placement.
- AI script writing, fact checking, source discovery, DOI resolution, scraping,
  OCR, or network access.
- Image, animation, voice, music, or video generation/rendering.
- Media asset management, approval workflows, release/version promotion, or
  external storage.
- Exporting mutable working copies or combining revisions.

These are separate decisions and must not become hidden dependencies of this
milestone.

## 6. Acceptance criteria

- A saved revision can be exported without reading mutable working-copy,
  claim, evidence, or source rows.
- Section order, citation occurrence order, evidence order, and bibliography
  order are deterministic.
- Persian and English content round-trip exactly as UTF-8.
- `document.md` preserves section bodies without rewriting their content.
- Citation notes are clearly identified as section-level research notes, not
  inline citations.
- `revision.json` contains all revision snapshot fields needed by a
  downstream consumer, including legacy completeness semantics.
- Version-0 and version-1 revisions are distinguishable even when both have
  empty evidence arrays.
- Manifest checksums match the exact generated payload bytes.
- Repeated exports of the same revision and format version are byte-identical.
- Existing destinations are never overwritten.
- A failed export leaves no partial final package and does not mutate the DB.
- Tests cover unknown revisions, existing destinations, filesystem failures,
  deterministic output, checksum verification, Unicode, and legacy snapshots.
- Ruff lint/format and the complete GitHub Actions test matrix pass on Python
  3.11 and 3.14.

## 7. Implementation sequence

1. Finalize the JSON schema and Markdown appendix layout.
2. Add immutable export result models and a focused export service.
3. Serialize revision snapshots only; add deterministic ordering and checksums.
4. Add atomic directory creation and safe failure cleanup.
5. Add the revision export CLI command.
6. Add tests for byte determinism, integrity, Unicode, legacy completeness,
   and filesystem safety.
7. Document the export contract and CLI in the README.
8. Run the full CI matrix and perform a separate code review before merge.

Implementation begins only after this design is reviewed and approved.
