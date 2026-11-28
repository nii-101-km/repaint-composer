"""Discover ACE-Step repaint outputs linked to a cryptographically verified source."""

import json
import time
from dataclasses import dataclass
from pathlib import Path

from .audio import Audio, file_hash, load_audio
from .metadata import Region, parse_metadata


@dataclass(frozen=True)
class ScanMatch:
    """A complete, verified output and the mask metadata from its sidecar."""

    audio: Audio
    regions: tuple[Region, ...]
    metadata: dict


def scan_outputs(folder: Path, source_path: Path, source_hash: str, rate: int,
                 channels: int, known_paths: set[Path], known_hashes: set[str],
                 minimum_age: float = 5.0) -> tuple[list[ScanMatch], int]:
    """Find stable new WAV/FLAC outputs whose recorded source has the same SHA-256.

    Missing source files and incomplete outputs are skipped; filenames alone are
    never considered proof of identity. The return count indicates candidates
    whose recorded source was unavailable and could not be verified.
    """
    folder, source_path = Path(folder), Path(source_path)
    if not folder.is_dir():
        raise ValueError("ACE-Step results folder is unavailable.")
    try:
        if file_hash(source_path) != source_hash:
            raise ValueError("The scan source has changed. Select it again.")
    except OSError as exc:
        raise ValueError("The scan source is unavailable. Select it again.") from exc
    source_digests = {source_path.resolve(): source_hash}
    known_paths = {Path(path).resolve() for path in known_paths}
    known_hashes = set(known_hashes)
    found, unverifiable = [], 0
    for sidecar in sorted(folder.rglob("*.json")):
        try:
            if time.time() - sidecar.stat().st_mtime < minimum_age:
                continue
            candidates = [sidecar.with_suffix(ext) for ext in (".flac", ".wav")]
            audio_path = next((path for path in candidates if path.is_file()), None)
            if audio_path is None or audio_path.resolve() in known_paths:
                continue
            if time.time() - audio_path.stat().st_mtime < minimum_age:
                continue
            raw_metadata = sidecar.read_bytes()
            data = json.loads(raw_metadata)
            if not isinstance(data, dict) or data.get("task_type") != "repaint":
                continue
            recorded = data.get("src_audio")
            if not isinstance(recorded, str) or not recorded:
                continue
            source = Path(recorded).expanduser().resolve()
            if not source.is_file():
                if source.name == source_path.name:
                    unverifiable += 1
                continue
            if source not in source_digests:
                source_digests[source] = file_hash(source)
            if source_digests[source] != source_hash:
                continue
            audio = load_audio(audio_path)
            if audio.rate != rate or audio.samples.shape[1] != channels:
                continue
            regions, metadata = parse_metadata(data, audio.rate, len(audio.samples))
            if sidecar.read_bytes() != raw_metadata:
                continue
            if audio.sha256 in known_hashes:
                continue
            known_hashes.add(audio.sha256)
            known_paths.add(audio.path)
            found.append(ScanMatch(audio, regions, metadata))
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            # Files can still be in flight; a later scan will retry them.
            continue
    return found, unverifiable
