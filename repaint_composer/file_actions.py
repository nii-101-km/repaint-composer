"""File and project actions for the Composer window."""

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox

from .audio import export_wav, load_audio
from .metadata import load_metadata
from .project import Project
from .storage import open_project, save_project
from .waveform import build_cache


class FileActions:
    """Provide asynchronous project, audio, and metadata operations."""

    def confirm_discard(self):
        """Confirm replacement of an existing in-memory project."""
        if not self.project or not self.dirty:
            return True
        return QMessageBox.question(self, "Open another project",
                                    "Unsaved changes will be lost. Continue?") == QMessageBox.Yes

    def open_original(self):
        """Choose an immutable source audio and initialize a project."""
        if not self.confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Original", "", "WAV / FLAC audio (*.wav *.flac)")
        if path:
            self.background(lambda: self.prepare_view(Project(load_audio(path))),
                            self.install_prepared, "Loading original…")

    def open_saved(self):
        """Open and revalidate a saved project without replacing state on failure."""
        if not self.confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open project", "", "Repaint Composer (*.rcproj *.json)")
        if path:
            def complete(prepared):
                self.project_path = path
                self.install_prepared(prepared, keep_path=True)
            self.background(lambda: self.prepare_view(open_project(path)), complete,
                            "Checking project and sources…")

    @staticmethod
    def prepare_view(project):
        """Build timeline data off the UI thread for a loaded project."""
        master, cache = build_cache(project)
        return project, master, cache

    def install_prepared(self, prepared, keep_path=False):
        """Install precomputed audio and waveform caches on the GUI thread."""
        project, master, cache = prepared
        self.install_project(project, keep_path, master, cache)

    def install_project(self, project, keep_path=False, master=None, cache=None):
        """Install a completely loaded project and refresh the timeline."""
        self.playback.stop()
        self.project = project
        if not keep_path:
            self.project_path = None
        self.selection = None
        self.context_spin.setValue(project.context_seconds)
        if master is None or cache is None:
            master, cache = build_cache(project)
        self.master_audio = master
        self.timeline.set_project(project, cache)
        self.scan_source_label.setText(f"Source: {project.scan_source_path.name}")
        self.scan_source_label.setToolTip(str(project.scan_source_path))
        self.refresh_controls()
        self.dirty = False
        self.statusBar().showMessage("Project ready", 5000)
        if self.auto_scan.isChecked() and self.scan_folder:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, lambda: self.start_scan(False))

    def add_generations(self):
        """Load multiple compatible generation WAV/FLAC files and adjacent ACE metadata."""
        if not self.require_project():
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "Add generations", "", "WAV / FLAC audio (*.wav *.flac)")
        if not paths:
            return
        def load():
            errors = []
            for path in paths:
                try:
                    track = self.project.add_track(path)
                    sidecar = Path(path).with_suffix(".json")
                    if sidecar.exists():
                        track.regions, track.metadata = load_metadata(sidecar, track.audio.rate,
                                                                      len(track.audio.samples))
                except (ValueError, OSError) as exc:
                    errors.append(f"{Path(path).name}: {exc}")
            return errors, self.prepare_view(self.project)
        def complete(result):
            errors, prepared = result
            self.install_prepared(prepared, keep_path=True)
            self.dirty = True
            if errors:
                QMessageBox.warning(self, "Some files could not be loaded", "\n".join(errors))
        self.background(load, complete, "Loading generations…")

    def import_metadata(self):
        """Import selected track's ACE-Step JSON intervals."""
        track = self.selected_track()
        if not track or not self.track_editable(track):
            return
        path, _ = QFileDialog.getOpenFileName(self, "ACE-Step metadata", "", "JSON (*.json)")
        if path:
            try:
                track.regions, track.metadata = load_metadata(path, track.audio.rate, len(track.audio.samples))
                self.project.invalidate_history_for(track.id)
                self.dirty = True
                track.cached_offset = None
                self.selection = None
                self.timeline.selected = None
                self.refresh_controls()
                self.timeline.update()
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "Import error", str(exc))

    def save(self, save_as=False):
        """Save project JSON atomically, verifying input hashes first."""
        if not self.require_project():
            return
        path = None if save_as else self.project_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Save project", "", "Repaint Composer (*.rcproj)")
            if path and not Path(path).suffix:
                path += ".rcproj"
                if Path(path).exists() and QMessageBox.question(
                        self, "Replace file", f"{Path(path).name} already exists. Replace it?") != QMessageBox.Yes:
                    return
        if path:
            def complete(_):
                self.project_path = path
                self.dirty = False
                self.statusBar().showMessage("Project saved", 5000)
            self.background(lambda: save_project(self.project, path), complete, "Checking and saving…")

    def export(self):
        """Export a deterministic float64 WAV without overwriting any source."""
        if not self.require_project():
            return
        original = self.project.original.path
        suggested = str(original.with_name(f"{original.stem}_master.wav"))
        path, _ = QFileDialog.getSaveFileName(self, "Export MASTER", suggested, "WAV (*.wav)")
        if not path:
            return
        if not Path(path).suffix:
            path += ".wav"
            if Path(path).exists() and QMessageBox.question(
                    self, "Replace file", f"{Path(path).name} already exists. Replace it?") != QMessageBox.Yes:
                return
        def write():
            self.project.verify_sources()
            inputs = [self.project.original.path] + [t.audio.path for t in self.project.tracks]
            export_wav(path, self.project.master(), self.project.original.rate, inputs)
        self.background(write, lambda _: self.statusBar().showMessage("MASTER exported", 5000),
                        "Export MASTER…")
