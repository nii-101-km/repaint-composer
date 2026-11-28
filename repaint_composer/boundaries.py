"""Find sample-identical stereo anchors surrounding a complete repaint."""

import numpy as np

from .alignment import AlignmentError
from .metadata import Region


def _runs(equal: np.ndarray, width: int) -> np.ndarray:
    """Return starts of windows containing *width* consecutive matching frames."""
    if len(equal) < width:
        return np.array([], dtype=int)
    bad = np.r_[0, np.cumsum(~equal, dtype=np.int64)]
    return np.flatnonzero(bad[width:] - bad[:-width] == 0)


def safe_boundaries(original: np.ndarray, target: np.ndarray, rate: int,
                    regions: tuple[Region, ...], chosen: Region, offset: int) -> tuple[int, int]:
    """Return half-open original coordinates anchored by 20 ms exact windows.

    Both channels must match exactly. Search is limited to 0.5 s and does not
    cross another mask; no tolerance, resampling or extra crossfade is applied.
    """
    index = regions.index(chosen)
    previous = regions[index - 1].end if index else 0
    following = regions[index + 1].start if index + 1 < len(regions) else len(target)
    reach, width = round(.5 * rate), max(2, round(.02 * rate))
    low = max(previous, chosen.start - reach, -offset, 0)
    high = min(following, chosen.end + reach, len(target), len(original) - offset)
    if low >= chosen.start or high <= chosen.end or chosen.end + offset > len(original):
        raise AlignmentError("Not enough audio around the mask for a safe splice.")
    equal = np.all(target[low:high] == original[low + offset:high + offset], axis=1)
    left = _runs(equal[:chosen.start - low], width)
    right = _runs(equal[chosen.end - low:], width)
    if not len(left) or not len(right):
        raise AlignmentError("No 20 ms exact match in both channels was found on each side of the mask.")
    start = low + int(left[-1]) + width - 1
    end = chosen.end + int(right[0]) + 1
    return start + offset, end + offset
