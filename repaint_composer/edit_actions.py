"""Mask, alignment and non-destructive editing actions."""

from PySide6.QtWidgets import QInputDialog, QMessageBox

from .metadata import Region, regions_from_seconds


class EditActions:
    """Expose safe editing operations on the selected project generation."""

    def selected_track(self):
        """Return the active generation or show an actionable message."""
        if not self.require_project():
            return None
        index = self.track_box.currentIndex()
        if index < 0 or index >= len(self.project.tracks):
            QMessageBox.information(self, "Track", "Select a generation track.")
            return None
        return self.project.tracks[index]

    def track_editable(self, track):
        """Prevent changing masks or timing while that track has accepted edits."""
        if any(x.track_id == track.id for x in self.project.edits):
            QMessageBox.warning(self, "Track in use", "First remove the accepted edits from this track.")
            return False
        return True

    def rename_track(self):
        """Change the display name of the active generation."""
        track = self.selected_track()
        if track:
            name, ok = QInputDialog.getText(self, "Name", "Track name:", text=track.name)
            if ok and name.strip():
                track.name = name.strip()
                self.dirty = True
                self.refresh_controls()
                self.timeline.update()

    def remove_generation(self):
        """Remove the active generation if no accepted edit references it."""
        track = self.selected_track()
        if track:
            try:
                self.project.remove_track(track.id)
                self.dirty = True
                self.selection = None
                self.timeline.selected = None
                self.timeline.set_project(self.project)
                self.refresh_controls()
            except ValueError as exc:
                QMessageBox.warning(self, "Cannot remove", str(exc))

    def edit_masks(self):
        """Replace selected track's masks from a newline-separated seconds list."""
        track = self.selected_track()
        if not track or not self.track_editable(track):
            return
        text = "\n".join(f"{r.start / track.audio.rate:.6f}, {r.end / track.audio.rate:.6f}"
                         for r in track.regions)
        value, ok = QInputDialog.getMultiLineText(self, "Repaint intervals",
                                                  "One interval per line: start, end (seconds)", text)
        if not ok:
            return
        try:
            pairs = [line.replace(";", ",").split(",") for line in value.splitlines() if line.strip()]
            track.regions = regions_from_seconds(pairs, track.audio.rate, len(track.audio.samples))
            self.project.invalidate_history_for(track.id)
            self.dirty = True
            track.cached_offset = None
            self.selection = None
            self.timeline.selected = None
            self.refresh_controls()
            self.timeline.update()
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid masks", str(exc))

    def copy_masks(self):
        """Apply the active track's masks to all other unused compatible tracks."""
        track = self.selected_track()
        if not track or not track.regions:
            QMessageBox.information(self, "Masks", "The selected track has no masks.")
            return
        others = [t for t in self.project.tracks if t.id != track.id]
        if any(any(e.track_id == t.id for e in self.project.edits) for t in others):
            QMessageBox.warning(self, "Masks", "Remove accepted edits from the other tracks.")
            return
        if any(track.regions[-1].end > len(t.audio.samples) for t in others):
            QMessageBox.warning(self, "Masks", "The masks do not fit within one of the generations.")
            return
        for other in others:
            self.project.invalidate_history_for(other.id)
            other.regions = track.regions
            other.cached_offset = None
        self.dirty = True
        self.timeline.update()
        self.statusBar().showMessage("Masks applied to the other tracks", 5000)

    def set_anchor(self):
        """Set an optional mask-free alignment anchor in generation seconds."""
        track = self.selected_track()
        if not track or not self.track_editable(track):
            return
        text, ok = QInputDialog.getText(self, "Anchor", "Start, end in seconds; leave empty for automatic selection:")
        if not ok:
            return
        try:
            if text.strip():
                values = [float(x.strip()) for x in text.split(",")]
                if len(values) != 2:
                    raise ValueError("Enter two numbers separated by a comma.")
                track.anchor = regions_from_seconds([values], track.audio.rate, len(track.audio.samples))[0]
            else:
                track.anchor = None
            self.project.invalidate_history_for(track.id)
            self.dirty = True
            track.cached_offset = None
            self.statusBar().showMessage("Anchor updated", 5000)
        except ValueError as exc:
            QMessageBox.warning(self, "Anchor", str(exc))

    def update_offset(self, seconds):
        """Update active generation's approximate timeline offset."""
        if not self.project or self.track_box.currentIndex() < 0:
            return
        track = self.project.tracks[self.track_box.currentIndex()]
        if any(x.track_id == track.id for x in self.project.edits):
            self.offset_spin.blockSignals(True)
            self.offset_spin.setValue(track.approximate / track.audio.rate)
            self.offset_spin.blockSignals(False)
            return
        self.project.invalidate_history_for(track.id)
        self.dirty = True
        track.approximate = round(seconds * track.audio.rate)
        track.cached_offset = None
        self.timeline.refresh_geometry()

    def accept_selected(self):
        """Validate and accept the clicked repaint off the UI thread."""
        if not self.project or not self.selection:
            QMessageBox.information(self, "Repaint", "First select a region on a track.")
            return
        track_id, index = self.selection
        def complete(edit):
            self.dirty = True
            self.timeline.conflict = None
            self.timeline.conflict_edit = None
            self.refresh_master_async()
            self.refresh_controls()
            self.statusBar().showMessage(f"Accepted: {edit.start}–{edit.end} samples", 8000)
        self.background(lambda: self.project.accept(track_id, index), complete, "Checking and aligning…",
                        conflict=self.selection)

    def delete_accepted(self):
        """Remove the accepted edit selected in the master-edit list."""
        if not self.project or self.edits_box.currentIndex() < 0:
            return
        self.project.delete_edit(self.project.edits[self.edits_box.currentIndex()])
        self.dirty = True
        self.refresh_master_async()
        self.refresh_controls()

    def history(self, redo=False):
        """Undo or redo a complete accepted-edit state change."""
        if self.project:
            self.project.redo() if redo else self.project.undo()
            self.dirty = True
            self.refresh_master_async()
            self.refresh_controls()

    def reset_master(self):
        """Clear all accepted edits only after explicit confirmation."""
        if self.project and self.project.edits and QMessageBox.question(
                self, "Reset to original", "Remove all accepted repaints?") == QMessageBox.Yes:
            self.project.clear_edits()
            self.dirty = True
            self.refresh_master_async()
            self.refresh_controls()
