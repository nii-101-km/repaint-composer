"""Atomic JSON project persistence with source hashes and edit revalidation."""

import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path

from .audio import load_audio
from .metadata import Region
from .project import Edit, Project


def _region(value: dict, frames: int) -> Region:
    """Validate one saved half-open sample interval."""
    a, b = value["start"], value["end"]
    if type(a) is not int or type(b) is not int or not 0 <= a < b <= frames:
        raise ValueError("Invalid interval in project.")
    return Region(a, b)


def save_project(project: Project, path: str | Path) -> None:
    """Atomically save project JSON after checking all source hashes."""
    project.verify_sources()
    path = Path(path).expanduser().resolve()
    inputs = [project.original.path, *(item.audio.path for item in project.tracks)]
    if any(path == item.resolve() or (path.exists() and os.path.samefile(path, item)) for item in inputs):
        raise ValueError("A project cannot overwrite source audio.")
    payload = {"version": 1, "original": {"path": str(project.original.path), "sha256": project.original.sha256},
               "context_seconds": project.context_seconds,
               "scan_source": {"path": str(project.scan_source_path),
                               "sha256": project.scan_source_sha256, "offset": project.scan_offset},
               "scan_ignored": sorted(project.scan_ignored),
               "tracks": [{"id": t.id, "name": t.name, "path": str(t.audio.path),
                           "sha256": t.audio.sha256, "regions": [asdict(r) for r in t.regions],
                           "approximate": t.approximate, "cached_offset": t.cached_offset,
                           "anchor": asdict(t.anchor) if t.anchor else None, "metadata": t.metadata}
                          for t in project.tracks],
               "edits": [asdict(item) for item in project.edits]}
    fd, temporary = tempfile.mkstemp(prefix=".repaint-project-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def open_project(path: str | Path) -> Project:
    """Open a project only after validating file hashes and recomputing each edit."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("version") != 1:
        raise ValueError("Unsupported project version.")
    original = load_audio(data["original"]["path"])
    if original.sha256 != data["original"]["sha256"]:
        raise ValueError("The original has changed since the project was saved.")
    project = Project(original)
    context = float(data.get("context_seconds", 2.0))
    if not 0 <= context <= 60:
        raise ValueError("Invalid playback context.")
    project.context_seconds = context
    scan_source = data.get("scan_source")
    if scan_source:
        project.scan_source_path = Path(scan_source["path"])
        project.scan_source_sha256 = str(scan_source["sha256"])
        project.scan_offset = int(scan_source["offset"])
    seen = set()
    for entry in data["tracks"]:
        track = project.add_track(entry["path"])
        if track.audio.sha256 != entry["sha256"]:
            raise ValueError(f"Generation has changed: {track.audio.path}")
        if not isinstance(entry["id"], str) or entry["id"] in seen:
            raise ValueError("Duplicate track identifier.")
        seen.add(entry["id"])
        track.id, track.name = entry["id"], str(entry["name"])
        track.regions = tuple(_region(x, len(track.audio.samples)) for x in entry["regions"])
        if tuple(sorted(track.regions, key=lambda r: r.start)) != track.regions or any(
                a.end > b.start for a, b in zip(track.regions, track.regions[1:])):
            raise ValueError("Project masks overlap or are out of order.")
        track.approximate = int(entry["approximate"])
        track.cached_offset = entry.get("cached_offset")
        track.anchor = _region(entry["anchor"], len(track.audio.samples)) if entry.get("anchor") else None
        track.metadata = entry.get("metadata", {})
    project.scan_ignored = set(data.get("scan_ignored", []))
    for saved in data["edits"]:
        expected = Edit(**saved)
        track = project.track(expected.track_id)
        track.cached_offset = expected.offset
        actual = project.prepare_edit(expected.track_id, expected.region_index)
        if (actual.track_id, actual.region_index, actual.start, actual.end, actual.offset) != (
                expected.track_id, expected.region_index, expected.start, expected.end, expected.offset):
            raise ValueError("A saved edit no longer passes the safety check.")
        if "checks" in saved and actual.checks != expected.checks:
            raise ValueError("Saved checks no longer match the current results.")
        project.edits.append(actual)
    return project
