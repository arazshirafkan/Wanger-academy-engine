# Milestone 11: Deterministic Revision Export Package

**Status:** Implemented in main by PR #25 (design) and PR #27 (implementation).  
**Base schema:** v9 (no schema migration planned)  
**Export format:** `wanger-academy-revision-export`, version `1`  
**Runtime policy:** Python standard library only

## 1. Purpose

Milestones 8 and 10 make a document revision a durable historical record of its
content, citations, evidence passages, and bibliography metadata. Milestone 11
makes that immutable record portable for editorial review and downstream tools.

The exporter creates one deterministic, offline package from one persisted
document revision. It does not publish to YouTube or generate media.

## 2. Source and consistency boundary

- Export only a persisted `DocumentRevision`, never a mutable working copy.
- Obtain all content through the immutable revision read API.
- Do not query current documents, sections, claims, evidence passages, or source
  catalogue rows to fill historical fields.
- Do not combine revisions or add current project metadata.
- The revision object is read once and treated as the complete input snapshot
  for the operation. The exporter must not mutate the revision or database.

## 3. Package layout

A successful export contains exactly three regular files:

```text
<output-directory>/
  document.md
  revision.json
  manifest.json
```

The package contains no generated media, PDFs, database files, secrets,
network-fetched metadata, or unrelated project records.

### 3.1 Markdown rendering

`document.md` is a human-readable editorial rendering containing:

1. Revision title, language, document type, revision number and revision ID.
2. Section headings and bodies in stored section order.
3. A clearly separated **Research notes (not inline citations)** appendix.
4. Within the appendix, sections and citation occurrences in their stored order,
   with each citation's claim statement, locator, optional note, and evidence
   passages. Include each passage's relationship, source title (resolved only
   from the revision bibliography tuple), location, optional excerpt and notes.
5. A clear legacy notice when `evidence_snapshot_version` is 0.

The current revision model has no character offsets or inline anchors. Therefore
the renderer must not invent inline citation placement or imply that appendix
notes are inline citations. Markdown is a readable rendering, not a lossless
interchange representation. Normalize rendered line endings to LF.

For each evidence passage, resolve `source_id` against the `source_id` values
in this revision's bibliography tuple. The match must be unique. If a source
is missing or duplicated, fail the export as an invalid/incomplete revision
snapshot; never consult the live source catalogue or invent a title. This
lookup rule is for Markdown presentation only; the JSON evidence object keeps
its `source_id` and the bibliography remains the authoritative metadata record.

### 3.2 Canonical revision JSON

`revision.json` is the lossless interchange representation. Its top-level
object has exactly these required keys:

- `format`: the literal `wanger-academy-revision-export`
- `format_version`: integer `1`
- `revision`: the complete revision snapshot object described below

The `revision` object has exactly these keys:

- `revision_id`: UUID string
- `document_id`: UUID string
- `revision_number`: integer
- `title`: string
- `language`: string
- `document_type`: enum string value
- `change_note`: string or null
- `created_at`: timezone-aware ISO 8601 timestamp normalized to UTC
- `evidence_snapshot_version`: integer, currently 0 or 1
- `sections`: array of section objects, in stored order
- `bibliography`: array of bibliography source objects, in snapshot-reader order

Each section object has exactly these keys:

- `revision_section_id`, `original_section_id`: UUID strings
- `section_key`, `title`, `body`: strings
- `position`: integer
- `citations`: array of citation objects, in stored order

Each citation object has exactly these keys:

- `revision_citation_id`, `original_citation_id`, `original_claim_id`:
  UUID strings
- `claim_statement`, `locator`: strings
- `note`: string or null
- `position`: integer
- `evidence`: array of evidence objects, in stored order

Each evidence object has exactly these keys:

- `revision_citation_evidence_id`, `original_evidence_id`, `source_id`:
  UUID strings
- `relationship`, `location`: strings
- `excerpt_text`, `notes`: strings or null
- `added_at`, `updated_at`: timezone-aware ISO 8601 timestamps normalized
  to UTC

Each bibliography source object has exactly these keys:

- `source_id`: UUID string
- `title`, `source_type`: strings
- `authors`: array of strings, preserving tuple order
- `publisher`, `publication_date`, `doi`, `url`, `language`,
  `abstract`: strings or null
- `accessed_at`: timezone-aware ISO 8601 timestamp or null, normalized to UTC
- `source_created_at`, `source_updated_at`: timezone-aware ISO 8601
  timestamps normalized to UTC

No additional keys are emitted in format version 1. UUIDs use canonical
lowercase hyphenated form. Enum values use their defined string values.
Timestamp values use UTC with a trailing `Z`; preserve null distinctly from an
empty string. String values, especially section bodies, are preserved exactly,
including their original line-ending characters. Publication dates remain
their stored date strings and are not converted into timestamps.

JSON serialization is UTF-8 without BOM, with sorted object keys, array order
preserved, `ensure_ascii=False`, separators `(",", ":")`, and exactly one
final LF. These settings are part of format version 1 and must be asserted in
tests. The schema above is normative; implementation must not silently omit a
persisted field or add environment-dependent values.

### 3.3 Manifest

`manifest.json` has exactly these keys:

- `format`: `wanger-academy-revision-export`
- `format_version`: integer `1`
- `revision_id`: UUID string
- `revision_number`: integer
- `language`: string
- `document_type`: enum string value
- `evidence_snapshot_version`: integer
- `checksum_algorithm`: `sha256`
- `files`: object with exactly `document.md` and `revision.json` keys;
  each value is the lowercase 64-character hexadecimal SHA-256 digest of the
  exact bytes written for that file

The manifest uses the same JSON serialization rules. It does not checksum
itself. Verify the payload bytes against the manifest digests before reporting
success.

## 4. Legacy snapshot semantics

A revision with `evidence_snapshot_version = 0` remains exportable:

- JSON preserves version 0 and empty evidence/bibliography arrays as returned
  by the revision API.
- Markdown explicitly says historical evidence and bibliography snapshots are
  unavailable because the revision predates snapshot support.
- The manifest records version 0.

For version 1, empty evidence and bibliography arrays mean the saved revision
genuinely had no evidence for its cited claims. Never conflate these states.

## 5. Determinism and integrity

- The same revision and format version produce byte-identical files regardless
  of current live catalogue state or machine.
- Do not include wall-clock export timestamps, random IDs, absolute paths,
  machine-specific paths, or platform-dependent line endings.
- All files are UTF-8 without BOM and use LF line endings. JSON string values
  retain the exact stored content; JSON escaping is serialization, not content
  normalization.
- Preserve domain-defined section, citation, evidence and bibliography array
  ordering. Do not alphabetize ordered sections or citation occurrences.
- Hash the exact bytes written for `document.md` and `revision.json`.
- Re-read the written payloads and verify their hashes before publication.

## 6. Filesystem safety and atomic publication

The final destination must not exist. This includes an existing empty
directory, a regular file, a symlink, and a dangling symlink. Never overwrite
or remove user data.

1. Require an explicit destination path with a final directory name. Resolve
   the existing parent directory strictly, reject a missing/non-directory
   parent, reject a destination resolving to the filesystem root, and reject
   invalid or empty final names. Build the final destination from the resolved
   parent and the unmodified final path component.
2. Create a uniquely named temporary directory as a sibling of the final
   destination, using `tempfile.mkdtemp`. This guarantees staging and final
   paths are on the same filesystem. Write only the three fixed package
   filenames inside this directory.
3. Flush and close each file before verification. Verify both payload hashes
   from the bytes on disk. Do not report success until the complete staged
   package is ready.
4. Publish with an atomic **no-replace** directory operation:
   - On Windows, use `os.rename(staging, destination)`; same-volume directory
     rename is atomic and fails if the destination already exists. Treat any
     destination-exists error as a safe failure.
   - On Linux, call libc `renameat2` through `ctypes.CDLL(None, use_errno=True)`
     with the C signature `int renameat2(int olddirfd, const char *oldpath,
     int newdirfd, const char *newpath, unsigned int flags)`. Set `argtypes`
     and `restype` explicitly, use `AT_FDCWD` (`-100`) for both directory
     descriptors with the absolute staging and destination paths, and pass
     `RENAME_NOREPLACE` (`1`). Read `errno` immediately when the call returns
     `-1`; map `EEXIST` to the existing-destination error. If the symbol is
     unavailable or the kernel/filesystem reports the operation unsupported
     (including `ENOSYS`, `EINVAL`, or `EOPNOTSUPP`), fail safely. Do not fall
     back to `os.rename`, plain `renameat`, or a check-then-rename sequence.
   - On other platforms, fail safely with a clear unsupported-platform error
     until an equivalent atomic no-replace primitive is implemented and tested.
5. If any step fails before publication, remove only the uniquely created
   staging directory. Never recursively remove, truncate, or otherwise clean
   up the requested destination. After successful publication, do not run
   cleanup against the final directory.
6. Handle destination races by relying on the atomic no-replace operation, not
   on a prior existence check. A competing process creating the destination
   must cause this export to fail without modifying that destination.

This policy deliberately supports Windows and Linux only for format version 1.
It guarantees atomic namespace publication and no replacement against a
competing destination creator. It does not claim crash/power-loss durability:
`flush` and close plus hash verification do not by themselves guarantee that
file and parent-directory metadata have reached stable storage. Adding explicit
`fsync` durability is a separate requirement and must not be implied by this
contract. The policy prefers a clear safe failure over weakening the
no-overwrite guarantee. Tests must exercise destination races where practical
and always cover pre-existing directories, files, symlinks (including dangling
symlinks where supported), staging cleanup, and unsupported-platform behavior.

## 7. CLI and application boundary

Proposed command:

```text
wanger-academy document revision export <revision-id> --output <directory>
```

- Unknown revision, invalid destination, existing destination, unsupported
  platform, serialization failure, checksum mismatch, or filesystem failure
  returns a non-zero exit code.
- Success prints the revision ID and final output directory.
- A small application service accepts an immutable revision and destination
  path and returns an immutable result with revision ID, output directory,
  generated filenames and checksums.
- The CLI delegates to the service; serialization and filesystem operations
  do not belong in domain models.
- Export never edits, archives, deletes, publishes, or restores a revision.

## 8. Compatibility and non-goals

- Database schema remains v9; no migration is planned.
- No runtime dependencies are added. Use standard-library modules such as
  `json`, `hashlib`, `pathlib`, `tempfile`, `os`, `ctypes`, and
  `shutil`.
- No changes to existing document, citation, revision or evidence APIs.
- Format version is explicit so future format changes do not silently alter
  existing consumers.
- No YouTube upload/scheduling/authentication, PDF/DOCX/HTML/subtitle rendering,
  citation-style conversion, invented inline citation positions, AI writing or
  fact checking, source discovery, DOI resolution, scraping, OCR, network
  access, media generation, approval workflows, release promotion or external
  storage.

These are separate decisions and must not become hidden dependencies of this
milestone.

## 9. Acceptance criteria

- Export reads only one persisted immutable revision and its snapshot data.
- The JSON output conforms exactly to the version-1 key/type contract above.
- Persian and English content round-trip exactly as UTF-8 in `revision.json`.
- Section body strings retain their exact original line-ending characters in
  JSON; Markdown uses LF.
- Citation/evidence appendix notes are clearly not represented as inline
  citations.
- Version-0 and version-1 revisions remain distinguishable when arrays are
  empty.
- Manifest checksums match exact payload bytes and are verified before success.
- Repeated exports of the same revision produce byte-identical files.
- Existing destinations are never overwritten, including under a destination
  creation race.
- No partial final package is visible after a failed export; only staging data
  created by the operation is cleaned up.
- Database state is unchanged by export.
- Tests cover unknown revisions, schema shape, serialization settings,
  deterministic output, checksums, Unicode, legacy semantics, filesystem
  failures, symlinks, destination races and platform-specific safe behavior.
- Ruff lint/format and the complete GitHub Actions matrix pass on Python 3.11
  and 3.14.

## 10. Implementation sequence

1. Freeze the JSON schema and Markdown appendix layout in this design.
2. Add immutable export result models and a focused application service.
3. Serialize revision snapshots only; add deterministic ordering and checksums.
4. Implement Windows and Linux atomic no-replace publication with safe failure
   on unsupported platforms.
5. Add the revision export CLI command.
6. Add tests for byte determinism, integrity, Unicode, legacy completeness,
   and filesystem safety.
7. Document the export contract and CLI in the README.
8. Run the full CI matrix and perform a separate code review before merge.

This was the pre-implementation gate. It was satisfied before the design and implementation were merged into main through PRs #25 and #27.


## 11. Implementation status

The design and implementation are merged into `main`:
- PR #25 merged the design contract.
- PR #27 implemented the exporter, CLI command, README usage, and regression
  tests.
- GitHub Actions run #50876410645 passed all four combinations of Ubuntu and
  Windows with Python 3.11 and 3.14, including Ruff lint, formatting, and the
  complete test suite (334 tests per job).

The export remains a local filesystem operation. It does not publish content,
perform network access, or add runtime dependencies.
