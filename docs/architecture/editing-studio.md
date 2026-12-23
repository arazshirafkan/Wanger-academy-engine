# Editing Studio

Phase 19 adds a bilingual editing workspace over the existing project, storyboard,
narration, motion-timeline, managed-file, and render-job services. It is a focused
editorial workspace, not a nonlinear multitrack video editor or a replacement for
the domain model.

## Capabilities

- Select a project and storyboard, then edit scene title, visual brief, shot type,
  animation brief, narration cue, and ordering. The scene remains linked to its
  original script section.
- Browse saved, project-scoped motion timelines and inspect their complete
  versioned JSON. Saving creates a new immutable timeline rather than silently
  rewriting a prior render's inputs.
- Adjust narration cue start/end times on draft or in-review tracks. Approved
  narration is immutable; changed cues return an in-review track to draft and
  must be reviewed and approved again.
- Export approved subtitles as SRT or WebVTT.
- Choose Full HD, HD, 4K UHD, vertical 9:16, or square 1:1 MP4 profiles and
  frame rates from 24 to 60 FPS. Render planning continues to enforce approved
  narration, manually reviewed contiguous cue timing, project ownership,
  cleared asset rights, file hashes, and bounded dimensions/duration.
- Queue render work through the existing durable job queue, inspect recent job
  states, preview managed MP4 output, and run a post-render quality report.
- Quality inspection checks the MP4 container signature and file size, and,
  when local FFprobe is installed, checks video/audio streams, codecs, dimensions,
  frame rate, duration, and optional narration-duration alignment.

## API additions

- `PATCH /api/storyboards/{storyboard_id}/scenes/{scene_id}`: update supported
  scene metadata without changing the source section relationship.
- `GET /api/projects/{project_id}/motion-timelines`: list valid timelines owned
  by storyboards in the selected project.
- `GET /api/render/quality/{relative_path}`: inspect a managed MP4. Paths are
  confined to the configured managed-file root; optional
  `expected_duration_ms` enables duration-alignment checking.

The existing narration timing, status, subtitle, render-manifest, render-job,
and preview endpoints are reused.

## Safety and operational boundaries

- All API calls require the authenticated workspace session and existing
  role-based write permission. Mutations retain the existing same-origin check.
- Scene edits validate field allowlists and keep project/storyboard ownership.
- Timeline files are loaded only from the managed timeline directory and are
  checked against the selected project's storyboard ownership.
- Render output and preview paths remain confined to managed storage. FFprobe
  is invoked with an argument array, no shell, and a 15-second timeout.
- The editor never bypasses rights review or narration approval.
- FFprobe is optional. Without it, the quality report clearly marks technical
  stream checks as unavailable; a container signature alone is not a full
  quality certification.
- FFmpeg rendering remains a separate worker operation. Adding a job to the
  queue is not proof that the video has rendered; the worker must be running.

## Non-goals

This phase does not implement frame-accurate multi-track compositing, waveform
editing, arbitrary subtitle text rewriting, keyframe curves, proxy media,
collaborative live editing, cloud rendering, or automated visual/factual
certification. Those require separate domain and operational designs.

## Validation

Automated tests cover scene metadata updates and validation, project-scoped
timeline listing, managed MP4 quality inspection, and path confinement. The
existing render tests continue to validate manifest integrity, FFmpeg command
safety, motion filter graphs, and output publication. GitHub Actions remains
the final cross-platform acceptance gate.
