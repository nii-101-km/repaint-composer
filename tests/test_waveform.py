"""Tests for viewport envelope caching and safe floating-point export."""

import tempfile
import unittest
from pathlib import Path

import numpy as np

from repaint_composer.audio import export_wav, load_audio
from repaint_composer.waveform import Waveform


class WaveformTest(unittest.TestCase):
    """Check visible peak accuracy and preservation of floating sample values."""

    def test_visible_cache_keeps_transient_and_empty_space(self):
        """Downsampling preserves a short peak and pads outside-track pixels."""
        audio = np.zeros((48000, 2))
        audio[10000, 1] = .9
        wave = Waveform(audio)
        lo, hi = wave.visible(0, 100, 48000, 100, 0)
        self.assertGreaterEqual(np.max(hi), .9)
        self.assertTrue(np.all(lo == 0))
        _, beyond = wave.visible(200, 210, 48000, 100, 0)
        self.assertTrue(np.all(beyond == 0))

    def test_float_export_does_not_clip(self):
        """Float64 export keeps values over unity and both stereo channels intact."""
        values = np.array([[1.25, -1.75], [0.1, -0.2]], dtype=np.float64)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "result.wav"
            export_wav(path, values, 48000, [])
            np.testing.assert_array_equal(load_audio(path).samples, values)


if __name__ == "__main__":
    unittest.main()
