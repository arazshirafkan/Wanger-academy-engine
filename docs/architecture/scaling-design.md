# Scaling design: beyond one computer

**Status: design only. Nothing on this page is implemented in 1.0.**

## What 1.0 supports

One process on one computer, with SQLite and local files. Writers wait for each other: every write
takes its lock before reading, so simultaneous saves queue instead of failing. Render jobs have a
90-second lease that the worker renews; a job whose worker disappeared is retried or reported as
failed. Extra render workers may run on the **same** computer. Publishing runs inside the web
process, so a second web process is not supported.

Measured with `tests/performance/measure.py` on a 4-core Linux test machine (500 claims, an edit
with 200 clips, a 300 MB upload): ordinary pages answer in 7–17 ms, eight clients write about 50
records a second, and the server uses about 150 MB of memory, also during the upload. Rendering is
the real limit: it uses all processor cores and handles one video at a time.

This suits one person or a small team. The first thing to run out is rendering time, not the
database.

## When to change something

| Sign | Step |
|---|---|
| Videos wait long, pages are fast | More render workers on the same computer, then step 2 |
| Pages slow while people save | PostgreSQL (step 1) |
| Disk full, or several servers need the media | Object storage (step 2) |
| One computer failing is unacceptable | All steps, then two web processes |

## Step 1: PostgreSQL

- Repositories already hide SQL from services. Add a PostgreSQL implementation behind the same
  classes and choose it from a database address. SQLite stays the default.
- Merge the sidecar databases into schemas of one database. That removes the only place where one
  action writes to two databases without a common transaction.
- Replace `BEGIN IMMEDIATE` with row locks and `SELECT … FOR UPDATE SKIP LOCKED` for the job queue.
- Write migrations once per database, run the complete test suite against both, and provide a
  one-time copy tool that compares row counts and hashes.

## Step 2: Object storage and remote workers

- `FileStore` is the boundary: `put_file`, `read`, `plain_file`, `delete`. An S3-compatible
  implementation keeps the same relative paths. Downloads become short-lived signed addresses.
- A remote worker downloads a render's inputs by SHA-256, renders in a temporary folder, uploads the
  result, and reports the hash. Render manifests already contain every input hash.
- Workers authenticate with their own token, limited to claiming and finishing jobs.

## Step 3: Several web processes

- Move rate limits and login attempt counters to the shared database.
- Let publishing and scheduled backups run under a leader lease, so each happens once.
- Backups become PostgreSQL dumps with point-in-time recovery plus object versioning. The
  single-file backup remains for moving one workspace.

## Order and cost

Step 2 can be done before step 1 and solves the most likely problem. All steps work with free
software (PostgreSQL, MinIO or Garage) on the owner's own machines. A hosted service would cost
money and needs a separate owner decision.
