# Milestone 10: Immutable Revision Evidence and Bibliography Snapshots

**Status:** Implemented in PR #21  
**Schema:** v9

## Historical snapshot contract

A document revision captures all evidence passages belonging to each claim cited
in the document. Each citation occurrence keeps its own passage association,
including when the same claim appears in multiple sections. The revision-level
bibliography stores each distinct research source once, keyed by its original
source UUID.

The snapshot copies source title, type, authors, publisher, publication date,
DOI, URL, language, abstract, access timestamp, and source creation/update
timestamps. Evidence snapshots preserve passage UUID, source UUID, relationship,
location, excerpt, notes, and passage timestamps.

Snapshot writes occur inside the existing immediate SQLite transaction used
for revision creation. A missing source record aborts the revision rather than
silently omitting evidence. Revision reads use snapshot tables only.

## Legacy revisions

Schema v9 adds `evidence_snapshot_version`:
- `0`: revision predates evidence snapshot support; historical evidence is
  unknown and is not backfilled from current mutable records.
- `1`: complete snapshot was captured, including a genuinely empty snapshot.

New revisions are marked version 1. Existing revisions remain version 0.

## Persistence guarantees

Snapshot ownership foreign keys point only to revision-owned rows. Original
claim, citation, evidence, and source UUIDs are historical identifiers, not
foreign keys to mutable catalogue records. Editing or deleting live evidence or
sources therefore cannot rewrite saved revision history.

The v8-to-v9 migration is transactional, preserves existing revision/section/
citation rows, checks foreign-key integrity, and advances `user_version` only
after successful validation.

## Scope boundaries

No historical backfill, network retrieval, DOI resolution, AI scoring,
citation-style formatting, export, publication workflow, or new runtime
dependency is introduced.
