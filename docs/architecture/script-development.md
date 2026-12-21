# Script Development

## Purpose
Create an editable, traceable script document from an approved educational plan
without treating an outline summary as narration or inventing facts.

## Workflow
1. Build and approve a content plan using the Phase 2 readiness gate.
2. Run `wanger-academy script draft <plan-id>`.
3. The engine creates a script document using the plan language and one ordered
   section per chapter.
4. Chapter-to-claim relationships are copied into each section as citations.
   Chapters without linked claims block scaffold creation.
5. Write narration with `script section <section-id> --body ...`.
6. Run `script validate <document-id>`; empty narration and sections without
   claim citations are reported.
7. Save an immutable checkpoint with `script revision <document-id>`.

## Traceability and boundaries
Claim IDs are inherited from the approved plan. Citation locators remain empty
until an editor places them accurately. Existing revision snapshots preserve
claim wording, evidence passages, and bibliography metadata. Validation is
structural only: it does not prove truth, citation support for every sentence,
or translation quality. Chapter summaries are planning briefs and are not
copied into narration.

## Language and providers
A script inherits its two-letter language code. Persian and English are drafted
as separate documents from separate approved plans. Terminology dictionaries,
bilingual alignment, and automatic translation are not included. No model
provider is called; there is no API key, network requirement, or provider
dependency. A future adapter must be optional, replaceable, and preserve
prompt/model/provider provenance and human approval.

## Persistence and non-goals
The implementation reuses `content_documents`, `document_sections`,
`citations`, and immutable revision/snapshot tables. No migration is needed.
AI narration generation, automatic fact checking, sentence-level citation
mapping, editorial QA scoring, voice timing, subtitles, and publication are
later phases.
