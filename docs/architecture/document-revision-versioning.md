# Milestone 8: Document Revision & Versioning

**Status:** Implemented; immutable revision storage and comparison are part
of the current main branch.  
**Target schema:** v7  
**Runtime policy:** Python standard library and SQLite only

## 1. Purpose

Milestone 8 introduces explicit, immutable revisions for documentary content. It must let the team answer:

- What did this document contain at a particular saved point?
- What changed between two saved points?
- Which claims were cited, and what wording was cited, in that saved point?

A revision is a historical snapshot, not a second editable document. The existing document remains the working copy.

## 2. Decisions and terminology

### Working document
ContentDocument remains the stable identity and current editable working copy. Its sections remain the current editable structure.

### Revision
A DocumentRevision is an immutable snapshot created only by an explicit user command. It receives a monotonically increasing, document-local revision number. Creating a revision never changes the working copy.

### Section content
Milestone 7 created section headings and citation locations, but sections do not yet contain script prose. A useful revision must preserve actual content, so this milestone adds a plain-text body to each working DocumentSection. No rich-text or block editor is introduced.

### Save versus publish
Creating a revision means “save a named historical point.” It does not mean approved, reviewed, final, released, or published. Publication states and release workflows are explicitly deferred.

## 3. Proposed data model

### Working state

Add body TEXT NOT NULL DEFAULT '' to document_sections.

Add service/repository operations to update:
- document title, language, and document type;
- section title, plain-text body, and position.

Stable identifiers (document_id, section_id, section_key) do not change during ordinary edits. Reordering must be validated transactionally so unique (document_id, position) constraints are not temporarily violated.

### Immutable revision snapshot

Schema v7 tables:

- document_revisions
  - revision_id UUID primary key
  - document_id foreign key to content_documents
  - revision_number positive integer
  - snapshot of document title, language, and document type
  - optional trimmed change_note
  - created_at UTC timestamp
  - unique (document_id, revision_number)

- document_revision_sections
  - revision_section_id UUID primary key
  - revision_id foreign key to document_revisions
  - original section_id and section_key stored as snapshot identifiers/values
  - section title, plain-text body, and position copied at revision creation
  - unique (revision_id, section_key) and (revision_id, position)

- document_revision_citations
  - revision_citation_id UUID primary key
  - revision_section_id foreign key to document_revision_sections
  - original citation ID and claim ID stored as snapshot identifiers, not cascading foreign keys
  - claim statement copied into claim_statement_snapshot
  - locator, note, and position copied from the working citation
  - unique constraints preventing duplicate citation positions and duplicate (claim_id, locator) within a snapshot section

Snapshot identifiers are historical references, not ownership links. A revision must remain readable even if a working citation is later detached or a claim is later removed. Claim wording is copied because claims are editable; resolving an old revision through the current claim record would silently rewrite history.

Bibliographic source metadata is not copied in this milestone. The snapshot preserves which claim and wording were cited, not a frozen formatted bibliography. A future publication/export milestone must define bibliographic snapshot semantics before producing archival exports.

## 4. Revision lifecycle and behavior

- Creating a revision runs in one SQLite transaction.
- The next revision number is allocated under the same write transaction as the snapshot insert; concurrent attempts must not create duplicate numbers.
- The snapshot copies document metadata, sections, bodies, ordering, and citations as one consistent point-in-time state.
- Empty documents may be revisioned; validation warnings do not block saving.
- Revisions are append-only through the application API. There is no edit, overwrite, or delete revision command.
- A document with saved revisions cannot be deleted through a cascading project deletion; the revision-to-document foreign key uses `ON DELETE RESTRICT` to protect its history.
- The first explicit save creates revision 1. There is no automatic revision on every field edit.
- Repeated saves are allowed and create distinct revision numbers, even if content is identical. Deduplication is deferred.
- Listing revisions is ordered by revision number. Showing a revision reads only snapshot tables and never joins mutable working content for displayed historical values.
- A comparison command reports deterministic structural changes between two revisions. It is not an AI summary and does not infer meaning.
- Restore/rollback is excluded. A later milestone may add “restore as new working state,” but it must never mutate or erase an existing revision.

## 5. CLI proposal

~~~text
wanger-academy document section update <section-id> [--title ...] [--body ...] [--position ...]
wanger-academy document update <document-id> [--title ...] [--language ...] [--type ...]
wanger-academy document revision create <document-id> [--note ...]
wanger-academy document revision list <document-id>
wanger-academy document revision show <revision-id>
wanger-academy document revision compare <revision-id-a> <revision-id-b>
~~~

Exact option names and output formatting may follow existing CLI conventions. The revision commands must never edit historical snapshots.

## 6. Explicitly out of scope

- Rich text, Markdown rendering, embedded media, collaborative editing, or concurrent multi-user conflict resolution.
- Autosave, undo/redo, branching/forking revision histories, or revision restore.
- Approval, review assignments, signatures, publication/release states, or scheduled publishing.
- AI-generated change summaries or semantic diffs.
- Frozen formatted citation-style bibliographies, DOCX/PDF/HTML export,
  PDF/OCR import. A deterministic Markdown/JSON revision package is provided
  separately by Milestone 11.
- Network access, external storage, cloud sync, or new runtime dependencies.
- Full audit log of every working-copy field edit.

## 7. Migration and compatibility

- Schema v6 upgrades transactionally to v7.
- Existing documents and sections must remain intact; existing section bodies become empty strings.
- Fresh databases reach v7 through the full sequential migration chain.
- Re-running initialization on v7 is a no-op.
- Unsupported future schema versions remain rejected.
- Foreign-key checks run before migration commit.
- Migration failure must roll back all v7 DDL and leave user_version at v6.

## 8. Acceptance criteria

- Existing v6 databases migrate to v7 without losing documents, sections, citations, claims, or sources.
- Section bodies round-trip as plain text, including Persian and English Unicode.
- Working document/section updates validate inputs and preserve stable IDs and creation timestamps.
- Revision creation snapshots all document metadata, section content/order, and citation details atomically.
- Revision numbers are unique, positive, monotonically increasing per document, including under concurrent creation.
- Historical claim_statement_snapshot does not change when the working claim is updated or deleted.
- Detaching or changing a working citation does not alter an existing revision.
- Revision reads and comparisons use snapshot tables only.
- Revision snapshots cannot be modified or deleted through public service/CLI operations.
- Comparison output is deterministic and identifies added, removed, and changed sections/citations without claiming semantic understanding.
- CLI behavior, migration rollback, data preservation, Unicode, immutability, and revision-number allocation are covered by tests.
- Ruff and the complete pytest suite pass on Python 3.11 and 3.14.

## 9. Implementation sequence

1. Finalize immutable domain models and repository/service APIs.
2. Add transactional v6-to-v7 migration and migration rollback/data-preservation tests. (Implemented.)
3. Add working-copy document/section update operations and plain-text section bodies.
4. Add atomic revision snapshot creation and immutable reads.
5. Add deterministic revision comparison.
6. Add CLI commands, documentation, and full regression tests.

The implementation should remain a focused milestone. Publication, rich
editing, and AI behavior remain out of scope. Deterministic offline revision
export is implemented separately in Milestone 11 and is specified in
`revision-export-package.md`.


## 10. Comparison and CLI implementation

The application service compares two revisions belonging to the same document.
The comparison is a deterministic structural diff over snapshot values:
document metadata, sections keyed by section_key, and citations keyed by their
original citation identifiers. It reports added, removed, and changed records
with changed field names; it does not infer semantic meaning. The CLI exposes
document and section working-copy updates plus revision create/list/show/compare
commands. Revision show and compare use historical snapshots only.

Milestone 11 adds `document revision export <revision-id> --output <directory>`.
The exporter reads one persisted immutable revision and creates
`document.md`, `revision.json`, and `manifest.json`. It is offline,
deterministic, schema-versioned, and does not mutate the revision or database.
