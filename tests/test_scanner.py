"""Tests for source-verified automatic discovery of ACE-Step generations."""

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

from repaint_composer.audio import file_hash, load_audio
from repaint_composer.project import Project
from repaint_composer.metadata import parse_metadata
from repaint_composer.scanner import scan_outputs
from repaint_composer.storage import open_project, save_project


class ScannerTest(unittest.TestCase):
    """Check source identity, duplicate handling and saved scan settings."""

    def setUp(self):
        """Prepare two distinct sources and a fake Gradio results directory."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "part.flac"
        self.other = self.root / "other.flac"
        self.samples = np.random.default_rng(8).uniform(-.2, .2, (32000, 2))
        sf.write(self.source, self.samples, 8000, subtype="PCM_24")
        sf.write(self.other, -self.samples, 8000, subtype="PCM_24")
        self.results = self.root / "outputs"
        self.results.mkdir()

    def _output(self, name, source, samples=None):
        """Write one fake repaint audio file and matching ACE-Step sidecar."""
        batch = self.results / name
        batch.mkdir()
        audio = batch / "result.flac"
        sf.write(audio, self.samples if samples is None else samples, 8000, subtype="PCM_24")
        audio.with_suffix(".json").write_text(json.dumps({"task_type": "repaint", "src_audio": str(source),
                                                         "repainting_regions": [[1, 2]], "seed": 42}))
        return audio

    def _scan(self, known_paths=None, known_hashes=None, minimum_age=0):
        """Invoke scanner with the fixture's expected format and source hash."""
        return scan_outputs(self.results, self.source, file_hash(self.source), 8000, 2,
                            known_paths or set(), known_hashes or set(), minimum_age)

    def test_matches_source_and_imports_masks(self):
        """Matching bytes identify source even when cached under a different path."""
        copy = self.root / "cache.flac"
        shutil.copyfile(self.source, copy)
        good = self._output("batch_1", copy)
        self._output("batch_2", self.other, self.samples * .8)
        found, missing = self._scan()
        self.assertEqual([x.audio.path for x in found], [good.resolve()])
        self.assertEqual(found[0].regions[0].start, 8000)
        self.assertEqual(missing, 0)

    def test_no_filename_guess_and_duplicate_detection(self):
        """Unavailable paths are not guessed and duplicate audio is imported once."""
        first = self._output("batch_1", self.source)
        duplicate = self.results / "batch_2"
        duplicate.mkdir()
        shutil.copyfile(first, duplicate / "result.flac")
        shutil.copyfile(first.with_suffix(".json"), duplicate / "result.json")
        missing = self.root / "missing" / self.source.name
        self._output("batch_3", missing, self.samples * .9)
        found, unverifiable = self._scan()
        self.assertEqual(len(found), 1)
        self.assertEqual(unverifiable, 1)
        self.assertEqual(self._scan(known_hashes={found[0].audio.sha256})[0], [])

    def test_unfinished_and_already_loaded_are_skipped(self):
        """Recently written outputs and already loaded paths are not added."""
        path = self._output("batch_1", self.source)
        now = time.time()
        os.utime(path, (now, now))
        self.assertEqual(self._scan(minimum_age=60)[0], [])
        self.assertEqual(self._scan(known_paths={path})[0], [])

    def test_metadata_changed_during_scan_is_not_imported(self):
        """A sidecar rewritten while its audio loads cannot become a mixed record."""
        audio = self._output("batch_1", self.source)
        sidecar = audio.with_suffix(".json")
        def changing(data, rate, frames):
            result = parse_metadata(data, rate, frames)
            sidecar.write_text(sidecar.read_text() + " ")
            return result
        with patch("repaint_composer.scanner.parse_metadata", side_effect=changing):
            self.assertEqual(self._scan()[0], [])

    def test_changed_source_is_rejected(self):
        """A source edited after selection invalidates its stored identity."""
        digest = file_hash(self.source)
        sf.write(self.source, -self.samples, 8000, subtype="PCM_24")
        with self.assertRaisesRegex(ValueError, "changed"):
            scan_outputs(self.results, self.source, digest, 8000, 2, set(), set(), 0)

    def test_settings_and_removed_hash_persist(self):
        """Project save/open retains the chosen scan source, offset and exclusions."""
        project = Project(load_audio(self.source))
        path = self._output("batch_1", self.source, self.samples * .9)
        track = project.add_track(path)
        digest = track.audio.sha256
        project.remove_track(track.id)
        project.scan_source_path = self.other
        project.scan_source_sha256 = file_hash(self.other)
        project.scan_offset = 123
        saved = self.root / "project.rcproj"
        save_project(project, saved)
        restored = open_project(saved)
        self.assertEqual(restored.scan_source_path, self.other)
        self.assertEqual(restored.scan_offset, 123)
        self.assertIn(digest, restored.scan_ignored)


if __name__ == "__main__":
    unittest.main()
