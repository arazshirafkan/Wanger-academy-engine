# Script Development

## Purpose
Create a traceable script working document from an approved educational content
plan. The first implementation is deterministic and offline: ordered chapter
chapter titles become editable sections and chapter-linked claims become citations.

## Lifecycle
- A script can only be created from an approved plan in Persian (fa) or English (en).
- The script is a normal script ContentDocument and reuses existing editing.
- Each chapter becomes one ordered section with an empty narration body; the planning summary is not copied into narration.
- Each linked claim becomes a citation with a locator to its plan chapter.
- Status is draft, in_review, or approved, with append-only event history.
- Approval requires non-empty sections and evidence passages for all cited claims.
- Existing immutable document revisions freeze text, citations, evidence, and bibliography.

## Providers
The initial outline-v1 transfer uses no AI provider, network request, API key,
or additional runtime dependency. Provider/model/prompt metadata is not
fabricated. Future optional providers must preserve document and citation
contracts and record actual provider metadata.

## Boundaries
This is an outline-derived working scaffold, not finished narration. It does
not verify scientific truth, translate, invent citations, call AI, or publish.
Editorial and technical quality checks belong to Phase 5.

## Persistence
Schema v13 adds script_drafts and script_draft_events without rewriting
existing documents, plans, revisions, citations, or research records.
