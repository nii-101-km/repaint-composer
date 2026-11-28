"""Verify lossless FLAC input, sidecar metadata and unchanged stereo export."""

import json
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from repaint_composer.audio import export_wav, load_audio
from repaint_composer.metadata import load_metadata
from repaint_composer.project import Project


class FlacInputTest(unittest.TestCase):
    """Test actual FLAC decoding and the unchanged safety checks."""

    def test_pcm24_flac_repaint_is_accepted_and_exported_exactly(self):
        """A matching PCM24 FLAC can be spliced and exported without conversion loss."""
        rate = 8000
        rng = np.random.default_rng(123)
        samples = rng.integers(-(2 ** 21), 2 ** 21, (7 * rate, 2)).astype(np.float64) / (2 ** 23)
        target = samples.copy()
        target[2 * rate - 200:3 * rate + 200] += .1
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, repaint = root / "source.wav", root / "generation.flac"
            sf.write(source, samples, rate, format="WAV", subtype="PCM_24")
            sf.write(repaint, target, rate, format="FLAC", subtype="PCM_24")
            sidecar = repaint.with_suffix(".json")
            sidecar.write_text(json.dumps({"repainting_regions": [[2, 3]]}))
            project = Project(load_audio(source))
            track = project.add_track(repaint)
            track.regions, track.metadata = load_metadata(sidecar, track.audio.rate,
                                                         len(track.audio.samples))
            edit = project.accept(track.id, 0)
            master = project.master()
            np.testing.assert_array_equal(master[:edit.start], project.original.samples[:edit.start])
            np.testing.assert_array_equal(master[edit.end:], project.original.samples[edit.end:])
            output = root / "master.wav"
            export_wav(output, master, rate, [source, repaint])
            np.testing.assert_array_equal(load_audio(output).samples, master)

    def test_actual_ace_step_flac_and_metadata(self):
        """The user's actual ACE-Step FLAC and matching JSON can be read together."""
        path = os.environ.get("REPAINT_COMPOSER_TEST_FLAC")
        if not path:
            self.skipTest("Set REPAINT_COMPOSER_TEST_FLAC to a FLAC with ACE-Step JSON")
        audio = Path(path).expanduser().resolve(strict=True)
        track = load_audio(audio)
        regions, _ = load_metadata(audio.with_suffix(".json"), track.rate, len(track.samples))
        self.assertGreater(track.rate, 0)
        self.assertIn(track.samples.shape[1], (1, 2))
        self.assertGreater(len(regions), 0)


if __name__ == "__main__":
    unittest.main()
