## Version 1.0: hardening, acceptance, and release

**Implementation status: release candidate \`1.0.0rc1\` is merged to \`main\` via PR #71 (2026-12-26). It is not a published release: no \`v1.0.0\` tag or GitHub Release exists.**

The implementation work for the 1.0 release candidate is on \`main\`: security hardening, full backup/restore, installation repair and diagnostics, video/audio quality, email and operations integrations, concurrency fixes, bilingual guides, and release documentation. The internal security review records the issues fixed, areas reviewed, accepted risks, and work required before exposing a public service. It is not an independent penetration test or certification.

### Automated acceptance

The CI run for main commit \`7df8e8ef7b8f3dbc3153c96639e8647f75cd4750\` completed its quality matrix (Ubuntu/Windows, Python 3.11/3.14), real-media web integration, browser workflow, Windows installation/backup-restore workflow, and package/dependency-audit jobs successfully. The macOS installation job was cancelled, so that run is not an all-green release gate. A targeted rerun has been requested; its result must be checked before release. See [GitHub Actions](https://github.com/arazshirafkan/Wanger-academy-engine/actions).

The package job's \`pip-audit\` reported no known vulnerabilities in the audited installed dependencies. The unpublished local project itself was skipped by pip-audit because it is not available on PyPI; this is a dependency audit, not a source-code security proof.

### Owner-only acceptance still required

These checks require the owner's physical devices, accounts, credentials, and direct review. CI simulations cannot honestly mark them complete:

- Install and run the candidate on a home Windows 10/11 computer, then create a complete project video.
- Watch the entire rendered video and listen to the complete Persian narration; inspect pronunciation, RTL text, font rendering, synchronization, sound level, and visual defects.
- Create a full backup on the primary computer, verify it, restore it on a second computer, and open the restored project and media.
- Connect the owner's YouTube OAuth application and upload one private test video. Verify the resulting video in YouTube Studio; do not make it public.
- Configure one chosen AI provider with the owner's own key, run the connection test, generate a short sample, and review the result and usage accounting.

The step-by-step evidence and sign-off fields are in the [release checklist](release/checklist.md). Until these are complete, the product remains a release candidate.

### Release procedure

1. Resolve the macOS CI rerun and require every automated job to pass on the final release commit.
2. Complete and record all owner-only acceptance checks.
3. Review the known limitations and internal security review; arrange an independent penetration test before operating a public multi-user service.
4. Only after explicit owner approval, change the package version to \`1.0.0\`, update the changelog and release notes, and merge with green CI.
5. Download the \`release-files\` artifact from that exact commit, verify \`SHA256SUMS\`, and install it on a clean computer.
6. Only with separate explicit owner approval, create and push tag \`v1.0.0\` and publish the GitHub Release.

### Planned after 1.0

- Keyframed animation, masks, green screen, multi-camera and shared editing.
- PostgreSQL, object storage, and render workers on other computers ([scaling design](architecture/scaling-design.md)).
- Payments, only after an explicit owner decision.
