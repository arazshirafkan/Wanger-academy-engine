"""Use cases for immutable narration snapshots and subtitle preparation."""

from uuid import UUID

from wanger_academy_engine.narration_models import (
    NarrationStatus,
    PronunciationNotation,
)
from wanger_academy_engine.narration_repositories import NarrationRepository


class NarrationService:
    def __init__(self, repository: NarrationRepository) -> None:
        self._repository = repository

    def create_track(self, revision_id: UUID, *, words_per_minute: int = 130):
        return self._repository.create_track(
            revision_id, words_per_minute=words_per_minute
        )

    def get_track(self, track_id: UUID):
        return self._repository.get_track(track_id)

    def list_tracks(self, project_id: UUID):
        return self._repository.list_tracks(project_id)

    def list_segments(self, track_id: UUID):
        return self._repository.list_segments(track_id)

    def set_timing(
        self,
        segment_id: UUID,
        start_ms: int,
        end_ms: int,
        *,
        note: str | None = None,
        timing_source: str = "manual",
    ):
        return self._repository.set_timing(
            segment_id,
            start_ms,
            end_ms,
            note=note,
            timing_source=timing_source,
        )

    def readiness(self, track_id: UUID):
        return self._repository.readiness(track_id)

    def set_status(
        self, track_id: UUID, status: NarrationStatus, *, note: str | None = None
    ):
        return self._repository.set_status(track_id, status, note=note)

    def add_pronunciation(
        self,
        project_id: UUID,
        language: str,
        term: str,
        pronunciation: str,
        *,
        notation: PronunciationNotation = PronunciationNotation.IPA,
        notes: str | None = None,
    ):
        return self._repository.add_pronunciation(
            project_id,
            language,
            term,
            pronunciation,
            notation=notation,
            notes=notes,
        )

    def update_pronunciation(
        self,
        entry_id: UUID,
        pronunciation: str,
        *,
        notation: PronunciationNotation | None = None,
        notes: str | None = None,
    ):
        return self._repository.update_pronunciation(
            entry_id, pronunciation, notation=notation, notes=notes
        )

    def review_pronunciation(self, entry_id: UUID, *, note: str):
        return self._repository.review_pronunciation(entry_id, note=note)

    def list_track_pronunciations(self, track_id: UUID):
        return self._repository.list_track_pronunciations(track_id)

    def review_track_pronunciation(
        self, track_id: UUID, entry_id: UUID, *, note: str
    ) -> None:
        self._repository.review_track_pronunciation(track_id, entry_id, note=note)

    def list_pronunciations(self, project_id: UUID, *, language: str | None = None):
        return self._repository.list_pronunciations(project_id, language=language)

    def pronunciation_hints(self, track_id: UUID):
        return self._repository.pronunciation_hints(track_id)

    def export_subtitles(self, track_id: UUID, *, subtitle_format: str) -> str:
        return self._repository.export_subtitles(
            track_id, subtitle_format=subtitle_format
        )

    def history(self, track_id: UUID):
        return self._repository.history(track_id)

    def record_audio_event(self, track_id: UUID, *, event_type: str, note: str):
        return self._repository.record_audio_event(
            track_id, event_type=event_type, note=note
        )
