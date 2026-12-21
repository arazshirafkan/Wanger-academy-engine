# Milestone 9: Evidence Passage Management

**Status:** Design proposal; not implemented  
**Target schema:** v8  
**Runtime policy:** Python standard library and SQLite only

## 1. Purpose

Milestone 6 introduced claims and source-level evidence relationships. The current model permits only one relationship row for a given (claim_id, source_id) pair. It stores one relationship, one optional location, and one optional note. That is insufficient when one source contains several relevant passages, when different passages in the same source point in different directions, or when an editor needs to inspect exactly what was used to support a documentary statement.

Milestone 9 makes the evidence unit an individually identifiable passage or reference. It improves traceability; it does not automate fact-checking or decide whether a claim is true.

## 2. Core concepts and terminology

### Claim

A reusable proposition that can be assessed independently. Existing Claim identity and lifecycle remain unchanged.

### ResearchSource

A reusable bibliographic record. Existing source identity and metadata remain unchanged.

### Evidence passage

One pinpointed item connecting one claim to one source. Each item has its own evidence relationship, locator, optional short excerpt or user-authored paraphrase, notes, and timestamp. Multiple evidence passages may connect the same claim and source. Different passages from one source may have different relationships.

An evidence passage is a recorded research observation, not proof of authenticity, accuracy, or scientific validity.

### Evidence summary

A deterministic aggregate of the relationships recorded for a claim. It remains descriptive and must never be presented as a truth verdict or confidence score.

## 3. Goals

- Record multiple passages from the same source for one claim.
- Allow passages from one source to support, contradict, or contextualize the same claim independently.
- Give every passage a stable UUID so it can be edited, inspected, and detached individually.
- Preserve existing evidence during migration.
- Keep the existing claim/source/source-catalogue separation.
- Keep all behavior offline and dependency-free.
- Make the evidence trail inspectable from the CLI and usable by document validation and bibliography derivation.

## 4. Explicit non-goals

- Web search, DOI resolution, source downloading, URL reachability, scraping, or automatic metadata extraction.
- PDF/OCR ingestion, file attachments, page-image storage, or cloud storage.
- AI-generated evidence, source credibility scores, truth verdicts, or confidence percentages.
- Automatic quotation extraction or paraphrasing.
- Full-text search across source documents.
- Citation-style rendering or frozen bibliographies.
- Claim review assignments, approvals, signatures, or publication workflow.
- New runtime dependencies or paid services.

## 5. Data model and migration

### Schema v8: claim_evidence_passages

Use an individually identified row for each evidence passage:

- evidence_id TEXT PRIMARY KEY (UUID)
- claim_id TEXT NOT NULL, foreign key to claims
- source_id TEXT NOT NULL, foreign key to research_sources
- relationship TEXT NOT NULL, constrained to supports, contradicts, contextualizes
- location TEXT NOT NULL DEFAULT '' (page, section, table, figure, timestamp, URL fragment, or other user-defined locator)
- excerpt_text TEXT (optional short quotation or user-authored paraphrase)
- notes TEXT (optional research interpretation or qualification)
- added_at TEXT NOT NULL
- updated_at TEXT NOT NULL

Indexes:
- (claim_id, added_at, evidence_id) for deterministic claim evidence history
- (source_id, claim_id, added_at, evidence_id) for reverse source lookup
- (claim_id, relationship) for evidence summaries

Do not impose uniqueness on (claim_id, source_id): multiple passages from the same source are the central requirement. Do not use location as a unique key; real sources can have repeated or ambiguous locators, and users may intentionally record separate observations from one page.

The existing claim_evidence table is replaced by claim_evidence_passages after migration. Do not retain two competing sources of truth.

### Migration v7 to v8

- Run transactionally.
- Create claim_evidence_passages.
- Copy every existing claim_evidence row into one new passage row, preserving claim_id, source_id, relationship, location, notes, and added_at. Generate a stable UUID for each migrated row and set updated_at equal to added_at.
- Validate row counts and foreign-key integrity before dropping the legacy table.
- Drop claim_evidence only after all rows have been copied and validated.
- Set user_version to 8 only at successful transaction completion.
- A forced failure after table creation or data copy must roll back all v8 DDL/data changes and leave user_version at 7.
- Fresh databases and every supported legacy migration path must reach v8 sequentially.
- Reinitializing a v8 database must be a no-op; unsupported future versions remain rejected.

No claim, source, project, document, citation, or revision records may be lost or rewritten by this migration.

## 6. Domain model

Replace the current pair-keyed ClaimEvidence value with an immutable EvidencePassage model:

- evidence_id: UUID, generated by default and immutable
- claim_id: UUID, required
- source_id: UUID, required
- relationship: EvidenceRelationship, required
- location: str, normalized to empty string when absent
- excerpt_text: str or None, optional and trimmed
- notes: str or None, optional and trimmed
- added_at: aware UTC datetime
- updated_at: aware UTC datetime

Validation:
- IDs must be UUID values.
- relationship must be an EvidenceRelationship enum.
- location, excerpt_text, and notes must be strings when provided.
- Empty optional excerpt and notes normalize to None.
- timestamps must be timezone-aware and normalized to UTC.
- updated_at must not precede added_at.
- Keep excerpt_text optional. The system must work for books, standards, offline references, and sources where copying a passage is inappropriate.

Do not add a source credibility, truth, or confidence field.

## 7. Repository and service contract

Repository responsibilities:

- add_evidence_passage(...)
- get_evidence_passage(evidence_id)
- update_evidence_passage(evidence_id, relationship/location/excerpt_text/notes)
- detach_evidence_passage(evidence_id)
- list_evidence_passages(claim_id, optional relationship filter, bounded limit/offset)
- list_evidence_passages_for_source(source_id, bounded limit/offset)
- derive_evidence_summary(claim_id) or return the deterministic inputs for service aggregation

Writes must be parameterized and transactional. Updates preserve evidence_id and added_at while advancing updated_at. Listing must use stable ordering, such as added_at then evidence_id. Pagination must be validated and bounded.

Service responsibilities:

- Validate claim and source existence on creation.
- Map missing references to clear domain errors.
- Preserve stable identity and creation time on updates.
- Expose evidence summary as a derived value from all current passages.
- Treat detach as deletion of one evidence passage only.
- Avoid silently replacing an existing passage when another passage uses the same claim/source pair.

A source-level convenience view may group passages by source, but it must not collapse their distinct relationships or locators.

## 8. Evidence summary semantics

The summary is computed across all evidence passages currently linked to a claim:

| Summary | Deterministic rule |
|---|---|
| insufficient | No supporting or contradicting passage exists |
| supported | At least one supporting passage and no contradicting passage |
| contradicted | At least one contradicting passage and no supporting passage |
| mixed | At least one supporting and at least one contradicting passage |

Contextualizing passages do not change the summary. Multiple passages from one source count as separate recorded observations, not independent sources. The CLI and documentation must make this limitation clear: passage count is not source count, and neither count establishes truth.

## 9. CLI proposal

Use explicit passage identifiers for update and detach:

```text
wanger-academy claim evidence add <claim-id> <source-id> [--relationship supports] [--location "..."] [--excerpt "..."] [--notes "..."]
wanger-academy claim evidence show <evidence-id>
wanger-academy claim evidence update <evidence-id> [--relationship ...] [--location ...] [--excerpt ...] [--notes ...]
wanger-academy claim evidence detach <evidence-id>
wanger-academy claim evidence list <claim-id> [--relationship ...] [--limit ...] [--offset ...]
wanger-academy claim evidence source-list <source-id> [--limit ...] [--offset ...]
wanger-academy claim evidence summary <claim-id>
```

The old `claim evidence attach <claim-id> <source-id>` command may remain as a compatibility alias for `evidence add` for one deprecation period, but it must create a new passage rather than upsert/overwrite another passage. The old pair-based detach command must not remain ambiguous; require evidence_id for deletion.

CLI output must show evidence_id, source_id, relationship, locator, and whether excerpt text is present. Avoid dumping long excerpts in list output; show them in show output.

## 10. Document integration

Existing citations continue to reference Claim IDs. A citation still means that a claim is used at a location in a document; evidence passages remain the underlying research trail for that claim.

Document bibliography remains derived from the union of sources connected to cited claims, deduplicated by source UUID. Multiple passages from the same source must produce one bibliography entry.

Document validation may add deterministic findings:
- cited_claim_without_evidence: unchanged meaning, now based on passage count.
- evidence_without_locator: informational or warning only when a passage has no locator; do not assume every source type has page numbers.
- claim_has_mixed_evidence: informational finding only; it must not block revision creation.
- repeated_source_passages: informational count, never interpreted as independent corroboration.

Do not change revision snapshot semantics in this milestone. Existing document revisions preserve the claim wording cited at the time. Snapshotting the full evidence and bibliographic record is a separate future design decision, especially before archival export or publication.

## 11. Testing and acceptance criteria

Domain:
- UUID generation and validation.
- Relationship enum validation.
- Optional text normalization and Unicode round-trip.
- Timestamp normalization and ordering.
- Frozen identity and immutable value behavior.

Migration:
- v7-to-v8 preserves every legacy evidence relationship and all associated fields.
- Multiple passages for one claim/source pair are accepted.
- Migration failure rolls back DDL, copied rows, and user_version.
- Fresh and all supported legacy databases reach v8.
- Foreign-key check is clean and migration is idempotent.

Repository/service:
- Add multiple passages for the same claim/source pair.
- Different passages can have different relationships.
- Update preserves evidence_id and added_at and advances updated_at.
- Detach removes only the selected evidence_id.
- Missing claim/source errors are typed and clear.
- Stable ordering and bounded pagination.
- Evidence summaries cover all combinations and clarify contextual-only behavior.
- Concurrent inserts do not collide on generated IDs.
- SQL parameters are bound; user text never changes query structure.

CLI/document integration:
- Add/show/update/detach/list/source-list/summary workflows.
- Compatibility alias creates rather than overwrites.
- Bibliography deduplicates sources despite multiple passages.
- Validation findings are deterministic and non-authoritative.
- Existing document citation and revision behavior remains unchanged.

CI:
- Ruff lint and format checks pass.
- Complete pytest suite passes on Python 3.11 and 3.14.
- No network calls, AI services, or new runtime dependencies.

## 12. Implementation sequence

1. Finalize the schema v8 migration and rollback/data-preservation tests.
2. Add the immutable EvidencePassage model and repository mapping.
3. Add repository create/read/update/detach/list operations.
4. Update ClaimService and evidence summary aggregation.
5. Update CLI with explicit evidence IDs and compatibility behavior.
6. Integrate passage-aware document validation and confirm bibliography deduplication.
7. Update README and architecture documentation.
8. Run full CI on Python 3.11 and 3.14.
9. Review the complete diff, including migration rollback and compatibility behavior, before merge.

## 13. Risks and design guardrails

- **False corroboration:** Multiple passages from one source are not independent sources. Display source counts separately from passage counts.
- **Migration loss:** Never drop claim_evidence before copying and validating every row in the same transaction.
- **Ambiguous deletion:** Detach by evidence_id, not claim/source pair.
- **Compatibility surprises:** The old attach command must not silently overwrite evidence. Document the behavior and test it.
- **Overlong excerpts:** Excerpts are optional and user-supplied. Keep CLI list output concise; do not turn the database into a copy of copyrighted books or standards.
- **Scope creep:** No source downloads, PDF processing, AI assessment, review workflow, or publication features in this milestone.

## 14. Definition of done

Milestone 9 is complete when schema v8 safely migrates existing evidence, multiple independently identified passages can be recorded and managed, summaries and document integration remain deterministic and explicitly non-authoritative, the CLI is scriptable, all regression tests pass on the supported Python matrix, and the complete pull request has been reviewed. The milestone is not complete merely because the new table exists.
