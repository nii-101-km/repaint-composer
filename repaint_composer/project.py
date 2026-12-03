"""Non-destructive project state and atomic repaint acceptance."""

from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import numpy as np

from .alignment import align_region
from .audio import Audio, check_compatible, file_hash, load_audio
from .boundaries import safe_boundaries
from .metadata import Region


class ConflictError(ValueError):
    """Report the previously accepted edit that blocks a new one."""

    def __init__(self, message, edit):
        """Store an actionable conflict description and its edit."""
        super().__init__(message)
        self.edit = edit


@dataclass
class Track:
    """One generation, its masks and alignment settings."""

    id: str
    name: str
    audio: Audio
    regions: tuple[Region, ...]
    approximate: int = 0
    cached_offset: int | None = None
    anchor: Region | None = None
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Edit:
    """One accepted, verified half-open replacement on the ORIGINAL timeline."""

    track_id: str
    region_index: int
    start: int
    end: int
    offset: int
    checks: dict = field(default_factory=dict)


class Project:
    """Manage source tracks, accepted edits and undoable, non-destructive state."""

    def __init__(self, original: Audio):
        """Create a project with an immutable original and empty history."""
        self.original = original
        self.tracks: list[Track] = []
        self.edits: list[Edit] = []
        self.undo_stack: list[list[Edit]] = []
        self.redo_stack: list[list[Edit]] = []
        self.context_seconds = 2.0
        self.scan_source_path = original.path
        self.scan_source_sha256 = original.sha256
        self.scan_offset = 0
        self.scan_ignored: set[str] = set()

    def track(self, track_id: str) -> Track:
        """Look up a generation by its stable identifier."""
        return next(item for item in self.tracks if item.id == track_id)

    def add_track(self, path: str | Path, regions: tuple[Region, ...] = (),
                  metadata: dict | None = None) -> Track:
        """Load a compatible WAV generation without modifying its source file."""
        audio = load_audio(path)
        check_compatible(self.original, audio)
        track = Track(uuid4().hex, audio.path.stem, audio, regions, metadata=metadata or {})
        self.tracks.append(track)
        self.scan_ignored.discard(audio.sha256)
        return track

    def remove_track(self, track_id: str) -> None:
        """Remove an unused track; refuse removal while an edit refers to it."""
        if any(edit.track_id == track_id for edit in self.edits):
            raise ValueError("First remove the accepted edits from this generation.")
        track = self.track(track_id)
        self.scan_ignored.add(track.audio.sha256)
        self.tracks.remove(track)
        self.undo_stack.clear()
        self.redo_stack.clear()

    def invalidate_history_for(self, track_id: str) -> bool:
        """Drop stale edit history when an unused track's timing or masks change."""
        states = self.undo_stack + self.redo_stack
        if any(edit.track_id == track_id for state in states for edit in state):
            self.undo_stack.clear()
            self.redo_stack.clear()
            return True
        return False

    def verify_sources(self) -> None:
        """Reject missing or changed input files before saving or rendering."""
        for audio in [self.original, *(item.audio for item in self.tracks)]:
            try:
                valid = file_hash(audio.path) == audio.sha256
            except OSError as exc:
                raise ValueError(f"Source file unavailable: {audio.path}") from exc
            if not valid:
                raise ValueError(f"Source file changed: {audio.path}")

    def prepare_edit(self, track_id: str, region_index: int,
                     allow_conflicts: bool = False) -> Edit:
        """Compute a proposed edit without mutating project or history."""
        track = self.track(track_id)
        if type(region_index) is not int or not 0 <= region_index < len(track.regions):
            raise ValueError("Repaint region not found.")
        region = track.regions[region_index]
        offset = align_region(self.original.samples, track.audio.samples, self.original.rate,
                              track.regions, region,
                              track.cached_offset if track.cached_offset is not None else track.approximate,
                              track.anchor)
        start, end = safe_boundaries(self.original.samples, track.audio.samples, self.original.rate,
                                     track.regions, region, offset)
        conflicts = [edit for edit in self.edits if start < edit.end and end > edit.start]
        if conflicts and not allow_conflicts:
            item = conflicts[0]
            raise ConflictError(f"Conflict with accepted region {item.region_index + 1} of track "
                                f"{self.track(item.track_id).name}.", item)
        checks = {"alignment": "two_consistent_anchors_ncc_at_least_0.98_without_warnings",
                  "exact_identity_frames_each_side": max(2, round(.02 * self.original.rate)),
                  "channels_checked": self.original.samples.shape[1], "overlap": "none"}
        return Edit(track_id, region_index, start, end, offset, checks)

    def accept(self, track_id: str, region_index: int) -> Edit:
        """Atomically replace every edit overlapping a validated new repaint."""
        self.verify_sources()
        edit = self.prepare_edit(track_id, region_index, allow_conflicts=True)
        retained = [item for item in self.edits
                    if not (edit.start < item.end and edit.end > item.start)]
        self._commit(retained + [edit])
        self.track(track_id).cached_offset = edit.offset
        return edit

    def _commit(self, edits: list[Edit]) -> None:
        """Commit an edit list as a single undoable state transition."""
        self.undo_stack.append(self.edits.copy())
        self.edits = edits
        self.redo_stack.clear()

    def delete_edit(self, edit: Edit) -> None:
        """Remove an accepted repaint and restore the original in its place."""
        if edit not in self.edits:
            raise ValueError("Accepted edit not found.")
        self._commit([item for item in self.edits if item != edit])

    def clear_edits(self) -> None:
        """Remove all edits as one undoable operation."""
        if self.edits:
            self._commit([])

    def undo(self) -> None:
        """Restore the previous accepted-edit state if available."""
        if self.undo_stack:
            self.redo_stack.append(self.edits.copy())
            self.edits = self.undo_stack.pop()

    def redo(self) -> None:
        """Restore the next accepted-edit state if available."""
        if self.redo_stack:
            self.undo_stack.append(self.edits.copy())
            self.edits = self.redo_stack.pop()

    def master(self) -> np.ndarray:
        """Build the deterministic master from the original and accepted edits."""
        output = self.original.samples.copy()
        for edit in self.edits:
            track = self.track(edit.track_id)
            output[edit.start:edit.end] = track.audio.samples[edit.start - edit.offset:edit.end - edit.offset]
        return output
