"""Offscreen Qt interaction tests using synthetic, local test fixtures."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import soundfile as sf

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QPoint, QSettings, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

from repaint_composer.audio import load_audio
from repaint_composer.metadata import Region
from repaint_composer.project import Project
from repaint_composer.window import ComposerWindow


class GuiTest(unittest.TestCase):
    """Exercise lane selection, async acceptance, conflicts, undo and zoom."""

    @classmethod
    def setUpClass(cls):
        """Create a single Qt application for all GUI tests."""
        cls.settings_dir = tempfile.TemporaryDirectory()
        QSettings.setDefaultFormat(QSettings.IniFormat)
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, cls.settings_dir.name)
        cls.app = QApplication.instance() or QApplication([])
        cls.audio_dir = tempfile.TemporaryDirectory()
        cls.audio_root = Path(cls.audio_dir.name)
        rate = 48000
        samples = np.random.default_rng(42).normal(0, .1, (16 * rate, 2)).astype(np.float32)
        sf.write(cls.audio_root / "original.wav", samples, rate, subtype="FLOAT")
        cls.regions = tuple(Region(round(a * rate), round(b * rate)) for a, b in
                            [(1.5, 2.1), (3.5, 4.2), (6, 6.6), (8.5, 9.2), (11.5, 12.3)])
        for index in range(3):
            target = samples.copy()
            for region in cls.regions:
                target[region.start - 1200:region.end + 1200] += .03 * (index + 1)
            sf.write(cls.audio_root / f"variant_{index}.wav", target, rate, subtype="FLOAT")

    @classmethod
    def tearDownClass(cls):
        """Remove the isolated settings directory used by the Qt tests."""
        cls.audio_dir.cleanup()
        cls.settings_dir.cleanup()

    def setUp(self):
        """Create a synthetic project without requiring an actual audio device."""
        settings = QSettings("RepaintComposer", "RepaintComposer")
        settings.clear()
        settings.sync()
        self.window = ComposerWindow()
        self.window.playback = MagicMock()
        self.window.playback.stream = None
        self.window.playback.active.return_value = False
        project = Project(load_audio(self.audio_root / "original.wav"))
        for index in range(3):
            track = project.add_track(self.audio_root / f"variant_{index}.wav", self.regions)
            track.name = f"REPAINT {index + 1}"
        self.window.install_project(project)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        """Close the test window after processing queued Qt events."""
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.window.close()
        self.app.processEvents()

    def _click_mask(self, row, seconds):
        """Click the requested generation lane at a timeline time."""
        view = self.window.timeline
        pos = QPoint(round(seconds * view.scale), view.top + (row + 2) * view.lane_height + 55)
        QTest.mouseClick(view, Qt.LeftButton, pos=pos)
        self.app.processEvents()

    def _wait_worker(self):
        """Wait for a bounded asynchronous DSP operation to finish."""
        deadline = time.monotonic() + 10
        loop = QEventLoop()
        timer = QTimer()
        def poll():
            if not self.window._workers or time.monotonic() >= deadline:
                loop.quit()
        timer.timeout.connect(poll)
        timer.start(20)
        loop.exec()
        timer.stop()
        self.assertFalse(self.window._workers)

    def test_click_preview_accept_conflict_and_undo(self):
        """One click previews only; explicit acceptance is atomic and undoable."""
        self._click_mask(0, 1.7)
        self.assertEqual(self.window.selection, (self.window.project.tracks[0].id, 0))
        self.window.playback.play.assert_called_once()
        self.assertEqual(self.window.playback.play.call_args.args[2], round(1.7 * 48000))
        self.assertIsNone(self.window.preview_end)
        self.assertEqual(len(self.window.project.edits), 0)
        self.window.accept_selected()
        self._wait_worker()
        self.assertEqual(len(self.window.project.edits), 1)
        self._click_mask(1, 6.2)
        self.window.accept_selected()
        self._wait_worker()
        self.assertEqual(len(self.window.project.edits), 2)
        self._click_mask(2, 1.7)
        previous = self.window.project.edits.copy()
        self.window.accept_selected()
        self._wait_worker()
        self.assertEqual(len(self.window.project.edits), 2)
        self.assertEqual(self.window.project.edits[-1].track_id, self.window.selection[0])
        self.window.history()
        self._wait_worker()
        self.assertEqual(self.window.project.edits, previous)
        self.window.history(True)
        self._wait_worker()
        self.assertEqual(len(self.window.project.edits), 2)

    def test_click_lane_plays_from_clicked_position(self):
        """Clicks outside masks start the corresponding lane at the clicked time."""
        view = self.window.timeline
        for row, expected in ((0, "original"), (1, "master"), (2, "generation")):
            with self.subTest(row=row):
                self.window.playback.reset_mock()
                pos = QPoint(round(4.5 * view.scale), view.top + row * view.lane_height + 55)
                QTest.mouseClick(view, Qt.LeftButton, pos=pos)
                self.app.processEvents()
                self.assertEqual(self.window.current_source, expected)
                self.window.playback.play.assert_called_once()
                self.assertEqual(self.window.playback.play.call_args.args[2], 4.5 * 48000)
                self.assertIsNone(self.window.preview_end)

    def test_mask_click_uses_clicked_position_with_track_offset(self):
        """Mask clicks select the track and play from the clicked timeline position."""
        track = self.window.project.tracks[0]
        track.approximate = 48000
        self._click_mask(0, 2.7)
        self.assertEqual(self.window.selection, (track.id, 0))
        self.assertEqual(self.window.playback.play.call_args.args[2], round(2.7 * 48000))
        self.assertEqual(self.window.playback.play.call_args.args[3], 48000)
        self.assertIsNone(self.window.preview_end)
        self.assertEqual(self.window.project.edits, [])

    def test_save_project_adds_extension(self):
        """Saving a project without an extension creates an rcproj file."""
        with tempfile.TemporaryDirectory() as directory:
            destination = str(Path(directory) / "project")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(destination, "")):
                self.window.save(True)
                self._wait_worker()
            self.assertTrue(Path(destination + ".rcproj").is_file())
            self.assertEqual(self.window.project_path, destination + ".rcproj")

    def test_save_project_added_extension_confirms_overwrite(self):
        """Completing a project filename must not silently overwrite an existing file."""
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "project.rcproj"
            destination.write_bytes(b"existing")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(destination.with_suffix("")), "")):
                with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
                    self.window.save(True)
            self.assertEqual(destination.read_bytes(), b"existing")
            self.assertIsNone(self.window.project_path)

    def test_export_suggests_name_and_adds_wav_extension(self):
        """Export suggests an original-based WAV name and completes a missing suffix."""
        with tempfile.TemporaryDirectory() as directory:
            destination = str(Path(directory) / "result")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(destination, "")) as dialog:
                self.window.export()
                self._wait_worker()
            self.assertTrue(Path(destination + ".wav").is_file())
            self.assertEqual(Path(dialog.call_args.args[2]).name, "original_master.wav")

    def test_export_missing_extension_confirms_existing_file(self):
        """Adding a missing extension must not silently overwrite an existing file."""
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "result.wav"
            destination.write_bytes(b"existing")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(destination.with_suffix("")), "")):
                with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
                    self.window.export()
            self.assertEqual(destination.read_bytes(), b"existing")

    def test_add_real_flac_and_sidecar(self):
        """FLAC is offered in the chooser and its ACE-Step sidecar is imported."""
        path = os.environ.get("REPAINT_COMPOSER_TEST_FLAC")
        if not path:
            self.skipTest("Set REPAINT_COMPOSER_TEST_FLAC to a compatible FLAC with JSON")
        audio = Path(path).expanduser().resolve(strict=True)
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(audio)], "")) as dialog:
            self.window.add_generations()
            self._wait_worker()
        self.assertIn("*.flac", dialog.call_args.args[3])
        added = self.window.project.tracks[-1]
        self.assertEqual(added.audio.path, audio)
        self.assertGreater(len(added.regions), 0)

    def test_background_scan_adds_once_without_pausing(self):
        """A verified generation is added asynchronously without stopping playback."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            batch = root / "batch_1"
            batch.mkdir()
            audio = batch / "new.wav"
            source = self.window.project.original
            samples = source.samples.copy()
            samples[48000:96000] *= .8
            sf.write(audio, samples, source.rate, subtype="FLOAT")
            audio.with_suffix(".json").write_text(json.dumps({
                "task_type": "repaint", "src_audio": str(source.path),
                "repainting_regions": [[1, 2]], "seed": 991}))
            for path in (audio, audio.with_suffix(".json")):
                old = time.time() - 20
                os.utime(path, (old, old))
            self.window.scan_folder = str(root)
            self.window.playback.reset_mock()
            initial = len(self.window.project.tracks)
            self.window.start_scan(False)
            deadline = time.monotonic() + 15
            loop = QEventLoop()
            timer = QTimer()
            def poll():
                if (self.window._scan_worker is None and self.window._scan_ready is None
                        or time.monotonic() >= deadline):
                    loop.quit()
            timer.timeout.connect(poll)
            timer.start(20)
            loop.exec()
            timer.stop()
            self.assertEqual(len(self.window.project.tracks), initial + 1)
            self.assertEqual(len(self.window.project.tracks[-1].regions), 1)
            self.assertTrue(self.window.isEnabled())
            self.window.playback.pause.assert_not_called()
            self.window.start_scan(True)
            deadline = time.monotonic() + 15
            timer.start(20)
            loop.exec()
            timer.stop()
            self.assertEqual(len(self.window.project.tracks), initial + 1)

    def test_scan_removes_missing_unused_tracks_but_keeps_used_tracks(self):
        """Only missing unused results are removed; accepted work remains intact."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = self.window.project
            used_path, unused_path = root / "used.wav", root / "unused.wav"
            for path in (used_path, unused_path):
                path.write_bytes((self.audio_root / "variant_0.wav").read_bytes())
            used = project.add_track(used_path, self.regions)
            unused = project.add_track(unused_path, self.regions)
            project.accept(used.id, 0)
            used_path.unlink()
            unused_path.unlink()
            self.window.scan_folder = str(root)
            token = (str(root), project.scan_source_path, project.scan_source_sha256,
                     project.scan_offset)
            self.window._scan_ready = (project, token, ([], 0), True)
            self.window.flush_scan()
            self.assertIn(used, project.tracks)
            self.assertNotIn(unused, project.tracks)
            self.assertEqual(project.edits[0].track_id, used.id)
            self.assertIn("Missing files", self.window.statusBar().currentMessage())

    def test_scan_folder_choice_is_saved_on_this_computer(self):
        """The folder chooser remembers the path and provides a separate scan button."""
        with tempfile.TemporaryDirectory() as directory:
            self.window.project = None
            with patch.object(QFileDialog, "getExistingDirectory", return_value=directory):
                self.window.choose_scan_folder()
            self.assertEqual(self.window.scan_folder, directory)
            self.assertEqual(self.window.settings.value("scan/folder"), directory)
            self.assertEqual(self.window.scan_button.text(), "Scan")

    def test_select_crop_source_and_save_offset(self):
        """A cropped generation source keeps an explicit approximate timeline offset."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.flac"
            source = self.window.project.original
            sf.write(path, source.samples[:source.rate * 4], source.rate, subtype="PCM_24")
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                with patch.object(QInputDialog, "getDouble", return_value=(12.25, True)):
                    self.window.choose_scan_source()
                    self._wait_worker()
            self.assertEqual(self.window.project.scan_source_path, path.resolve())
            self.assertEqual(self.window.project.scan_offset, round(12.25 * source.rate))
            self.assertTrue(self.window.dirty)

    def test_stale_scan_result_is_not_added(self):
        """Results from an old folder or project cannot alter the current project."""
        project = self.window.project
        initial = len(project.tracks)
        self.window.scan_folder = "/new/folder"
        token = ("/old/folder", project.scan_source_path, project.scan_source_sha256,
                 project.scan_offset)
        self.window._scan_ready = (project, token, ([(object(), object())], 0), False)
        self.window.flush_scan()
        self.assertEqual(len(project.tracks), initial)

    def test_zoom_is_shared(self):
        """Changing scale resizes the one timeline used by every lane."""
        before = self.window.timeline.width()
        self.window.zoom_spin.setValue(100)
        self.assertGreater(self.window.timeline.width(), before)
        self.assertEqual(self.window.timeline.scale, 100)


if __name__ == "__main__":
    unittest.main()
