"""Cached multiresolution min/max waveform envelopes for timeline rendering."""

import numpy as np


class Waveform:
    """Cache peak envelopes at progressively coarser time resolutions."""

    def __init__(self, audio: np.ndarray, block: int = 256):
        """Build a compact hierarchy of extrema without altering audio samples."""
        starts = np.arange(0, len(audio), block)
        low = np.minimum.reduceat(np.min(audio, axis=1), starts)
        high = np.maximum.reduceat(np.max(audio, axis=1), starts)
        self.levels = [(block, low, high)]
        while len(low) > 2:
            starts = np.arange(0, len(low), 4)
            low, high = np.minimum.reduceat(low, starts), np.maximum.reduceat(high, starts)
            block *= 4
            self.levels.append((block, low, high))

    def peaks(self, start: int, end: int) -> tuple[float, float]:
        """Return cached extrema covering the requested sample interval."""
        width = max(1, end - start)
        block, low, high = self.levels[0]
        for level in self.levels[1:]:
            if level[0] > width:
                break
            block, low, high = level
        a, b = max(0, start // block), min(len(low), (end + block - 1) // block)
        if a >= b:
            return 0.0, 0.0
        return float(np.min(low[a:b])), float(np.max(high[a:b]))

    def visible(self, first_x: int, last_x: int, rate: int, scale: float, offset: int):
        """Return vectorized extrema for the visible horizontal pixel columns."""
        xs = np.arange(first_x, last_x, dtype=np.int64)
        starts = (xs / scale * rate).astype(np.int64) - offset
        ends = ((xs + 1) / scale * rate).astype(np.int64) - offset
        width = max(1, int(rate / scale))
        block, low, high = self.levels[0]
        for level in self.levels[1:]:
            if level[0] > width:
                break
            block, low, high = level
        first = np.floor_divide(starts, block)
        last = np.floor_divide(np.maximum(starts + 1, ends) + block - 1, block)
        lo = np.full(len(xs), np.inf)
        hi = np.full(len(xs), -np.inf)
        for delta in range(int(np.max(last - first, initial=0))):
            index = first + delta
            valid = (index >= 0) & (index < len(low)) & (index < last)
            lo[valid] = np.minimum(lo[valid], low[index[valid]])
            hi[valid] = np.maximum(hi[valid], high[index[valid]])
        return np.where(np.isfinite(lo), lo, 0), np.where(np.isfinite(hi), hi, 0)


def build_cache(project):
    """Build all track envelopes in a worker, returning the master audio too."""
    master = project.master()
    cache = {"original": Waveform(project.original.samples), "master": Waveform(master)}
    cache.update({track.id: Waveform(track.audio.samples) for track in project.tracks})
    return master, cache
