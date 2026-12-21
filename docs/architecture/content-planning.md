# Content Planning

**Status:** Implemented on `main` by PR #32. The required GitHub Actions
matrix passed on Ubuntu and Windows with Python 3.11 and 3.14.

## Purpose

Content Planning turns a documentary project and its researched claims into
an explicit educational structure before script drafting. It does not generate
scripts or certify factual accuracy.

## Domain

A content plan belongs to one project and records:
- Intended audience profile and assumed prior knowledge.
- Included and excluded topic scope.
- Output language and optional target duration.
- Lifecycle state: draft, in review, or approved.
- Ordered, measurable learning objectives.
- Ordered chapters with summaries and estimated minutes.
- Links from planned chapters to reusable factual claims.

Claims remain in the existing claim catalogue. Evidence passages and source
records remain authoritative in their existing tables; the planning layer
references claim IDs and derives coverage information without copying or
mutating research records.

## Readiness report

The deterministic report calculates planned duration and, for each chapter,
counts linked claims, claims with at least one evidence passage, and claims
with at least one contradicting passage. It flags:
- Missing learning objectives or chapters.
- Chapters without linked claims.
- Claims without recorded evidence.
- Claims with contradicting evidence.
- A mismatch between estimated and target duration.

These are editorial review signals, not confidence scores or truth judgments.
Approval is blocked while any readiness finding remains.

## Persistence and compatibility

Schema v11 adds content_plans, plan_learning_objectives, plan_chapters, and
plan_chapter_claims. The v10-to-v11 migration is incremental and transactional.
Existing projects, research, claims, evidence, documents, and revision snapshots
are not rewritten.

## CLI

~~~bash
wanger-academy plan create <project-uuid> "Bridge foundations" --audience-profile "General audience" --prior-knowledge "Basic understanding of loads" --scope-in "Foundation systems" --scope-out "Detailed soil calculations" --language en --target-duration 12
wanger-academy plan objective <plan-uuid> "Explain how foundations transfer loads"
wanger-academy plan chapter <plan-uuid> introduction "Why foundations matter" --summary "Introduce load transfer" --position 0 --minutes 3
wanger-academy plan link-claim <chapter-uuid> <claim-uuid>
wanger-academy plan report <plan-uuid>
wanger-academy plan status <plan-uuid> in_review
wanger-academy plan list <project-uuid>
~~~

Script drafting, automated research discovery, automated claim extraction,
scientific verification, visual planning, and publication remain out of scope.
