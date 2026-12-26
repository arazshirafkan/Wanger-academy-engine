# Release checklist

## Automated, must be green on the release commit

- [ ] Quality: Ubuntu and Windows, Python 3.11 and 3.14 (Ruff and all tests)
- [ ] Web integration: every test with real FFmpeg, eSpeak NG, and Tesseract
- [ ] Browser workflow: account to finished video, editor workflow, upgrade, performance
- [ ] Windows installation: `start-windows.bat` in a Persian folder with spaces, repair, video, restore
- [ ] macOS installation
- [ ] Package: dependency audit, build, start from the installed wheel

## By the owner, before the word “stable”

- [ ] Start and make one video on a home Windows 10 or 11 computer
- [ ] Listen to a full Persian narration and watch the whole video
- [ ] Restore a real backup on a second computer
- [ ] One private YouTube upload with the owner's Google app
- [ ] One “Test connection” and one short text with the chosen AI provider

## Release

1. Set the version to `1.0.0` in `pyproject.toml` and `src/wanger_academy_engine/__init__.py`, date the
   changelog, and merge with green checks.
2. Take the `release-files` artifact of the **package** job on that commit. It holds the wheel, the
   source archive, the ZIP for users, and `SHA256SUMS`. The job publishes nothing.
3. Only with the owner's explicit approval, create the tag and release:

   ```bash
   git tag -a v1.0.0 -m "Wanger Academy Engine 1.0.0" COMMIT
   git push origin v1.0.0
   gh release create v1.0.0 --notes-file docs/release/1.0-release-notes.md FILES…
   ```

4. Download the published files, compare `SHA256SUMS`, and install them on a clean computer.

To withdraw a release, mark it as a pre-release and publish a corrected version. Never move a tag.
