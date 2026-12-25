# Phase 10: YouTube Analytics and Improvement

## Status

Implementation on `feat/phase-10-analytics-improvement`; acceptance is pending the
pull request's full CI matrix. This document describes the intended shipped
behavior and its boundaries.

## Goal

Turn channel-owned YouTube performance data into reproducible, cautious
editorial feedback. Analytics should help answer what happened and where to
investigate next. They must never decide whether a technical claim is true,
replace source review, or optimize away the educational purpose of a video.

## Data sources and privacy

Two ingestion paths are supported:

1. **Offline CSV import** from a YouTube Studio export or a separately obtained
   report. It requires a UTF-8 CSV with a date/day column and a video_id column.
   Recognized optional metrics are views, estimated minutes watched, average
   view duration, average view percentage, likes, comments, shares, subscribers
   gained/lost, impressions, and impression click-through rate. Unavailable
   values remain null; they are never silently converted to zero. The importer
   expects a normalized daily CSV schema, not every raw YouTube Studio export
   layout; normalize Studio columns and date granularity before importing.
2. **Optional read-only YouTube Analytics API v2** for one video and a bounded
   date range. OAuth requests only `yt-analytics.readonly` and
   `youtube.readonly`; credentials are stored in the OS keyring. It does not
   request monetization, upload, or account-management scopes. The API adapter
   requests views, watch time, average view duration/percentage, likes,
   comments, shares, and subscribers gained/lost. YouTube Studio thumbnail
   impressions and impression CTR are not included in this targeted-query
   request. The separate YouTube Reporting API bulk reports expose
   `video_thumbnail_impressions` and `video_thumbnail_impressions_ctr`, but
   bulk-report job/download ingestion is outside this phase. Those metrics can
   be analyzed when supplied in a normalized CSV from a source that provides
   them.

No analytics are fetched automatically, no channel is silently assumed, and no
credentials or raw exports are committed. If the Google account manages
multiple channels, the operator must select one with `--channel-id`. A user
explicitly runs the import or fetch command. The API path stores the authenticated channel ID and video ID,
not account credentials.

YouTube Analytics data is delayed and can differ from real-time YouTube Studio
figures. The API may omit the most recent days until processing is complete;
the report therefore records and displays both the requested period and the
actual first/last returned dates. Dates in YouTube Analytics day reports follow
YouTube's Pacific-time day boundary. Reports are immutable snapshots: importing the same period
again creates a new snapshot, preserving what was known at each collection
time. The application does not silently overwrite older snapshots.

## Stored data and provenance

Schema v17 adds:

- `youtube_analytics_snapshots`: channel, optional project, optional single
  video, period, source, fetch timestamp, row count, and SHA-256 digest.
- `youtube_analytics_daily_metrics`: one immutable row per day/video with
  the raw recognized metric values as JSON.

Both tables have append-only update/delete guards. The project reference uses
`ON DELETE SET NULL`, so historical metrics survive project deletion. Metric
rows retain null for fields that were unavailable. The digest covers a
canonical serialization of the ordered imported data rows.

A normalized CSV can use this header (leave unavailable metric cells empty):

```csv
date,video_id,video_title,views,estimated_minutes_watched,average_view_duration,average_view_percentage,likes,comments,shares,subscribers_gained,subscribers_lost,impressions,impression_click_through_rate
2026-01-01,VIDEO_ID,Example title,120,60,30,42.5,8,2,1,3,0,2400,4.2
```

All rows must be daily rows, unique by date/video ID, and inside the explicitly
supplied report period. The values for watch time are minutes, average duration
is seconds, and percentage fields use 0–100 percent units.

## Analysis

- Summaries add count/time metrics only when the metric is present in every row.
  Partial values are not mislabeled as complete totals.
- Average view duration and average view percentage are weighted by views.
- Impression click-through rate is weighted by impressions, not averaged as
  an unweighted mean of daily percentages.
- Period comparisons require the same channel, same scope (same single video or
  channel-wide aggregate), same project association, equal-length non-overlapping
  date windows, and existing reports.
- Comparisons show absolute and percentage changes. A zero baseline has no
  percentage change rather than an invented infinity. Comparison output also
  includes requested and returned date coverage and warns when the API omitted
  dates or the actual coverage spans differ.

## Improvement diagnostics

The initial recommendation engine is deterministic and deliberately modest:

- A CTR decrease of at least one percentage point with at least 100
  impressions in both periods suggests reviewing title/thumbnail clarity and
  the audience promise.
- An average-view-percentage decrease of at least five points with at least
  100 views in both periods suggests inspecting the opening, pacing, and
  chapter-to-promise match.
- A view decrease greater than 30% with at least 100 views in both periods
  suggests checking impressions, traffic sources, publication age, and
  seasonality before drawing conclusions.

These are investigation prompts, not causal findings, scientific assessments,
or automatic edits. Small samples and unavailable metrics do not trigger the
corresponding advice. Every report reiterates that evidence standards, rights
clearance, and editorial approval must not be weakened to improve engagement.

## CLI

Import a Studio/API CSV export:

```powershell
wanger-academy --database .\\data\\wanger_academy.db analytics import .\\exports\\video.csv --channel-id UCxxxxxxxx --start-date 2026-01-01 --end-date 2026-01-31
```

Fetch one video's daily report through read-only OAuth:

```powershell
wanger-academy --database .\\data\\wanger_academy.db analytics fetch --video-id VIDEO_ID --start-date 2026-01-01 --end-date 2026-01-31 --client-secrets .\\secrets\\oauth-client.json
# Add --channel-id CHANNEL_ID when the Google account manages multiple channels
```

Inspect and compare immutable reports:

```powershell
wanger-academy --database .\\data\\wanger_academy.db analytics list
wanger-academy --database .\\data\\wanger_academy.db analytics report REPORT_ID
wanger-academy --database .\\data\\wanger_academy.db analytics compare EARLIER_REPORT_ID LATER_REPORT_ID
```

## Optional live acceptance test

The read-only live smoke test is skipped by default. After enabling the YouTube
Analytics API and configuring a Desktop OAuth client, set these environment
variables and run only that test:

```powershell
$env:WANGER_YOUTUBE_ANALYTICS_LIVE = "1"
$env:WANGER_YOUTUBE_ANALYTICS_CLIENT_SECRETS = ".\\secrets\\oauth-client.json"
$env:WANGER_YOUTUBE_ANALYTICS_CHANNEL_ID = "CHANNEL_ID"
$env:WANGER_YOUTUBE_ANALYTICS_VIDEO_ID = "VIDEO_ID"
$env:WANGER_YOUTUBE_ANALYTICS_START_DATE = "2026-01-01"
$env:WANGER_YOUTUBE_ANALYTICS_END_DATE = "2026-01-07"
pytest tests/test_youtube_analytics_live.py
```

It requests read-only scopes and only reads daily report rows. It does not
upload, edit, publish, or change channel settings. The test is not run in CI
because it requires the operator's Google account and OAuth consent.

## Explicit limitations

- The first API adapter fetches one video's daily report, not a complete channel
  dashboard or every video's data in one operation.
- Traffic-source breakdowns, geography, demographics, audience-retention
  curves, revenue, ad metrics, thumbnail A/B tests, and automated publishing
  changes are not included. The separate YouTube Reporting API bulk-report
  workflow is not implemented.
- The CSV importer accepts recognized daily video metrics; it is not a general
  parser for every YouTube Studio export layout. Normalize column names to the
  documented schema if the export differs.
- Analytics availability depends on the authenticated channel, YouTube API
  project configuration, OAuth consent, and YouTube's reporting thresholds.
- No live channel request is needed in CI. The adapter is tested against a fake
  Google API client; an operator may opt into a real read-only fetch after
  configuring OAuth.

## Acceptance

- Transactional v16-to-v17 migration, including rollback and preservation of
  existing project data.
- Strict CSV validation, date/range checks, duplicate detection, safe file
  handling, numeric bounds, and null preservation.
- Immutable snapshots, canonical data hashes, foreign-key integrity, and
  append-only guards.
- Correct weighted summaries, comparisons, thresholds, and no-causality
  editorial wording.
- Fake API tests for header-driven column mapping and query parameters.
- CLI tests for import, list, report, compare, and OAuth/provider isolation.
- Ruff lint/format and full pytest matrix on Ubuntu and Windows, Python 3.11
  and 3.14.
- README, roadmap, and current-state documentation accurately describe shipped
  behavior.

## Official API references

- [YouTube Analytics API: reports.query](https://developers.google.com/youtube/analytics/reference/reports/query)
- [YouTube Analytics API: data model and data freshness](https://developers.google.com/youtube/analytics/data_model)
- [YouTube Analytics API: dimensions](https://developers.google.com/youtube/analytics/dimensions)
- [YouTube Analytics API: metrics](https://developers.google.com/youtube/analytics/metrics)
- [YouTube Reporting API: metrics](https://developers.google.com/youtube/reporting/v1/reports/metrics)

## Web workspace

The Reports & analytics screen imports daily CSV files, shows weighted
summaries, compares equal-length periods, and displays audience snapshots. It
only shows snapshots linked to the selected project, so pass `--project-id` when
fetching through the CLI. OAuth fetching itself remains a CLI operation.
