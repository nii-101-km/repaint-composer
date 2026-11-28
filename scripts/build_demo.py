"""Build an unedited local demo project from the separately generated WAVs."""

from pathlib import Path

from repaint_composer.audio import load_audio
from repaint_composer.metadata import load_metadata
from repaint_composer.project import Project
from repaint_composer.storage import save_project


def main():
    """Link the original and three five-mask generations without copying audio."""
    root = Path(__file__).resolve().parents[1] / "demo"
    project = Project(load_audio(root / "audio/original.wav"))
    for index, label in ((1, "REPAINT A"), (2, "REPAINT B"), (6, "REPAINT C")):
        manifest = root / f"audio/case_{index:02d}/manifest.json"
        candidates = list(manifest.parent.glob("*.wav"))
        if len(candidates) != 1:
            raise ValueError(f"Expected exactly one WAV in {manifest.parent}")
        track = project.add_track(candidates[0])
        track.name = label
        track.regions, track.metadata = load_metadata(manifest, track.audio.rate, len(track.audio.samples))
    save_project(project, root / "demo.rcproj")
    print("Demo project created:", root / "demo.rcproj")


if __name__ == "__main__":
    main()
