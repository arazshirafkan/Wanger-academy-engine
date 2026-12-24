# Advanced AI Assistance

Phase 22 adds an optional, project-scoped AI layer. It is an assistant, not an
autonomous editor or scientific authority.

## Provider and model selection

Each project stores a provider and model identifier independently. The default
is `local_rules / deterministic-v1`, which is offline, free, and does not
contact a model. The optional `openai_compatible` adapter accepts an
operator-configured model ID and chat-completions endpoint. This covers
OpenAI-compatible hosted APIs and local Ollama-compatible endpoints; it does
not imply that every model supports vision or every vendor's extensions.

Remote endpoints must use HTTPS. Plain HTTP is permitted only for loopback
hosts (localhost, 127.0.0.1, ::1) to support a local model runtime. API keys
are stored through the existing operating-system keyring abstraction and are
never written to the AI SQLite database or returned by the API. Provider
configuration is project-scoped; the key is workspace-scoped.

The application does not silently select a paid model, fetch a model catalogue,
or make a provider request during setup. The operator must explicitly configure
the endpoint/model and key.

## Analysis capabilities

Five explicit modes are available:

- Research assistance: distinguish claims, hypotheses, and unknowns; do not
  invent citations, DOIs, or papers; identify evidence gaps.
- Document analysis: summarize supplied text, structure, claims, and ambiguity.
- Image analysis: send a bounded PNG/JPEG/WebP image to a configured
  vision-capable model and ask it to separate observation from inference.
- Quality review: review traceability, contradictions, unsupported claims,
  clarity, and terminology.
- Improvement suggestions: propose edits with rationale without changing the
  source document.

The existing Smart Research Engine remains responsible for scholarly source
discovery and page-addressable evidence. AI research assistance only receives
the material supplied in the request; it does not pretend to have searched the
literature. Offline mode runs transparent deterministic text heuristics and
cannot interpret image pixels. Existing deterministic editorial quality
checks remain authoritative for their defined structural checks. AI findings
are advisory and never approve, overwrite, or publish a document.

Inputs are limited to 80,000 text characters and 5 MiB per image. Responses
are bounded to 4 MiB and requests time out after 45 seconds. Output tokens are
bounded between 64 and 4,096. Image content is sent to the configured provider
only when the user explicitly submits image analysis.

## Project memory

Memory is project- and workspace-scoped. Users must explicitly create each
memory item and choose a category (decision, fact, preference, constraint, or
note). No conversation is silently promoted into memory. The user chooses
whether saved memory is included in each analysis request, and can delete
individual entries. Memory is context, not evidence, and must not be used as a
substitute for citations or source records.

AI settings and project memory are stored in a dedicated SQLite sidecar next to
the domain database (`<domain-database>.ai.sqlite3`). Backup/restore procedures
must include this sidecar. API keys are held separately in the operating-system
keyring and are not part of SQLite backups.

## Usage and cost controls

The existing transactional usage ledger is reused. Each remote request reserves
monthly request, input-token, output-token, and optional cost budget before
the network call. The reservation is settled using provider-reported token
usage where available; failed calls release the reservation. Operators can set
per-workspace monthly limits and optional input/output price-per-million values.
When prices are not configured, actual USD cost is reported as unknown rather
than guessed. The local deterministic provider has zero model-token cost.

## API surface

All routes are authenticated and inherit the existing project/workspace
isolation middleware:

- `GET /api/projects/{project_id}/ai`
- `PUT /api/projects/{project_id}/ai/provider`
- `PUT /api/projects/{project_id}/ai/key`
- `PUT /api/projects/{project_id}/ai/budget`
- `POST /api/projects/{project_id}/ai/analyze`
- `POST /api/projects/{project_id}/ai/memory`
- `DELETE /api/projects/{project_id}/ai/memory/{memory_id}`

The bilingual workspace exposes provider configuration, key entry, budgets,
analysis modes, image upload, opt-in memory inclusion, and explicit memory
management.

## Operational and scientific limitations

- No API key, paid subscription, or remote provider is required for the default
  offline mode.
- A live remote request, real provider billing, vendor-specific model behavior,
  and vision quality are not exercised by deterministic CI.
- The configured model must support the requested modality; image analysis
  requires a vision-capable model.
- Provider prices are operator-supplied estimates. If prices are omitted, cost
  is unknown, not zero.
- AI output can be wrong, biased, incomplete, or fabricated. It must be
  checked against source passages and engineering standards by a qualified
  human. The system does not certify calculations, structural safety,
  compliance, peer review, or scientific truth.
- This phase does not automatically ingest every managed PDF into a model,
  fine-tune models, build embeddings/vector search, run background agents, or
  apply suggestions to production documents.
- API keys are workspace-scoped in the operating-system keyring. Keyring
  availability and backup remain host responsibilities; keys are not included
  in SQLite backups.
