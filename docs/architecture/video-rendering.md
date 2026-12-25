# Video Rendering

## Status

Phase 8 is implemented and merged into `main` by PR #45. It adds a
deterministic render manifest and an optional local FFmpeg execution path.
The manifest is the reproducible record of the selected inputs and encoding
profile; output bytes are not guaranteed to be bit-for-bit identical across
FFmpeg versions, operating systems, or codec builds.

## Pipeline

The renderer consumes three approved project inputs:

1. A storyboard whose source script is still approved.
2. An approved narration track built from an immutable revision of that exact
   script document and language.
3. One project-owned audio asset containing the recorded narration.

Every narration cue must have manually reviewed timing, start at 0 ms, and be
contiguous with the previous cue. Estimated cue timing is deliberately rejected
for rendering because it is not synchronized to a recording. The storyboard
must cover every narration section, and each scene must have exactly one
`primary` local image, diagram, video, or pre-rendered animation asset. Multiple scenes within one
section divide that section's narration duration evenly in storyboard order.

The manifest records:
- Script, storyboard, narration track, and revision identifiers.
- Scene ordering, section keys, timeline boundaries, and source asset IDs.
- Absolute local paths, file sizes, and computed SHA-256 hashes for every input.
- Human-cleared license/rights metadata and attribution text.
- The narration audio asset and exact SRT subtitle content generated from the
  approved narration track.
- Video profile, duration, output path, and manifest SHA-256.

The manifest is canonical JSON (UTF-8, sorted keys, compact separators). Its
SHA-256 is calculated over the complete manifest payload excluding the digest
field itself. Execution verifies the digest and validates all schema values,
resource limits, source file sizes, and source hashes before invoking FFmpeg.

## Registering the local media

Register each local file as a project asset and record the human-reviewed rights
decision. The asset registry stores metadata and paths; it does not copy files:

```bash
wanger-academy visual asset add <project-uuid> "Bridge still" --type image --local-path ./assets/bridge.png --rights-status cleared --rights-holder "Studio" --notes "Permission documented"
wanger-academy visual asset add <project-uuid> "Narration recording" --type audio --local-path ./audio/narration.wav --rights-status cleared --rights-holder "Narrator" --notes "Recording permission documented"
wanger-academy visual scene attach-asset <scene-uuid> <bridge-image-asset-uuid> --role primary
```

A scene must have exactly one `primary` image, diagram, video, or pre-rendered animation asset.
The audio asset is passed separately to the render planner.

## CLI

Create a plan without modifying media or rendering a video:

```bash
wanger-academy render plan <storyboard-uuid> <narration-track-uuid> <audio-asset-uuid> --output ./exports/bridge.mp4
```

The default manifest path is `./exports/bridge.render.json`. Use
`--manifest` to choose another new path. Resolution and frame rate can be
changed within the supported bounds:

```bash
wanger-academy render plan <storyboard-uuid> <narration-track-uuid> <audio-asset-uuid> --output ./exports/bridge.mp4 --width 1920 --height 1080 --fps 30
```

Execute a saved and verified manifest using a locally installed FFmpeg:

```bash
wanger-academy render run ./exports/bridge.render.json --ffmpeg ffmpeg --threads 2 --timeout-seconds 3600
```

The output and manifest are never overwritten. The output directory must
already exist. The process uses an argument list (never a shell), disables
interactive input, applies a timeout and thread cap, and renders to a unique
temporary MP4 in the output directory. A successful render is published with
an atomic no-replace hard link, so a concurrently created destination is never
overwritten. Partial temporary output is removed on failure. A temporary SRT
input is removed after the process ends. The output directory must support
same-volume hard links; unsupported filesystems fail safely.

## Supported media and limits

- Scene visuals: existing local still images, diagrams, video clips, and pre-rendered animations.
- Audio: one existing local narration recording. Longer recordings are
  trimmed to the declared timeline; shorter recordings are padded with
  silence at the end. No speech time-stretching or waveform synchronization
  is performed.
- Subtitles: SRT generated from the approved narration track and muxed as an
  MP4 subtitle stream.
- Output: MP4, H.264 video, AAC audio, yuv420p.
- Resolution: even dimensions, at least 640x360, with each dimension capped at
  3840 pixels.
- Frame rate: 1–60 fps.
- Maximum individual media input: 2 GiB.
- Maximum combined scene and narration media: 8 GiB.
- Maximum narration duration: two hours.
- Runtime controls: 1–16 FFmpeg threads and a 1–86,400 second timeout.

Every source asset must have human-cleared rights. If a license is recorded,
attribution text is required. Local files must exist, be non-empty, and match
any previously registered SHA-256. Remote source URIs are metadata only and
are never downloaded or fetched by this phase.

## Failure behavior

Planning fails before rendering when the source script or narration is no
longer approved, the narration belongs to a different project/document/language,
a cue is estimated, cue timing is invalid or non-contiguous, storyboard section
coverage is incomplete, a scene has zero or multiple primary assets, an asset
has unsupported type or uncleared rights, an attribution is missing, a local
file is absent, a file is too large, or its hash does not match.

Execution fails closed when the manifest digest/schema is invalid, an input
changes after planning, FFmpeg is unavailable, the timeout expires, FFmpeg
returns a non-zero status, or no non-empty MP4 is produced. Existing output
files are never replaced.

## Deliberate non-goals

This first rendering adapter does not generate images or animation, interpret
animation briefs, create motion graphics or transitions, synthesize or transcribe
speech, perform waveform analysis, generate music or sound effects,
download remote assets, perform automatic copyright/license interpretation,
publish to YouTube, or provide a graphical editor. It does not claim
bit-identical output across different FFmpeg/codec builds. Those capabilities
need separate designs and explicit approval.

FFmpeg is an optional system executable, not a Python runtime dependency. The
core application and manifest tests remain usable without FFmpeg installed.

## Managed and encrypted media

Relative asset paths are resolved against the managed file root when the file
exists there. If `WANGER_FILE_ENCRYPTION_KEY` is set, managed inputs are
decrypted, checked against the manifest's plaintext SHA-256, and written to a
private temporary directory that is deleted when rendering ends. Media stored
before encryption was enabled remains usable. Run the CLI and worker with the
same `--database`, `WANGER_FILE_STORAGE_ROOT`, and `WANGER_FILE_ENCRYPTION_KEY`
values as the web application.

The rendered MP4 itself is not encrypted, and decrypted inputs exist on disk
while FFmpeg runs. Keep the storage root and the system temporary directory on
an encrypted volume when that matters.

A render that is still queued can be cancelled from the web workspace. A running
FFmpeg process is not interrupted.
