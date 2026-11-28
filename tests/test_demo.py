"""End-to-end test with three real ACE-Step generations and five masks."""

import tempfile
import unittest
from pathlib import Path

import numpy as np

from repaint_composer.audio import export_wav, load_audio
from repaint_composer.project import ConflictError
from repaint_composer.storage import open_project, save_project


class DemoIntegrationTest(unittest.TestCase):
    """Verify the local interactive acceptance scenario without human listening."""

    def test_demo_save_reopen_and_export(self):
        """Accept two variants, reject a conflict and restore/export exact MASTER."""
        path = Path(__file__).resolve().parents[1] / "demo/demo.rcproj"
        if not path.exists():
            self.skipTest("Local private demo is not installed")
        project = open_project(path)
        self.assertGreaterEqual(len(project.tracks), 3)
        self.assertTrue(all(len(track.regions) >= 5 for track in project.tracks))
        project.accept(project.tracks[0].id, 0)
        project.accept(project.tracks[1].id, 2)
        with self.assertRaises(ConflictError):
            project.accept(project.tracks[2].id, 0)
        before = project.master()
        project.undo()
        project.redo()
        np.testing.assert_array_equal(project.master(), before)
        with tempfile.TemporaryDirectory() as folder:
            saved = Path(folder) / "project.rcproj"
            wav = Path(folder) / "master.wav"
            save_project(project, saved)
            loaded = open_project(saved)
            np.testing.assert_array_equal(loaded.master(), before)
            export_wav(wav, loaded.master(), loaded.original.rate,
                       [loaded.original.path, *(track.audio.path for track in loaded.tracks)])
            np.testing.assert_array_equal(load_audio(wav).samples, before)


if __name__ == "__main__":
    unittest.main()
