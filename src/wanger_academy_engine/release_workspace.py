"""Project-scoped YouTube release packages inside managed storage.

Packaging stays offline: this module selects verified render outputs, builds
review packages through the existing packager, and reports local upload state.
It never contacts YouTube; uploads remain an explicit, approval-gated CLI action.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from wanger_academy_engine.backup import managed_tail
from wanger_academy_engine.infrastructure import FileStore
from wanger_academy_engine.visual_models import RightsStatus, VisualAsset
from wanger_academy_engine.youtube_packaging import (
    MAX_RENDER_MANIFEST_BYTES,
    ReleasePackageError,
    build_release_package,
)
from wanger_academy_engine.youtube_publishing import (
    PublishingError,
    UploadStateStore,
    verify_release_package,
)


class ReleaseWorkspace:
    """Build and inspect one project's release packages."""

    def __init__(self, files: FileStore, state_database: str | Path):
        self.files = files
        self.state_database = Path(state_database)

    def _project_directory(self, project_id: UUID, name: str) -> Path:
        return self.files._safe_path(Path("projects") / str(project_id) / name)

    def _output(self, manifest: dict[str, Any]) -> Path:
        """Locate the video even after the installation moved or was restored."""
        recorded = manifest["output_path"]
        tail = managed_tail(recorded)
        return self.files.root / tail if tail else Path(recorded)

    def _manifests(self, project_id: UUID) -> list[tuple[Path, dict[str, Any]]]:
        directory = self.files._safe_path(".render-manifests")
        renders = self._project_directory(project_id, "renders")
        found = []
        for path in sorted(directory.glob("*.json")) if directory.is_dir() else []:
            if path.is_symlink() or path.stat().st_size > MAX_RENDER_MANIFEST_BYTES:
                continue
            try:
                manifest = json.loads(path.read_text(encoding="utf-8"))
                output = self._output(manifest)
                belongs = manifest["project_id"] == str(project_id)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if belongs and output.is_relative_to(renders) and output.is_file():
                found.append((path, manifest))
        return found

    def candidates(self, project_id: UUID) -> list[dict[str, Any]]:
        """List render manifests whose finished video exists for this project."""
        return [
            {
                "id": path.stem,
                "video_path": self._output(manifest)
                .relative_to(self.files.root)
                .as_posix(),
                "language": manifest.get("language"),
                "duration_ms": manifest.get("duration_ms"),
            }
            for path, manifest in self._manifests(project_id)
        ]

    def create(
        self,
        project_id: UUID,
        manifest_id: UUID,
        metadata: dict[str, Any],
        *,
        thumbnail: VisualAsset | None = None,
    ) -> dict[str, Any]:
        """Package a finished render with its own subtitles for human review."""
        selected = next(
            (
                item
                for item in self._manifests(project_id)
                if item[0].stem == str(manifest_id)
            ),
            None,
        )
        if selected is None:
            raise LookupError("finished render was not found in this project")
        manifest_path, manifest = selected
        subtitles = manifest.get("subtitles")
        content = subtitles.get("content") if isinstance(subtitles, dict) else None
        if not isinstance(content, str):
            raise ReleasePackageError("render manifest has no subtitle payload")
        releases = self._project_directory(project_id, "releases")
        releases.mkdir(parents=True, exist_ok=True)
        release_id = uuid4()
        with tempfile.TemporaryDirectory(prefix="wanger-release-input-") as name:
            directory = Path(name).resolve()
            subtitle_path = directory / "subtitles.srt"
            subtitle_path.write_text(content, encoding="utf-8", newline="\n")
            build_release_package(
                manifest_path,
                self._output(manifest),
                metadata,
                releases / str(release_id),
                thumbnail_path=(
                    self._thumbnail(project_id, thumbnail, directory)
                    if thumbnail is not None
                    else None
                ),
                subtitle_path=subtitle_path,
            )
        return self.get(project_id, release_id)

    def _thumbnail(self, project_id: UUID, asset: VisualAsset, directory: Path) -> Path:
        if asset.project_id != project_id or not asset.local_path:
            raise LookupError("thumbnail image was not found in this project")
        if asset.rights_status is not RightsStatus.CLEARED:
            raise ReleasePackageError(
                "thumbnail does not have human-cleared usage rights"
            )
        source = self.files.resolve_media_path(asset.local_path)
        content = self.files.read_protected(source)
        if content is None:
            return source
        plaintext = directory / ("thumbnail" + source.suffix)
        plaintext.write_bytes(content)
        return plaintext

    def _package(self, project_id: UUID, release_id: UUID) -> Path:
        package = self._project_directory(project_id, "releases") / str(release_id)
        if package.is_symlink() or not package.is_dir():
            raise LookupError("release package was not found in this project")
        return package

    def list(self, project_id: UUID) -> list[dict[str, Any]]:
        """List packages without hashing their video files."""
        releases = self._project_directory(project_id, "releases")
        items = []
        for path in releases.iterdir() if releases.is_dir() else []:
            try:
                release_id = UUID(path.name)
                package = self._package(project_id, release_id)
                release = json.loads(
                    (package / "release.json").read_text(encoding="utf-8")
                )
                items.append(
                    {
                        "id": str(release_id),
                        "title": release["metadata"]["title"],
                        "language": release["metadata"]["language"],
                        "files": sorted(release["files"]),
                        "created_at": package.stat().st_mtime,
                    }
                )
            except (OSError, ValueError, KeyError, TypeError, LookupError):
                continue
        return sorted(items, key=lambda item: item["created_at"], reverse=True)

    def get(self, project_id: UUID, release_id: UUID) -> dict[str, Any]:
        """Verify every packaged file and report the locally known upload state."""
        package = self._package(project_id, release_id)
        findings = []
        release: dict[str, Any] = {}
        digest = None
        try:
            release, digest = verify_release_package(package)
        except PublishingError as exc:
            findings.append(str(exc))
        state = None
        if digest is not None and self.state_database.is_file():
            state = UploadStateStore(self.state_database).get(digest)
        return {
            "id": str(release_id),
            "package_path": str(package),
            "state_database": str(self.state_database.absolute()),
            "verified": not findings,
            "findings": findings,
            "release_sha256": digest,
            "metadata": release.get("metadata"),
            "provenance": release.get("provenance"),
            "files": release.get("files", {}),
            "upload": {
                "status": state.status if state else "not_started",
                "video_id": state.video_id if state else None,
                "visibility": state.visibility if state else None,
                "scheduled_at": state.scheduled_at if state else None,
            },
        }
