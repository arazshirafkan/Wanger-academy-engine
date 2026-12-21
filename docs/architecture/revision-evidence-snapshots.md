# Milestone 10: Immutable Revision Evidence and Bibliography Snapshots

**Status:** Implemented on main; merged in PR #22; schema v9  

**Status:** Implemented in schema v9. New revisions capture immutable evidence and bibliography snapshots; pre-v9 revisions remain explicitly marked as legacy/unavailable.  
**Target schema:** v9  
**Runtime policy:** Python standard library and SQLite only

## 1. Purpose

Milestone 8 made document revisions immutable snapshots of document metadata, section content, citations, and claim wording. Milestone 9 made evidence passages independently identifiable and editable. The remaining gap is that a revision does not preserve the evidence or bibliographic metadata that existed when it was created.

This milestone closes that gap. A revision must be able to answer:

- Which evidence passages were associated with each cited claim when this revision was saved?
- What were the relationship, locator, excerpt, notes, and timestamps of each passage?
- Which distinct sources formed the document bibliography at that moment?
- What bibliographic metadata did each source have at that moment, even if its catalogue record is later edited or deleted?
- Was this revision created before or after evidence snapshots were supported?

The snapshot is historical data, not a live view over mutable claims, evidence passages, or research-source records.

## 2. Core design decisions

### 2.1 Snapshot boundary

Creating a document revision snapshots, in one SQLite write transaction:

1. Existing document metadata, sections, bodies, positions, citations, and claim statement snapshots.
2. Every evidence passage linked to every claim cited in the document.
3. Every distinct research source represented by those passages, with its bibliographic fields copied into the revision.

The snapshot is taken from one consistent database state. Use the existing `BEGIN IMMEDIATE` revision-creation transaction; do not assemble snapshots through separate service calls or connections.

### 2.2 Two distinct collections

Evidence and bibliography have different cardinality and meaning:

- Evidence is attached to a citation occurrence. If the same claim is cited in two sections, its evidence passages are captured for each citation occurrence so each citation remains independently inspectable.
- Bibliography is deduplicated by source UUID across the whole document revision. One source appears once even if it supports several claims or contributes many passages.

Do not interpret multiple passages from one source as independent corroboration. Preserve passage count and distinct-source count separately.

### 2.3 Historical values, not live joins

Snapshot tables must not use cascading foreign keys to mutable `claims`, `claim_evidence_passages`, or `research_sources` rows. Store original UUIDs as plain historical identifiers and copy all displayed values needed to render the revision. A later edit or deletion must not rewrite a saved revision.

The only ownership foreign keys should point from snapshot children to immutable revision-owned parent rows, such as `document_revisions` and `document_revision_sections`.

### 2.4 Legacy revision completeness

Existing v8 revisions cannot be backfilled reliably: their evidence and source metadata at the historical creation time are unknowable. Do not pretend an empty snapshot means there was no evidence.

Add a non-null snapshot-format/completeness marker to `document_revisions`:
- `evidence_snapshot_version = 0`: legacy revision; evidence and bibliography were not captured.
- `evidence_snapshot_version = 1`: complete Milestone 10 snapshot, including the possibility of genuinely zero evidence.

New revisions always write version 1. Existing rows remain version 0 after migration. CLI and service output must make this distinction explicit.

## 3. Proposed schema v9

### 3.1 document_revisions

Add:

- `evidence_snapshot_version INTEGER NOT NULL DEFAULT 0 CHECK (evidence_snapshot_version IN (0, 1))`

The default preserves the truthful legacy status for pre-existing revisions. New revision creation must explicitly write 1.

### 3.2 revision_bibliography_sources

One row per distinct source per revision:

- `revision_id TEXT NOT NULL`
- `source_id TEXT NOT NULL` (original catalogue UUID, historical identifier only)
- `title TEXT NOT NULL`
- `source_type TEXT NOT NULL`
- `authors_json TEXT NOT NULL`
- `publisher TEXT`
- `publication_date TEXT`
- `doi TEXT`
- `url TEXT`
- `language TEXT`
- `abstract TEXT`
- `accessed_at TEXT`
- `source_created_at TEXT NOT NULL`
- `source_updated_at TEXT NOT NULL`
- Primary key: `(revision_id, source_id)`
- Foreign key: `revision_id -> document_revisions(revision_id) ON DELETE CASCADE`

All source fields are copied as stored/normalized by the ResearchSource model. Do not resolve URLs, fetch metadata, or reformat citation styles. Keep JSON encoding deterministic for authors.

### 3.3 revision_citation_evidence

One row per evidence passage per citation occurrence:

- `revision_citation_evidence_id TEXT PRIMARY KEY`
- `revision_section_id TEXT NOT NULL`
- `original_citation_id TEXT NOT NULL` (historical identifier, no live FK)
- `original_claim_id TEXT NOT NULL` (historical identifier, no live FK)
- `original_evidence_id TEXT NOT NULL` (historical identifier, no live FK)
- `source_id TEXT NOT NULL` (historical identifier)
- `relationship TEXT NOT NULL CHECK (relationship IN ('supports', 'contradicts', 'contextualizes'))`
- `location TEXT NOT NULL`
- `excerpt_text TEXT` with the same 500-character maximum as the live evidence model
- `notes TEXT`
- `evidence_added_at TEXT NOT NULL`
- `evidence_updated_at TEXT NOT NULL`
- Foreign key `revision_section_id -> document_revision_sections(revision_section_id) ON DELETE CASCADE`
- Composite foreign key `(revision_id, source_id) -> revision_bibliography_sources(revision_id, source_id) ON DELETE CASCADE`

Include `revision_id TEXT NOT NULL` to support the composite source relationship. Add a unique parent key on `document_revision_sections(revision_id, revision_section_id)` and enforce a composite foreign key from `revision_citation_evidence(revision_id, revision_section_id)` to it. This makes cross-revision section references impossible at the database layer. Because current revision citations do not carry revision_id directly, do not add fragile foreign keys to mutable citation rows; the original citation ID is snapshot metadata. The migration and snapshot writer must additionally verify that each original citation ID belongs to the copied revision section.

Indexes:
- `(revision_section_id, original_citation_id, original_claim_id)`
- `(revision_id, source_id)`
- `(original_evidence_id)`

Use deterministic ordering when reading: section position, citation position, source title (case-insensitive), source UUID, then evidence added time and evidence UUID.

## 4. Snapshot creation algorithm

Inside the existing immediate transaction:

1. Load the document and allocate its next revision number.
2. Insert the revision with `evidence_snapshot_version = 1`.
3. Copy sections and citations using the existing Milestone 8 behavior.
4. For each citation, load all current evidence passages for its claim in deterministic order.
5. For each passage, load its ResearchSource record. A missing source row should be treated as a consistency failure, not silently skipped.
6. Insert one `revision_bibliography_sources` row per distinct source UUID, copying all bibliographic fields once.
7. Insert one `revision_citation_evidence` row for each citation/passage pair, copying all passage fields and original IDs.
8. Validate snapshot counts and foreign-key integrity before returning the revision. Any failure rolls back the entire revision, including its revision number allocation.

The same passage may appear in multiple citation-occurrence snapshots when its claim is cited more than once. This is intentional and must be documented; the bibliography remains deduplicated.

Do not snapshot evidence for uncited claims. The revision represents the document, not the entire research workspace.

## 5. Read APIs and CLI

Extend immutable revision models with:
- `evidence_snapshot_version`
- evidence snapshots nested under each revision citation occurrence (or an equivalent immutable structure preserving citation-to-passage association)
- a revision-level, deduplicated bibliography tuple

Revision reads must use snapshot tables only. They must never query current claims, passages, or source catalogue rows to fill historical display fields.

Proposed CLI behavior:

```text
wanger-academy document revision show <revision-id>
wanger-academy document revision bibliography <revision-id>
wanger-academy document revision evidence <revision-id> [--section-key ...]
```

The existing `revision show` may include the complete evidence and bibliography by default if output remains manageable; otherwise show counts and provide the explicit subcommands above. Choose one consistent approach during implementation and test it.

For legacy version-0 revisions, output an explicit message such as:
`Evidence/bibliography snapshot: unavailable (revision predates snapshot support)`
Never display an empty bibliography as proof that no sources were linked.

## 6. Migration v8 to v9

- Run transactionally using the existing sequential migration framework.
- Existing v8 revisions receive `evidence_snapshot_version = 0`.
- Do not attempt to infer or backfill historical evidence from current live tables.
- Create both snapshot tables and indexes.
- Verify all existing revision, section, and citation row counts remain unchanged.
- Run `PRAGMA foreign_key_check`.
- Set `PRAGMA user_version = 9` only after all migration DDL and checks succeed.
- Fresh databases advance through the full migration chain to v9.
- A failed migration rolls back DDL and leaves the schema version at 8.
- Re-running initialization on v9 is a no-op.

## 7. Immutability and deletion behavior

Snapshot reads are append-only through the public API. No update, overwrite, or delete revision command is introduced. Parent document deletion remains restricted when revisions exist, consistent with Milestone 8.

Deleting or editing a live evidence passage or research source after a revision is created must not affect that revision. A future explicit retention/purge policy would be a separate design decision; do not add one here.

## 8. Explicit non-goals

- Backfilling historical evidence for v8 revisions.
- AI assessment, source credibility scores, truth scores, or automatic evidence selection.
- Network access, DOI resolution, scraping, source downloads, PDF/OCR, or full-text search.
- Citation-style formatting, generated bibliography prose, or document export.
- Publication approval, signatures, release workflows, or revision restore.
- Full snapshots of unrelated project metadata or every research workspace item.
- New runtime dependencies, paid services, or external storage.

## 9. Acceptance criteria

- v8 databases migrate to v9 without changing or losing any existing revision, section, or citation snapshot.
- All legacy revisions are explicitly marked version 0; new revisions are version 1.
- A new revision snapshots every evidence passage for every cited claim, including multiple passages from one source and mixed relationships.
- Repeated citations of the same claim retain their own citation-to-evidence association.
- Bibliography contains exactly one snapshot per distinct source UUID per revision.
- All ResearchSource fields are preserved, including authors, abstract, DOI, URL, dates, language, and access timestamp.
- Editing or deleting a live passage/source after revision creation does not change revision reads.
- Missing source records or snapshot insert failures abort the complete revision transaction.
- Empty evidence on a version-1 revision is distinguishable from unavailable evidence on a version-0 revision.
- Persian and English Unicode round-trip in source metadata and excerpts.
- Stable ordering is deterministic across repeated reads.
- Snapshot tables have no foreign keys to mutable claims, live evidence passages, or live source records.
- Tests cover migration rollback, legacy markers, zero-evidence revisions, repeated citations, multiple sources/passages, mixed polarity, source deduplication, source edits/deletion, passage edits/deletion, and CLI output.
- Full CI passes on Python 3.11 and 3.14, including Ruff lint and format.

## 10. Implementation sequence

1. Finalize snapshot model shapes and schema constraints.
2. Add v8-to-v9 migration and migration rollback/legacy-marker tests.
3. Extend revision creation transaction to copy evidence passages and deduplicated source metadata.
4. Extend immutable revision reads and comparison behavior without consulting live tables.
5. Add revision evidence and bibliography CLI output.
6. Add regression tests for historical stability and repeated citations.
7. Update architecture documentation and README.
8. Run full GitHub Actions matrix and perform a separate code review.

Historical design gate: this implementation was authorized after Milestone 9 and delivered separately in PR #22. Milestone 11 export is documented independently in `revision-export-package.md`.
