"""Main Qt window for safe, local repaint composition."""

from PySide6.QtCore import QSettings, QThreadPool, QTimer
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QMainWindow,
                               QMessageBox, QPushButton, QScrollArea, QToolBar, QVBoxLayout, QWidget)

from .edit_actions import EditActions
from .file_actions import FileActions
from .window_layout import WindowLayout
from .playback import Playback
from .project import ConflictError
from .scan_actions import ScanActions
from .timeline import Timeline
from .transport_actions import TransportActions
from .workers import Worker
from .waveform import Waveform


class ComposerWindow(FileActions, EditActions, TransportActions, ScanActions, WindowLayout, QMainWindow):
    """A focused multitrack editor with conservative direct repaint insertion."""

    def __init__(self):
        """Construct menus, transport, timeline and asynchronous workers."""
        super().__init__()
        self.setWindowTitle("Repaint Composer v0.2.0")
        self.resize(1280, 760)
        self.project = None
        self.master_audio = None
        self.project_path = None
        self.dirty = False
        self.selection = None
        self.preview_end = None
        self.current_source = "original"
        self.playback = Playback()
        self._workers = []
        self._scan_worker = None
        self._scan_ready = None
        self._last_scan_error = None
        self._last_unverified = 0
        self.settings = QSettings("RepaintComposer", "RepaintComposer")
        self.scan_folder = str(self.settings.value("scan/folder", ""))
        self._menus()
        self._layout()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(80)
        self.scan_timer = QTimer(self)
        self.scan_timer.setInterval(15000)
        self.scan_timer.timeout.connect(lambda: self.start_scan(False) if self.auto_scan.isChecked() else None)
        self.scan_timer.start()
        self.statusBar().showMessage("Open an original WAV or FLAC file")

    def _menus(self):
        """Create file, editing and generation menus."""
        file_menu = self.menuBar().addMenu("File")
        for label, callback in [("Open original…", self.open_original),
                                ("Add generations…", self.add_generations),
                                ("ACE-Step results folder…", self.choose_scan_folder),
                                ("Generation source for scanning…", self.choose_scan_source),
                                ("Open project…", self.open_saved), ("Save project", self.save),
                                ("Save project as…", lambda: self.save(True)),
                                ("Export MASTER…", self.export)]:
            file_menu.addAction(label, callback)
        edit_menu = self.menuBar().addMenu("Edit")
        edit_menu.addAction("Undo", lambda: self.history(False), "Ctrl+Z")
        edit_menu.addAction("Redo", lambda: self.history(True), "Ctrl+Shift+Z")
        edit_menu.addAction("Reset to original…", self.reset_master)
        tracks = self.menuBar().addMenu("Generation")
        for label, callback in [("Import ACE-Step masks…", self.import_metadata),
                                ("Enter / edit masks…", self.edit_masks),
                                ("Apply masks to all tracks", self.copy_masks),
                                ("Anchor region…", self.set_anchor),
                                ("Rename…", self.rename_track),
                                ("Remove track", self.remove_generation)]:
            tracks.addAction(label, callback)

    def background(self, operation, complete, message, conflict=None):
        """Run costly work off the UI thread and report any failure."""
        self.pause_audio()
        self.setEnabled(False)
        self.statusBar().showMessage(message)
        worker = Worker(operation)
        self._workers.append(worker)
        def done(value):
            self.setEnabled(True)
            self._workers.remove(worker)
            complete(value)
        def failed(error):
            self.setEnabled(True)
            self._workers.remove(worker)
            if conflict and isinstance(error, ConflictError):
                self.timeline.conflict = conflict
                self.timeline.conflict_edit = error.edit
                self.timeline.update()
            self.statusBar().showMessage("Operation failed", 5000)
            QMessageBox.warning(self, "Operation failed", str(error))
        worker.signals.done.connect(done)
        worker.signals.failed.connect(failed)
        QThreadPool.globalInstance().start(worker)

    def refresh_master_async(self):
        """Rebuild master audio and its waveform without blocking the interface."""
        def build():
            master = self.project.master()
            return master, Waveform(master)
        def complete(result):
            self.master_audio, self.timeline.cache["master"] = result
            self.timeline.refresh_geometry()
        self.background(build, complete, "Updating MASTER…")

    def require_project(self):
        """Ensure a project is open before an operation."""
        if self.project is None:
            QMessageBox.information(self, "Project", "First open an original WAV or FLAC file.")
            return False
        return True

    def refresh_controls(self):
        """Synchronize track and accepted-edit selectors with project state."""
        if not self.project:
            return
        current = self.track_box.currentData()
        edit_index = self.edits_box.currentIndex()
        selected_edit = self.project.edits[edit_index] if 0 <= edit_index < len(self.project.edits) else None
        self.track_box.blockSignals(True)
        self.track_box.clear()
        for track in self.project.tracks:
            self.track_box.addItem(track.name, track.id)
        desired = current if current is not None else (self.selection[0] if self.selection else None)
        index = self.track_box.findData(desired)
        self.track_box.setCurrentIndex(index if index >= 0 else (0 if self.project.tracks else -1))
        self.track_box.blockSignals(False)
        self.track_changed(self.track_box.currentIndex())
        self.edits_box.clear()
        for edit in self.project.edits:
            self.edits_box.addItem(f"{self.project.track(edit.track_id).name}: "
                                   f"{edit.start / self.project.original.rate:.3f}–"
                                   f"{edit.end / self.project.original.rate:.3f} s")
        if selected_edit in self.project.edits:
            self.edits_box.setCurrentIndex(self.project.edits.index(selected_edit))
        self.update_time()

    def track_changed(self, index):
        """Display the active track's approximate alignment setting."""
        if not self.project or index < 0 or index >= len(self.project.tracks):
            return
        track = self.project.tracks[index]
        self.offset_spin.blockSignals(True)
        self.offset_spin.setValue(track.approximate / track.audio.rate)
        self.offset_spin.blockSignals(False)
        self.exact_label.setText("Exact: —" if track.cached_offset is None else
                                 f"Exact: {track.cached_offset} samples")

    def context_changed(self, seconds):
        """Persist the playback context duration in project state."""
        if self.project:
            self.project.context_seconds = seconds
            self.dirty = True

    def closeEvent(self, event):
        """Stop playback before closing the application window."""
        if self.dirty and QMessageBox.question(self, "Close project",
                                                "There are unsaved changes. Close without saving?") != QMessageBox.Yes:
            event.ignore()
            return
        self.playback.stop()
        event.accept()
