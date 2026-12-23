# Phase 11: Audience and Traffic-Source Analytics

## Status

Implemented on the Phase 11 branch. Release status is determined by the reviewed PR, merge, and full CI matrix, not by this design note alone.

## Goal

Extend Phase 10's per-video daily totals with official, read-only YouTube Analytics reports that describe how viewers discover videos and where viewers continue or stop watching. Preserve immutable provenance and translate measurements into cautious editorial inspection prompts.

## Supported reports

### Traffic sources

The channel report uses the required `insightTrafficSourceType` dimension and the supported `engagedViews`, `views`, and `estimatedMinutesWatched` metrics. An optional single-video filter narrows the report. The query does not request unsupported metric/dimension combinations or monetary scopes.

The returned categories are preserved as supplied by YouTube. The report can help distinguish search, suggested-video, external, browse, notification, and other referrer categories when YouTube returns them. It does not infer a viewer's intent or explain why a source generated traffic.

### Audience retention

The per-video report uses the required `elapsedVideoTimeRatio` dimension and the supported `audienceWatchRatio`, `relativeRetentionPerformance`, `startedWatching`, and `stoppedWatching` metrics. The API requires one video ID. The ratio is a normalized position in the video, not a timestamp; the application does not map it to storyboard scenes or claim a particular edit caused a drop.

## Persistence and integrity

Schema v18 adds `youtube_audience_snapshots`. Each row stores the channel, optional video, report kind, requested date range, fetch timestamp, row count, optional project association, canonical JSON payload, and SHA-256 digest. Snapshot rows are append-only and guarded against update/delete. The migration is transactional and preserves the Phase 10 daily analytics tables and all earlier data.

The payload retains the response header order and normalized row values. Reading a snapshot verifies both its digest and row count before returning it. Re-fetching creates a new snapshot; it never replaces historical data.

## CLI

Fetch traffic sources for a channel:

```powershell
wanger-academy --database .\data\wanger_academy.db analytics audience-fetch --kind traffic_sources --start-date 2026-01-01 --end-date 2026-01-31 --client-secrets .\secrets\oauth-client.json
```

Optionally filter traffic sources to one video with `--video-id VIDEO_ID`.

Fetch retention for one video:

```powershell
wanger-academy --database .\data\wanger_academy.db analytics audience-fetch --kind retention --video-id VIDEO_ID --start-date 2026-01-01 --end-date 2026-01-31 --client-secrets .\secrets\oauth-client.json
```

Use `--channel-id` when the authenticated Google account manages multiple channels, and `--project-id` to associate the immutable snapshot with an existing project. Inspect and integrity-check a snapshot:

```powershell
wanger-academy --database .\data\wanger_academy.db analytics audience-report REPORT_ID
```

The existing read-only OAuth scopes are reused: `yt-analytics.readonly` and `youtube.readonly`. No upload, channel-management, monetization, or write scope is requested. Existing stored credentials are reused only when both scopes are already granted; otherwise the OAuth flow requests consent again and stores the token in the OS keyring.

## Editorial feedback rules

Traffic-source diagnostics are descriptive and conservative. They can flag a dominant acquisition category and the presence of YouTube Search or Suggested Videos. Retention diagnostics can identify sampled positions below a fixed ratio and positions above YouTube's relative-retention baseline. Every recommendation explicitly warns against causal interpretation.

These reports do not automatically edit titles, thumbnails, scripts, scenes, publishing settings, or schedules. They do not override evidence standards, technical accuracy, rights clearance, or human approval.

## Limits and privacy

- Reports can be delayed, omitted, or privacy-thresholded by YouTube.
- Retention is sampled at API-provided elapsed-video ratios; it is not a frame-accurate or timestamped edit map.
- Traffic-source detail is not fetched; only the top-level source category is included.
- This phase does not add age/gender, geography, device, revenue, ad performance, A/B tests, or Reporting API bulk-download jobs.
- No data is fetched automatically. The operator explicitly runs each command.
- No real channel OAuth smoke test is run in CI. Fake provider tests exercise query parameters, header ordering, response validation, persistence, integrity, and migration rollback.

## Acceptance

- Transactional v17-to-v18 migration and rollback test.
- Traffic-source query uses only fields supported by the official channel report.
- Retention query requires and filters exactly one video.
- Response header order is authoritative; malformed rows, duplicate dimensions, invalid values, and unsafe ranges are rejected.
- Snapshots are immutable, SHA-256 verified, and associated with an existing project only.
- Conservative, non-causal editorial diagnostics.
- Fake API/provider and CLI tests, Ruff lint/format, and Ubuntu/Windows × Python 3.11/3.14 CI matrix.

## Official API references

- https://developers.google.com/youtube/analytics/channel_reports
- https://developers.google.com/youtube/analytics/dimensions
- https://developers.google.com/youtube/analytics/reference/reports/query
- https://developers.google.com/youtube/analytics/data_model
