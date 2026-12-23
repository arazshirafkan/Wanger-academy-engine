# Audio and Narration

## Purpose

Phase 7 prepares approved script revisions for human narration and subtitle
production. A narration track is created from one immutable script revision;
later edits to the working document cannot silently change the track.

## Narration snapshots

- A track can only be created from a revision belonging to a currently approved
  script draft.
- The source revision must contain non-empty script sections.
- Paragraphs are split into ordered narration segments. Each segment preserves
  its exact source revision section identity, section key, title, and text.
- The project pronunciation dictionary for the same language is snapshotted
  when the track is created. Later dictionary edits do not rewrite old tracks.
- A revision can have only one narration track. A changed script must be saved
  as a new immutable revision before creating a new track.
- Track lifecycle is draft, in_review, and approved. Approved tracks cannot be
  retimed or otherwise changed through the narration commands.

## Pronunciation dictionary

Entries are scoped to a project and language (en or fa). A pronunciation
stores the term, pronunciation text, notation (ipa, respelling, or other),
optional notes, and review status. New entries start pending. Editing an entry
returns it to pending review and appends an audit event.

When a narration track is created, the current dictionary entries are copied
into an immutable pronunciation snapshot. If a snapshotted term appears in the
narration text and has not been reviewed, readiness reports a blocker. An
editor can review the exact pronunciation captured by a track; this records an
append-only narration event. Reviewed pronunciation hints are exposed to
optional speech-synthesis adapters.

Term detection is literal, Unicode-aware, case-insensitive phrase matching.
It does not infer phonetics, morphology, transliteration, or linguistic
equivalence. The editor remains responsible for entering and reviewing the
correct pronunciation.

## Timing and subtitles

Initial segment timing is estimated from whitespace-delimited word counts and
a configurable speaking rate (60–300 words per minute; default 130). Every
estimated cue is explicitly labelled as estimated. Editors can replace a cue's
start/end time in milliseconds. Readiness checks invalid and overlapping
ranges. Estimated timing remains a warning because it is not synchronized to
recorded speech.

SRT and WebVTT exports are deterministic and are available only after the
narration track is approved and has no readiness blockers. One subtitle cue is
emitted per narration paragraph. Text is preserved apart from whitespace
normalization performed when the track snapshot is created.

## Optional speech synthesis

The narration_providers module defines a small SpeechSynthesisProvider protocol
and request/result records. No provider implementation is bundled or invoked.
A future adapter must be explicitly configured, remain replaceable, disclose
real provider/model metadata, and use only a provider the project owner has
approved. The core engine does not require network access, credentials, paid
APIs, or an audio-generation dependency.

## CLI

~~~bash
# Create a revision only after the script draft is approved.
wanger-academy document revision create <script-document-uuid> --note "Approved narration source"

# Create a narration snapshot from that immutable revision.
wanger-academy narration track create <revision-uuid> --words-per-minute 130
wanger-academy narration track list <project-uuid>
wanger-academy narration track show <track-uuid>
wanger-academy narration track readiness <track-uuid>

# Create and review a project pronunciation entry before or after track creation.
wanger-academy narration pronunciation add <project-uuid> en "reinforced concrete" "/ˌriːɪnˈfɔːrst ˈkɑːnkriːt/" --notation ipa
wanger-academy narration pronunciation list <project-uuid> --language en
wanger-academy narration pronunciation track-list <track-uuid>
wanger-academy narration pronunciation review <entry-uuid> --note "Checked against the approved pronunciation guide."
wanger-academy narration pronunciation track-review <track-uuid> <entry-uuid> --note "Reviewed the captured pronunciation."

# Replace an estimated subtitle cue range after checking the audio.
wanger-academy narration timing set <segment-uuid> --start-ms 0 --end-ms 2500 --note "Timed against reviewed recording."

# Review and export subtitles.
wanger-academy narration track status <track-uuid> in_review
wanger-academy narration track status <track-uuid> approved
wanger-academy narration subtitle export <track-uuid> --format srt --output ./output/narration.srt
wanger-academy narration subtitle export <track-uuid> --format vtt --output ./output/narration.vtt
~~~

## Boundaries

This phase does not generate or store audio, clone voices, transcribe recordings,
synchronize subtitles against waveform data, split cues using speech recognition,
translate narration, or publish videos. It does not automatically decide how a
technical term should be pronounced. Timing is estimated until an editor enters
recording-based values. No paid service, external API, credential, or new
runtime dependency is required.


## Phase 16: generated speech

The narration domain remains provider-neutral. `SpeechSynthesisProvider`
defines the adapter contract; the default `EspeakNGProvider` invokes the local
open-source eSpeak NG executable and discovers installed voices for Persian
and English. No API key, network access, Python TTS extra, or hosted speech
service is required.

The web workspace exposes local voice discovery, full-track WAV synthesis,
playback, speed control, pitch presets, and per-segment regeneration. Segment
WAV files and the assembled track are stored through the configured managed
file store. The generated track is registered as a project audio asset so the
existing render-manifest workflow can consume it after rights review.

Each subtitle cue is aligned to the measured duration of its generated WAV
segment and recorded with the distinct `tts` provenance value. It is not
treated as human-reviewed timing: render planning continues to require manual
timing review. Schema v20 adds this provenance value through an in-place,
data-preserving migration from v19.

Operational boundaries:
- Install the eSpeak NG system executable and ensure it is available on PATH.
  Speech generation is fully offline and has no per-request API cost.
- eSpeak NG speech is more synthetic than current neural cloud voices; the
  provider contract allows a future local neural adapter without changing
  narration workflows.
- Generated audio assets start with pending usage rights. Review the voice
  package license and intended usage before clearing rights for rendering or
  publishing.
- When encrypted file storage is enabled, browser playback decrypts through
  the managed-file API. The existing FFmpeg renderer reads registered asset
  paths directly and does not yet decrypt encrypted media inputs; encrypted
  storage deployments must not assume generated assets are render-ready.
- The tone presets adjust pitch only. They do not claim emotion-aware acting.
- CI uses deterministic fake adapters and does not call external TTS services.
