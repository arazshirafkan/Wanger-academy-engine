# Release checklist

This checklist distinguishes automated evidence from owner-only acceptance. A green CI run does not prove a live third-party connection or a successful review on the owner's hardware.

## Automated acceptance: required on the exact release commit

- [ ] Quality matrix: Ubuntu and Windows, Python 3.11 and 3.14 (Ruff and full pytest suite).
- [ ] Web integration: full test suite with real FFmpeg and eSpeak NG. The standard CI job does not install the optional OCR extra or Tesseract; if OCR is enabled in the target installation, separately verify image and scanned-PDF OCR with the configured language data.
- [ ] Browser workflow: bootstrap a new account, produce a video, exercise the editor, upgrade an older installation, and record performance.
- [ ] Windows installation: run `start-windows.bat` from a Persian path containing spaces; verify first install, idempotent second start, repair, strict doctor, browser video, backup verification, and restore into a clean folder.
- [ ] macOS installation: run `start.sh --check`, strict doctor, and the focused video/backup/installation/web integration tests on `macos-latest`.
- [ ] Package: dependency vulnerability audit, wheel/source/ZIP build, SHA256 inventory, install from the downloadable package, and start the installed wheel outside the source tree.
- [ ] Review all job logs and confirm no required job is cancelled, skipped unexpectedly, or merely queued.
- [ ] Save the CI run URL and exact commit SHA for the exact release commit here: `[CI run URL]` / `[release commit SHA]`. The current PR-branch validation is recorded below and does not replace release-commit validation.

## Current PR-branch validation (not release sign-off)

- Workflow: [PR #72 CI run](https://github.com/arazshirafkan/Wanger-academy-engine/actions/runs/52471427137)
- Commit: `9c8b4010cdd40695a4412d627eda0f07be9c947e`
- Result: all 9 required jobs passed, including macOS installation, Windows installation, browser workflow, web integration, package, and the four OS/Python quality combinations.
- Any subsequent commit must receive a fresh complete CI run. The release commit must be validated independently before publication.

## Owner acceptance: required before calling the product stable

These steps need the owner's actual computer, second computer, OAuth app, and provider credentials. Do not mark them complete based on CI simulations.

### Home Windows 10/11 installation and full video

- [ ] On the intended Windows 10/11 computer, install the candidate using the published setup instructions.
- [ ] Run `start-windows.bat --check` and `python -m wanger_academy_engine doctor --strict`; save the diagnostic output.
- [ ] Create a fresh project, complete the workflow, render an MP4, and confirm the file plays outside the application.
- [ ] Record Windows edition/build, CPU/RAM, Python version, app commit/version, FFmpeg and eSpeak NG versions, and any errors.

### Full Persian narration and video review

- [ ] Listen to the entire rendered Persian narration, not a short excerpt.
- [ ] Watch the entire rendered video and inspect Persian RTL text, Vazirmatn glyphs, punctuation, numbers, scene timing, narration synchronization, transitions, image quality, and audio level.
- [ ] Record timestamps for defects and attach the project/render identifier. A browser preview is not a substitute for reviewing the finished FFmpeg output.

### Real backup and second-computer restore

- [ ] Create a full backup using the documented full-backup command or browser action.
- [ ] Run the backup verification command and retain its output and archive checksum.
- [ ] Transfer the archive to a separate computer and restore it into a clean destination, not over the only copy of the original data.
- [ ] Open the restored workspace, projects, documents, media, timeline, narration, and generated video; record any missing external files or secrets.
- [ ] Keep the original backup and source installation until restore verification is complete.

### Private YouTube upload

- [ ] Configure the owner's own Google OAuth app and YouTube credentials locally; never place secrets in an issue, PR, log, or this checklist.
- [ ] Run the connection test and confirm the intended channel identity.
- [ ] Upload one short test video with visibility explicitly set to **Private**.
- [ ] Verify the video in YouTube Studio, inspect title/description/subtitles/thumbnail, and confirm no duplicate upload was created.
- [ ] Record the private video URL and date in a private owner-controlled record, not in this public repository.

### Live AI provider

- [ ] Choose one provider and configure its API key using the application's encrypted credential flow.
- [ ] Run the provider connection/health test.
- [ ] Generate a short Persian sample and review relevance, language quality, factual caution, latency, error handling, and usage accounting.
- [ ] Confirm the key is not returned by the API or written to logs. Never commit the key or sample containing private information.

## Security and documentation sign-off

- [ ] Read `docs/release/1.0-security-review.md` and `docs/guide/known-limitations.md` plus the Persian equivalent.
- [ ] Confirm the accepted risks are acceptable for the intended **local, single-installation** use.
- [ ] Before operating a public multi-user service, arrange an independent penetration test, restricted FFmpeg execution, outgoing firewall controls, malware scanning, and an incident/update owner.
- [ ] Confirm English and Persian user, deployment, backup, security, AI/provider, platform, and limitation guides describe the same actual behavior.

## Publish 1.0 (owner approval required)

1. Complete every required item above and retain the evidence privately.
2. Set the version to `1.0.0` in `pyproject.toml` and `src/wanger_academy_engine/__init__.py`; date the changelog and release notes.
3. Merge only with every required CI job green on the release commit.
4. Download the `release-files` artifact from the package job on that exact commit. It contains the wheel, source archive, user ZIP, and `SHA256SUMS`.
5. Install the downloaded package on a clean computer and verify the checksums.
6. Only with the owner's separate explicit approval, create and push the annotated `v1.0.0` tag and publish the GitHub Release.

To withdraw a release, mark it as a pre-release and publish a corrected version. Never move a tag.
