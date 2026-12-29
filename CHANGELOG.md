# Changelog

## 1.0.0rc1 (release candidate, not published)

### Added

- Full backups with media, checked after creation, optionally encrypted, on a schedule, and restored
  from the browser or the terminal. Interrupted restores finish or are discarded; replaced data is
  kept.
- Start scripts that check, repair, and update the installation and say exactly what is missing;
  \`wanger-academy doctor\`; automatic choice of a free port.
- Outgoing email through your own mail server: invitations, address confirmation, recovery, notices.
- Optional malware scanning, readiness and metrics addresses, structured logs, diagnostic report.
- Vazirmatn font for Persian text in videos; loudness levelling; a check of every finished video.
- A setup code for new public servers.
- Persian and English guides for backup, security, AI and voices, deployment, platforms, and limits.
- Automated checks include real Windows/macOS installation workflows, upgrade from the previous
  version, editor workflow, package build, dependency audit, and performance measurement. The
  recorded macOS job was cancelled and is being retried; see the release checklist for the gate.

### Fixed

- Narration from storyboards was 6 dB too quiet; colours shifted slightly between stills and video.
- “Database is locked” when several people saved at the same time.
- Buttons became active before the page was refreshed, so a slow computer could act on old data.
- Database files stayed open after a request; on Windows this blocked moving or restoring them.
- Editor shortcuts did not work with a Persian keyboard; a failed save was not tried again.
- A cut connection could be accepted as a complete narration or answer.
- A reinstall did not repair damaged package files.
- Unfinished uploads and videos were never removed.
- English labels in the Persian interface; workflow templates no longer require writing JSON.
- The security problems listed in \`docs/release/1.0-security-review.md\`.

### Changed

- Minimum versions: pypdf 7.2, Pillow 13 (optional), cryptography 50.
- Large files are streamed when uploaded and downloaded.
- Schema version is unchanged (22). Companion databases gain columns and tables automatically.

## Before 1.0

Version 0.1.0 was never published as a release. Its phases are described in \`docs/ROADMAP.md\`.
