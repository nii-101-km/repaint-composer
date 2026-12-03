"""Non-blocking automatic and manual discovery of verified ACE-Step outputs."""

from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from .audio import check_compatible, load_audio
from .project import Track
from .scanner import scan_outputs
from .waveform import Waveform
from .workers import Worker


class ScanActions:
    """Configure and run scans without interrupting playback or changing MASTER."""

    def choose_scan_folder(self):
        """Choose a machine-specific ACE-Step results folder and start a scan."""
        folder = QFileDialog.getExistingDirectory(self, "ACE-Step results folder", self.scan_folder)
        if not folder:
            return
        self.scan_folder = str(Path(folder).expanduser().resolve())
        self.settings.setValue("scan/folder", self.scan_folder)
        self.scan_button.setToolTip(self.scan_folder)
        self.statusBar().showMessage(f"Results folder: {self.scan_folder}", 8000)
        if self.project:
            self.scan_now()

    def choose_scan_source(self):
        """Choose the exact source used by ACE-Step, optionally a cropped file."""
        if not self.require_project():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Generation source for scanning", "",
                                              "WAV / FLAC audio (*.wav *.flac)")
        if not path:
            return
        project = self.project
        def inspect():
            audio = load_audio(path)
            check_compatible(project.original, audio)
            return audio
        def complete(audio):
            if self.project is not project:
                return
            offset = 0.0
            if audio.sha256 != project.original.sha256:
                existing = {t.cached_offset if t.cached_offset is not None else t.approximate
                            for t in project.tracks
                            if Path(str(t.metadata.get("src_audio", ""))).name == audio.path.name}
                default = next(iter(existing)) / audio.rate if len(existing) == 1 else 0.0
                offset, ok = QInputDialog.getDouble(
                    self, "Crop position", "Where does the source start on the original timeline, in seconds:",
                    default, -3600, 3600, 4)
                if not ok:
                    return
            project.scan_source_path = audio.path
            project.scan_source_sha256 = audio.sha256
            project.scan_offset = round(offset * audio.rate)
            self.scan_source_label.setText(f"Source: {audio.path.name}")
            self.scan_source_label.setToolTip(str(audio.path))
            self.dirty = True
            self.statusBar().showMessage(f"Scan source: {audio.path.name}", 8000)
            if self.scan_folder:
                self.scan_now()
        self.background(inspect, complete, "Checking scan source…")

    def toggle_auto_scan(self, enabled):
        """Remember whether background discovery is enabled on this computer."""
        self.settings.setValue("scan/automatic", bool(enabled))
        if enabled and self.project and self.scan_folder:
            self.start_scan(False)

    def scan_now(self):
        """Run a separate manual scan, asking for the results folder if needed."""
        if not self.require_project():
            return
        if not self.scan_folder:
            self.choose_scan_folder()
            return
        self.start_scan(True)

    def start_scan(self, manual=False):
        """Start one background scan; never stop audio or disable the window."""
        if not self.project or not self.scan_folder:
            return
        if self._scan_worker is not None:
            if manual:
                self.statusBar().showMessage("A scan is already running", 5000)
            return
        if self._workers:
            if manual:
                self.statusBar().showMessage("Wait for the current operation to finish", 5000)
            return
        project = self.project
        token = (self.scan_folder, project.scan_source_path, project.scan_source_sha256,
                 project.scan_offset)
        paths = {track.audio.path for track in project.tracks}
        hashes = {track.audio.sha256 for track in project.tracks} | project.scan_ignored
        rate, channels = project.original.rate, project.original.samples.shape[1]
        def work():
            matches, unverifiable = scan_outputs(Path(token[0]), token[1], token[2], rate, channels,
                                                  paths, hashes)
            return [(item, Waveform(item.audio.samples)) for item in matches], unverifiable
        worker = Worker(work)
        self._scan_worker = worker
        if manual:
            self.statusBar().showMessage("Searching for new generations…")
        def done(result):
            self._last_scan_error = None
            self._scan_worker = None
            self._scan_ready = (project, token, result, manual)
            self.flush_scan()
        def failed(error):
            self._scan_worker = None
            if manual:
                QMessageBox.warning(self, "Scan", str(error))
            elif str(error) != self._last_scan_error:
                self._last_scan_error = str(error)
                self.statusBar().showMessage(f"Auto-scan: {error}", 10000)
        worker.signals.done.connect(done)
        worker.signals.failed.connect(failed)
        from PySide6.QtCore import QThreadPool
        QThreadPool.globalInstance().start(worker)

    def flush_scan(self):
        """Commit completed scans only after any foreground operation finishes."""
        if self._scan_ready is None:
            return
        if self._workers:
            QTimer.singleShot(200, self.flush_scan)
            return
        project, token, (matches, unverifiable), manual = self._scan_ready
        self._scan_ready = None
        if self.project is not project or token != (self.scan_folder, project.scan_source_path,
                                                     project.scan_source_sha256, project.scan_offset):
            return
        # A missing results folder may be a disconnected drive; do not remove tracks then.
        removed = []
        missing_used = 0
        folder = Path(self.scan_folder).resolve()
        if folder.is_dir():
            for track in list(project.tracks):
                path = track.audio.path
                if not path.is_relative_to(folder) or path.exists():
                    continue
                if any(edit.track_id == track.id for edit in project.edits):
                    missing_used += 1
                    continue
                project.tracks.remove(track)
                project.invalidate_history_for(track.id)
                self.timeline.cache.pop(track.id, None)
                removed.append(track.id)
        if removed:
            self.dirty = True
            if self.selection and self.selection[0] in removed:
                self.selection = None
                self.timeline.selected = None
            self.timeline.conflict = None
            self.timeline.conflict_edit = None
            self.timeline.refresh_geometry()
            self.refresh_controls()
        known = {track.audio.sha256 for track in project.tracks} | project.scan_ignored
        count = 0
        for item, waveform in matches:
            if item.audio.sha256 in known:
                continue
            seed = item.metadata.get("seed")
            name = f"{item.audio.path.parent.name} · {item.audio.path.stem[:8]}"
            if seed is not None:
                name += f" · seed {seed}"
            track = Track(uuid4().hex, name, item.audio, item.regions,
                          approximate=project.scan_offset, metadata=item.metadata)
            project.tracks.append(track)
            self.timeline.cache[track.id] = waveform
            known.add(item.audio.sha256)
            count += 1
        if count:
            self.dirty = True
            self.timeline.refresh_geometry()
            self.refresh_controls()
            message = f"New generations found: {count}"
            if unverifiable:
                message += f"; source unavailable for {unverifiable} results, identity cannot be verified"
            self.statusBar().showMessage(message, 10000)
        elif removed:
            self.statusBar().showMessage(f"Removed missing generations: {len(removed)}", 10000)
        elif manual:
            message = "No new matching generations found"
            if unverifiable:
                message += f"; source unavailable for {unverifiable} results, identity cannot be verified"
            self.statusBar().showMessage(message, 10000)
        elif unverifiable and unverifiable != self._last_unverified:
            self.statusBar().showMessage(
                f"Auto-scan: source unavailable for {unverifiable} results, identity cannot be verified", 10000)
        if missing_used:
            self.statusBar().showMessage(
                f"Missing files used by accepted edits: {missing_used}; restore them to save or edit", 15000)
        self._last_unverified = unverifiable
