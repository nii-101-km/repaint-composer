"""Playback and selection controls for the local timeline."""

from PySide6.QtWidgets import QInputDialog, QMessageBox


class TransportActions:
    """Coordinate the shared cursor and non-blocking audio transport."""

    def choose_region(self, track_id, index):
        """Select and immediately preview a repaint with configurable context."""
        self.selection = (track_id, index)
        for number, track in enumerate(self.project.tracks):
            if track.id == track_id:
                self.track_box.setCurrentIndex(number)
                break
        track = self.project.track(track_id)
        region = track.regions[index]
        offset = track.cached_offset if track.cached_offset is not None else track.approximate
        padding = round(self.context_spin.value() * track.audio.rate)
        self.timeline.position = max(0, region.start + offset - padding)
        self.preview_end = region.end + offset + padding
        self.current_source = "generation"
        self.refresh_controls()
        self.play_current()

    def choose_position(self, row, position):
        """Move the shared cursor and select the clicked lane's playback source."""
        self.pause_audio()
        self.timeline.position = position
        self.preview_end = None
        if row == 0:
            self.current_source = "original"
        elif row == 1:
            self.current_source = "master"
        elif row >= 2 and row - 2 < len(self.project.tracks):
            self.track_box.setCurrentIndex(row - 2)
            self.current_source = "generation"
        self.update_time()

    def switch_audio(self, source):
        """Switch playback source while preserving the current timeline position."""
        if not self.require_project():
            return
        if self.playback.stream is not None:
            self.timeline.position = self.playback.position()
        self.current_source = source
        self.play_current()

    def play_current(self):
        """Play the active source at the shared cursor without modifying audio."""
        if not self.require_project():
            return
        try:
            if self.current_source == "original":
                audio, offset = self.project.original.samples, 0
            elif self.current_source == "master":
                audio, offset = self.master_audio, 0
            else:
                track = self.selected_track()
                if track is None:
                    return
                audio = track.audio.samples
                offset = track.cached_offset if track.cached_offset is not None else track.approximate
            self.playback.play(audio, self.project.original.rate, self.timeline.position, offset, self.preview_end)
        except Exception as exc:
            QMessageBox.warning(self, "Playback unavailable", str(exc))

    def replay_selected(self, source="generation"):
        """Restart the selected interval, optionally comparing another source."""
        if not self.selection:
            QMessageBox.information(self, "Playback", "Select a repaint region.")
            return
        track = self.project.track(self.selection[0])
        region = track.regions[self.selection[1]]
        offset = track.cached_offset if track.cached_offset is not None else track.approximate
        padding = round(self.context_spin.value() * track.audio.rate)
        self.timeline.position = max(0, region.start + offset - padding)
        self.preview_end = region.end + offset + padding
        self.current_source = source
        self.play_current()

    def play_interval(self):
        """Play an explicitly entered interval on the shared ORIGINAL timeline."""
        if not self.require_project():
            return
        value, ok = QInputDialog.getText(self, "Interval", "Start, end in seconds:")
        if not ok:
            return
        try:
            start, end = (float(part.strip()) for part in value.split(","))
            duration = len(self.project.original.samples) / self.project.original.rate
            if not 0 <= start < end <= duration:
                raise ValueError("The interval must be within the original.")
            self.timeline.position = round(start * self.project.original.rate)
            self.preview_end = round(end * self.project.original.rate)
            self.play_current()
        except ValueError as exc:
            QMessageBox.warning(self, "Interval", str(exc))

    def pause_audio(self):
        """Pause playback and keep the current shared cursor."""
        if self.playback.stream is not None:
            self.timeline.position = self.playback.position()
            self.playback.pause()
        self.update_time()

    def stop_audio(self):
        """Stop playback and reset the shared cursor."""
        self.playback.stop()
        self.timeline.position = 0
        self.preview_end = None
        self.timeline.update()
        self.update_time()

    def tick(self):
        """Refresh the visual playhead from the audio callback position."""
        if self.playback.active():
            self.timeline.position = self.playback.position()
            self.timeline.update()
            self.update_time()

    def update_time(self):
        """Show the current shared timeline position in minutes and seconds."""
        if self.project:
            seconds = self.timeline.position / self.project.original.rate
            self.time_label.setText(f"{int(seconds // 60):02d}:{seconds % 60:06.3f}")
