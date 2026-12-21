# Script Development Design

## Intent
Connect approved educational plans to the existing editable document and
citation system. Produce a bilingual, offline, traceable script starting point
without requiring a model provider or inventing evidence.

## Goals
- Create a script document from an approved fa or en plan.
- Preserve chapter order, chapter keys, summaries, and claim links.
- Reuse existing sections, citations, immutable revisions, and export.
- Track editorial status and append-only status history.
- Require evidence for cited claims before editorial approval.
- Keep provider integration optional and replaceable.

## Non-goals
Finished AI narration, translation, automated fact-checking, media production,
publishing, paid APIs, new hosted services, or changing document semantics.

## Approaches
1. A parallel script editor and content store: rejected because it duplicates
   documents, revisions, and citation behavior.
2. Mandatory AI provider: rejected because it adds cost, regional, privacy,
   and availability constraints.
3. Reuse the existing document system and create an offline outline-derived
   draft: selected because it is deterministic, traceable, and provider-free.

## Data and behavior
Schema v13 binds script, plan, and document; records status, template version,
timestamps, and append-only lifecycle events. Draft creation is one transaction.
The status path is draft to in_review to approved; in_review may return to draft.
Approval requires non-empty sections, at least one linked claim per section,
and evidence for every cited claim. Changes to reviewed content reset status
to draft and append a content-changed event.

## Implementation calls
Use standard-library SQLite and existing model/repository/service/CLI layers.
Label the output an outline-derived working draft, not finished narration.
Record outline-v1 and never invent provider/model/prompt metadata.
