"""Load lossless WAV/FLAC and export exact floating-point masters safely."""

import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf


@dataclass(frozen=True)
class Audio:
    """Immutable description and in-memory samples of one lossless audio file."""

    path: Path
    samples: np.ndarray
    rate: int
    sha256: str


def file_hash(path: Path) -> str:
    """Return the SHA-256 digest of the bytes at *path*."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_audio(path: str | Path) -> Audio:
    """Load finite mono/stereo WAV/FLAC into float64 without resampling or normalization."""
    path = Path(path).expanduser().resolve(strict=True)
    info = sf.info(path)
    if info.format not in ("WAV", "WAVEX", "RF64", "FLAC"):
        raise ValueError("Only WAV and FLAC are supported.")
    if info.channels not in (1, 2) or info.samplerate <= 0 or info.frames <= 0:
        raise ValueError("Audio must be nonempty and have one or two channels.")
    before = file_hash(path)
    samples, rate = sf.read(path, dtype="float64", always_2d=True)
    after = file_hash(path)
    if before != after:
        raise ValueError("The audio file changed while being read.")
    if len(samples) != info.frames:
        raise ValueError("The audio file was not read completely; try loading it again.")
    if not np.isfinite(samples).all():
        raise ValueError("Audio contains invalid values.")
    samples.setflags(write=False)
    return Audio(path, samples, rate, after)


def check_compatible(original: Audio, other: Audio) -> None:
    """Reject differing channel counts and sample rates without conversion."""
    if original.rate != other.rate or original.samples.shape[1] != other.samples.shape[1]:
        raise ValueError("Sample rates and channel counts must match.")


def export_wav(path: str | Path, samples: np.ndarray, rate: int, inputs: list[Path]) -> None:
    """Atomically export IEEE float64 WAV without overwriting any input file."""
    path = Path(path).expanduser().resolve()
    if path.suffix.lower() != ".wav":
        raise ValueError("Choose a WAV file for export.")
    for source in inputs:
        if path == source.resolve() or (path.exists() and os.path.samefile(path, source)):
            raise ValueError("Source audio cannot be overwritten.")
    if not np.isfinite(samples).all():
        raise ValueError("Invalid samples cannot be exported.")
    fd, name = tempfile.mkstemp(prefix=".repaint-", suffix=".wav", dir=path.parent)
    os.close(fd)
    try:
        sf.write(name, samples, rate, format="WAV", subtype="DOUBLE")
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)
