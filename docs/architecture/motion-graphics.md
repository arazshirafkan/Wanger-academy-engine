# Motion graphics and animation

## Purpose

Phase 18 adds a reproducible motion timeline to the existing storyboard and
local FFmpeg render pipeline. It animates approved visual assets without
introducing a hosted rendering service or a new runtime dependency.

## Timeline contract

A version-1 JSON timeline is scoped to one storyboard and contains its ordered
scene UUIDs. Each scene selects only allowlisted values:

- Camera: static, zoom in/out, pan left/right/up/down.
- Transition: cut, fade, wipe left, slide right, smooth left, circle open,
  or pixelize. The first scene must use a zero-duration cut.
- Effect: none, grayscale, sepia, contrast, or vignette.
- Construction overlays: up to 20 progressive rectangular components per
  scene, using normalized 0..1 geometry, bounded start/end milliseconds, and
  a fixed semantic palette (steel, concrete, safety, timber, blueprint).

The timeline validator rejects unknown filters and expressions, duplicate or
out-of-order scenes, invalid geometry, excessive transition lengths, and
construction elements that exceed the scene's measured narration duration.
User input is never interpolated as an FFmpeg expression.

## Render behavior

The render manifest embeds the validated timeline and hashes it together with
the rest of the canonical render inputs. The local FFmpeg adapter applies
Ken-Burns-style camera motion, color effects, progressive structural overlays,
and xfade transitions. Crossfades overlap scenes and the final frame is held
to preserve the approved narration runtime. The original narration remains
the primary audio; optional project-scoped, rights-cleared background music is
mixed at a reduced level and ducked under speech with sidechain compression.

All visual and audio assets are re-hashed before execution. Background music
must be a local audio asset belonging to the same project and have human-
cleared rights. No remote media is fetched. FFmpeg is invoked without a shell,
with bounded duration, dimensions, frame rate, threads, and execution timeout.
Output is published without replacing an existing file.

## Workspace and API

The bilingual Motion Graphics workspace creates a timeline from a project
storyboard, exposes global camera/transition/effect defaults, and accepts
per-scene overrides plus progressive construction-element JSON. The saved
timeline is kept in the managed file store with restrictive local permissions.
A render manifest can reference the saved timeline and is queued through the
existing background render worker.

API:
- POST /api/projects/{project_id}/motion-timelines
- GET /api/projects/{project_id}/motion-timelines/{timeline_id}
- POST /api/projects/{project_id}/render-manifests with motion_timeline_id

CLI:
`wanger-academy render plan ... --motion-timeline ./timeline.json`

## Limits and editorial review

Construction overlays are schematic rectangles, not structural analysis or
BIM/CAD geometry. They must be authored and reviewed by an editor or engineer.
Camera moves and transitions are deterministic effects, not 3D reconstruction.
No AI video generation, physical simulation, or automatic engineering
validation is claimed. Background music and all other assets must have
documented rights before rendering. The timeline controls composition; it
does not approve the script, narration, factual claims, or licensing.
