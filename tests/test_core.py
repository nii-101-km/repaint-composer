"""Unit and controlled-audio integration tests for safe composition."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

from repaint_composer.alignment import AlignmentError
from repaint_composer.boundaries import safe_boundaries
from repaint_composer.audio import export_wav, load_audio
from repaint_composer.metadata import Region, load_metadata, regions_from_seconds
from repaint_composer.project import Project
from repaint_composer.storage import open_project, save_project


class ComposerTest(unittest.TestCase):
    """Exercise alignment, identity, conflict, history and storage invariants."""

    def setUp(self):
        """Create deterministic stereo WAVs with two separated replacements."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.rate = 8000
        self.original = np.random.default_rng(21).normal(0, .15, (8 * self.rate, 2))
        self.original_path = self.root / "original.wav"
        sf.write(self.original_path, self.original, self.rate, subtype="DOUBLE")
        self.regions = regions_from_seconds([[2, 2.5], [5, 5.5]], self.rate, len(self.original))
        self.path = self.root / "generation.wav"
        self._write_generation(self.path, self.regions)
        self.project = Project(load_audio(self.original_path))
        self.track = self.project.add_track(self.path, self.regions)

    def _write_generation(self, path, regions, delay=0):
        """Create a target with explicit transition extensions and optional delay."""
        target = self.original.copy()
        for index, region in enumerate(regions):
            start, end = region.start - 200, region.end + 200
            target[start:end] += .1 * (index + 1)
        if delay:
            target = np.r_[np.zeros((delay, 2)), target[:-delay]]
        sf.write(path, target, self.rate, subtype="DOUBLE")

    def test_accept_preserves_masks_and_original_exterior(self):
        """An accepted edit retains the whole mask and leaves exterior samples intact."""
        edit = self.project.accept(self.track.id, 0)
        master = self.project.master()
        region = self.regions[0]
        np.testing.assert_array_equal(master[region.start:region.end],
                                      self.track.audio.samples[region.start:region.end])
        np.testing.assert_array_equal(master[:edit.start], self.original[:edit.start])
        np.testing.assert_array_equal(master[edit.end:], self.original[edit.end:])
        self.assertLessEqual(edit.start, region.start - 200)
        self.assertGreaterEqual(edit.end, region.end + 200)

    def test_known_offset_recovered(self):
        """A delayed generation is aligned with its known integer-sample correction."""
        shifted = self.root / "shifted.wav"
        self._write_generation(shifted, self.regions, delay=37)
        shifted_regions = tuple(Region(x.start + 37, x.end + 37) for x in self.regions)
        track = self.project.add_track(shifted, shifted_regions)
        edit = self.project.accept(track.id, 0)
        self.assertEqual(edit.offset, -37)

    def test_second_edit_and_undo_redo(self):
        """Edits from different generations can be removed, undone and redone."""
        other = self.project.add_track(self.path, self.regions)
        first = self.project.accept(self.track.id, 0)
        second = self.project.accept(other.id, 1)
        expected = self.project.master().copy()
        self.project.delete_edit(first)
        self.assertEqual(self.project.edits, [second])
        self.project.undo()
        np.testing.assert_array_equal(self.project.master(), expected)
        self.project.redo()
        self.assertEqual(self.project.edits, [second])

    def test_failed_accept_does_not_change_history(self):
        """A failed validation leaves accepted edits and undo history intact."""
        self.project.accept(self.track.id, 0)
        snapshot = self.project.master().copy(), self.project.edits.copy(), len(self.project.undo_stack)
        with patch("repaint_composer.project.safe_boundaries", side_effect=ValueError("unsafe")):
            with self.assertRaises(ValueError):
                self.project.accept(self.track.id, 0)
        np.testing.assert_array_equal(self.project.master(), snapshot[0])
        self.assertEqual(self.project.edits, snapshot[1])
        self.assertEqual(len(self.project.undo_stack), snapshot[2])
        with self.assertRaises(ValueError):
            self.project.remove_track(self.track.id)

    def test_replace_same_mask_is_atomic_and_undoable(self):
        """A different generation replaces the same mask as a single history step."""
        other = self.project.add_track(self.path, self.regions)
        first = self.project.accept(self.track.id, 0)
        before = self.project.master().copy()
        second = self.project.accept(other.id, 0)
        self.assertEqual(self.project.edits, [second])
        self.project.undo()
        self.assertEqual(self.project.edits, [first])
        np.testing.assert_array_equal(self.project.master(), before)
        self.project.redo()
        self.assertEqual(self.project.edits, [second])

    def test_transition_only_conflict_from_different_generations(self):
        """Overlapping transition supports replace the old edit even if masks do not overlap."""
        left = (Region(2 * self.rate, int(2.5 * self.rate)),)
        right = (Region(int(2.54 * self.rate), 3 * self.rate),)
        a, b = self.root / "left.wav", self.root / "right.wav"
        self._write_generation(a, left)
        self._write_generation(b, right)
        one, two = self.project.add_track(a, left), self.project.add_track(b, right)
        old = self.project.accept(one.id, 0)
        new = self.project.accept(two.id, 0)
        self.assertEqual(self.project.edits, [new])
        self.project.undo()
        self.assertEqual(self.project.edits, [old])

    def test_replace_multiple_overlapping_edits_in_one_step(self):
        """A new long mask replaces all overlapping edits, and undo restores both."""
        first = self.project.accept(self.track.id, 0)
        second = self.project.accept(self.track.id, 1)
        old_master = self.project.master().copy()
        long_mask = (Region(2 * self.rate, int(5.5 * self.rate)),)
        path = self.root / "long.wav"
        self._write_generation(path, long_mask)
        other = self.project.add_track(path, long_mask)
        replacement = self.project.accept(other.id, 0)
        self.assertEqual(self.project.edits, [replacement])
        self.project.undo()
        self.assertEqual(self.project.edits, [first, second])
        np.testing.assert_array_equal(self.project.master(), old_master)
        self.project.redo()
        self.assertEqual(self.project.edits, [replacement])

    def test_missing_identity_near_one_boundary_is_rejected(self):
        """High correlation elsewhere cannot replace exact stereo boundary anchors."""
        target = self.original.copy()
        target[self.regions[0].start - 4000:self.regions[0].start, 1] += .001
        with self.assertRaises(AlignmentError):
            safe_boundaries(self.original, target, self.rate, self.regions, self.regions[0], 0)

    def test_failed_save_preserves_existing_project(self):
        """An atomic rename failure must leave the previous project intact."""
        path = self.root / "saved.rcproj"
        path.write_text("previous", encoding="utf-8")
        with patch("repaint_composer.storage.os.replace", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                save_project(self.project, path)
        self.assertEqual(path.read_text(), "previous")

    def test_multiple_masks_and_many_tracks(self):
        """Validated metadata and track storage impose no small fixed limit."""
        many = regions_from_seconds([[x / 10, x / 10 + .02] for x in range(1, 70)],
                                    self.rate, len(self.original))
        self.assertEqual(len(many), 69)
        for _ in range(12):
            self.project.add_track(self.path, self.regions)
        self.assertEqual(len(self.project.tracks), 13)

    def test_wrong_original_and_changed_channel_are_rejected(self):
        """A wrong reference or mismatch in a single channel cannot be accepted."""
        wrong = self.root / "wrong.wav"
        sf.write(wrong, -self.original, self.rate, subtype="DOUBLE")
        project = Project(load_audio(wrong))
        track = project.add_track(self.path, self.regions)
        with self.assertRaises(AlignmentError):
            project.accept(track.id, 0)
        samples = self.original.copy()
        samples[:, 1] += .001
        sf.write(self.root / "different.wav", samples, self.rate, subtype="DOUBLE")
        track = self.project.add_track(self.root / "different.wav", self.regions)
        with self.assertRaises(AlignmentError):
            self.project.accept(track.id, 0)

    def test_periodic_ambiguous_alignment_is_rejected(self):
        """Several identical waveform periods cannot be silently treated as certain."""
        t = np.arange(len(self.original)) / self.rate
        tone = np.column_stack((np.sin(2 * np.pi * 100 * t),) * 2)
        sf.write(self.root / "tone.wav", tone, self.rate, subtype="DOUBLE")
        project = Project(load_audio(self.root / "tone.wav"))
        track = project.add_track(self.root / "tone.wav", self.regions)
        with self.assertRaises(AlignmentError):
            project.accept(track.id, 0)

    def test_project_save_open_and_changed_input(self):
        """Project reopens reproducibly and refuses externally modified sources."""
        self.project.accept(self.track.id, 0)
        path = self.root / "project.json"
        save_project(self.project, path)
        loaded = open_project(path)
        np.testing.assert_array_equal(loaded.master(), self.project.master())
        with self.path.open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaises(ValueError):
            open_project(path)
        with self.assertRaises(ValueError):
            self.project.accept(self.track.id, 1)

    def test_export_round_trip_and_never_overwrite_input(self):
        """Float64 output round-trips without quantizing unchanged samples."""
        self.project.accept(self.track.id, 0)
        destination = self.root / "master.wav"
        export_wav(destination, self.project.master(), self.rate, [self.original_path, self.path])
        np.testing.assert_array_equal(load_audio(destination).samples, self.project.master())
        with self.assertRaises(ValueError):
            export_wav(self.path, self.project.master(), self.rate, [self.path])

    def test_metadata_import_and_format_validation(self):
        """Read the actual ACE-Step regions format and reject invalid inputs."""
        meta = self.root / "meta.json"
        meta.write_text(json.dumps({"repainting_regions": [[2, 2.5], [5, 5.5]]}))
        self.assertEqual(load_metadata(meta, self.rate, len(self.original))[0], self.regions)
        with self.assertRaises(ValueError):
            regions_from_seconds([[2, 3], [2.5, 4]], self.rate, len(self.original))
        sf.write(self.root / "mono.wav", self.original[:, 0], self.rate, subtype="DOUBLE")
        with self.assertRaises(ValueError):
            self.project.add_track(self.root / "mono.wav")

    def test_two_masks_same_generation(self):
        """Two non-overlapping masks of one generation can both be accepted."""
        self.project.accept(self.track.id, 0)
        self.project.accept(self.track.id, 1)
        self.assertEqual(len(self.project.edits), 2)

    def test_short_mask_and_end_of_track(self):
        """Short masks work with sufficient anchors; an end mask fails safely."""
        short = (Region(2 * self.rate, 2 * self.rate + 8),)
        path = self.root / "short.wav"
        self._write_generation(path, short)
        track = self.project.add_track(path, short)
        self.project.accept(track.id, 0)
        tail = self.project.add_track(self.path, (Region(len(self.original) - 1000, len(self.original)),))
        with self.assertRaises(AlignmentError):
            self.project.accept(tail.id, 0)

    def test_missing_file_and_stale_edit_history(self):
        """Missing files fail restoration; changed settings can clear stale history."""
        self.project.accept(self.track.id, 0)
        self.project.undo()
        self.assertTrue(self.project.invalidate_history_for(self.track.id))
        self.assertFalse(self.project.redo_stack)
        path = self.root / "missing.rcproj"
        save_project(self.project, path)
        self.path.unlink()
        with self.assertRaises(OSError):
            open_project(path)

    def test_edge_mask_refused(self):
        """A repaint touching the recording start has no safe two-sided anchors."""
        track = self.project.add_track(self.path, (Region(0, 1000),))
        with self.assertRaises(AlignmentError):
            self.project.accept(track.id, 0)


class ControlledSamplesTest(unittest.TestCase):
    """Verify the implementation against the real ACE-Step controlled corpus."""

    def test_real_balanced_repaint(self):
        """A controlled 48 kHz stereo generation passes direct safe insertion."""
        root = Path(os.environ.get("REPAINT_COMPOSER_RESEARCH", "/nonexistent")) / "controlled_v1"
        if not (root / "case_01/manifest.json").exists():
            self.skipTest("Controlled corpus is not installed on this machine")
        manifest = json.loads((root / "case_01/manifest.json").read_text())
        project = Project(load_audio(root / "original.wav"))
        track = project.add_track(root / "case_01" / Path(manifest["audio_path"]).name)
        track.regions, track.metadata = load_metadata(root / "case_01/manifest.json", track.audio.rate,
                                                     len(track.audio.samples))
        edit = project.accept(track.id, 0)
        self.assertEqual(edit.offset, 0)
        master = project.master()
        np.testing.assert_array_equal(master[:edit.start], project.original.samples[:edit.start])
        np.testing.assert_array_equal(master[edit.end:], project.original.samples[edit.end:])

    def test_all_controlled_balanced_variants(self):
        """All 18 controlled balanced outputs pass an isolated repaint check."""
        parent = Path(os.environ.get("REPAINT_COMPOSER_RESEARCH", "/nonexistent"))
        if not (parent / "controlled_v1/case_01/manifest.json").exists():
            self.skipTest("Controlled corpus is not installed on this machine")
        for trial in ("controlled_v1", "controlled_v2", "controlled_v3"):
            root = parent / trial
            for case in (0, 1, 2, 5, 6, 7):
                manifest = root / f"case_{case:02d}/manifest.json"
                with self.subTest(trial=trial, case=case):
                    data = json.loads(manifest.read_text())
                    project = Project(load_audio(root / "original.wav"))
                    audio_path = manifest.parent / Path(data["audio_path"]).name
                    track = project.add_track(audio_path)
                    track.regions, track.metadata = load_metadata(manifest, track.audio.rate,
                                                                 len(track.audio.samples))
                    edit = project.accept(track.id, 0)
                    self.assertEqual(edit.offset, 0)
                    master = project.master()
                    np.testing.assert_array_equal(master[:edit.start], project.original.samples[:edit.start])
                    np.testing.assert_array_equal(master[edit.end:], project.original.samples[edit.end:])

    def test_controlled_aggressive_is_not_silently_accepted(self):
        """Six known aggressive examples fail the exact direct-transfer guards."""
        parent = Path(os.environ.get("REPAINT_COMPOSER_RESEARCH", "/nonexistent"))
        if not (parent / "controlled_v1/case_03/manifest.json").exists():
            self.skipTest("Controlled corpus is not installed on this machine")
        for trial in ("controlled_v1", "controlled_v2", "controlled_v3"):
            root = parent / trial
            for case in (3, 4):
                manifest = root / f"case_{case:02d}/manifest.json"
                with self.subTest(trial=trial, case=case):
                    data = json.loads(manifest.read_text())
                    audio_path = manifest.parent / Path(data["audio_path"]).name
                    project = Project(load_audio(root / "original.wav"))
                    track = project.add_track(audio_path)
                    track.regions, track.metadata = load_metadata(manifest, track.audio.rate,
                                                                 len(track.audio.samples))
                    with self.assertRaises(AlignmentError):
                        project.accept(track.id, 0)
                    self.assertFalse(project.edits)


if __name__ == "__main__":
    unittest.main()
