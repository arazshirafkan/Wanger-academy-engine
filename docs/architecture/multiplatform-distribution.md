# Multi-platform Distribution

> Direct publishing to connected accounts is handled by the publishing center; see
> [Production platform](production-platform.md). This page covers versioned export bundles.

## Scope

The distribution catalogue is workspace- and project-scoped. It separates a
destination channel from the content version prepared for that channel and
from the release schedule. This allows one documentary to have independent
titles, descriptions, metadata, and body text for YouTube, a website, and each
social destination.

Supported destination identifiers are YouTube, website, Instagram, TikTok,
LinkedIn, X, and Facebook. A channel record stores only non-secret identity
and presentation settings. Credentials must remain in a provider credential
store and are explicitly rejected from channel settings.

## Channels and content versions

- Channels are unique by workspace, project, platform, and name.
- Each content key has monotonically increasing, immutable versions per channel.
- A new version never overwrites an earlier version.
- Version metadata and content are bounded and validated before persistence.
- Workspace and project scope is checked in every store operation and inherited
  by the authenticated web API middleware.

## Release bundles

Every version can be exported as a ZIP bundle containing Markdown content,
description text, canonical metadata, a platform-oriented JSON payload, a
SHA-256 inventory, and a human review note. Website bundles additionally
include a basic static index.html page with escaped title and content.
Social bundles are prepared for manual review and platform upload.

A ZIP export is not a remote deployment. Website hosting credentials and
deployment targets are not configured by this phase. Social network APIs each
have separate app review, scopes, account types, rate limits, and terms; this
phase deliberately does not pretend a generic credential or webhook can safely
publish to all of them.

## YouTube

The existing official YouTube Data API v3 integration remains the live upload
path. It uses user-consented OAuth, OS keyring credentials, resumable uploads,
remote reconciliation, and explicit release approval. Distribution channels
and versions provide a multi-channel editorial catalogue; operators must use
the existing YouTube release packaging and youtube upload workflow for a
live upload. The new distribution schedule catalogue does not bypass that gate.

## Scheduling and approvals

- Local wall-clock time is paired with an explicit IANA timezone and converted
  to UTC before storage.
- Past times, invalid zones, and ambiguous/nonexistent daylight-saving times
  are rejected.
- Scheduling requires an authenticated approver and a version belonging to the
  selected channel.
- Schedules can be listed, cancelled while pending, queried by a worker through
  the due queue, and marked published only with an HTTPS external URL.
- The due queue is a durable scheduling primitive, not a background dispatcher.
  Automatic delivery to website/social APIs requires a configured platform
  adapter and deployment worker; none is silently simulated.

## Storage and operations

The catalogue lives in the <domain-database>.distribution.sqlite3 sidecar.
Include this sidecar in backup and restore alongside the other Wanger Academy
sidecar databases. The catalogue contains no OAuth tokens or API secrets.

## Verification

Unit tests cover platform allowlists, secret rejection, workspace/project
isolation, immutable version numbering, channel/version consistency, future
schedule validation, daylight-saving ambiguity, cancellation, publication
recording, due queue, and export bundles. Web tests cover authentication,
origin protections, API validation, and ZIP export responses. CI does not make
live network calls or publish to real accounts.
