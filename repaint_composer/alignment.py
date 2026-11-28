"""Conservative sample alignment against ORIGINAL using Repaint Align's NCC."""

import numpy as np

from .align_core import align
from .metadata import Region


class AlignmentError(ValueError):
    """Indicate that the requested alignment cannot be established safely."""


def _candidates(length: int, rate: int, regions: tuple[Region, ...], chosen: Region,
                reference_length: int, offset: int) -> tuple[list[int], list[int]]:
    """Find mask-free anchor windows on either side of the selected region."""
    width, step, guard = round(.8 * rate), max(1, round(.1 * rate)), round(.075 * rate)
    valid = []
    for start in range(0, length - width + 1, step):
        end = start + width
        if start + offset < 0 or end + offset > reference_length:
            continue
        if any(start < item.end + guard and end > item.start - guard for item in regions):
            continue
        valid.append(start)
    return ([x for x in reversed(valid) if x + width <= chosen.start],
            [x for x in valid if x >= chosen.end])


def _measure(original: np.ndarray, target: np.ndarray, rate: int, start: int,
             width: int, offset: int) -> int:
    """Estimate one anchor shift and reject weak, periodic, or bounded peaks."""
    try:
        result = align(original[start + offset:start + offset + width],
                       target[start:start + width], rate, max_ms=100, candidates=5)
    except ValueError as exc:
        raise AlignmentError(f"Invalid anchor: {exc}") from exc
    if result.warnings or result.ncc < .98:
        raise AlignmentError("Ambiguous or weak anchor match.")
    return offset + result.correction_samples


def align_region(original: np.ndarray, target: np.ndarray, rate: int,
                 regions: tuple[Region, ...], selected: Region, approximate: int,
                 user_anchor: Region | None = None) -> int:
    """Return the target-to-original correction after two agreeing anchors.

    Positive samples place the generation later on ORIGINAL. The user anchor, if
    provided, is in generation time; another independent anchor is still required.
    """
    width = round(.8 * rate)
    left, right = _candidates(len(target), rate, regions, selected, len(original), approximate)
    if user_anchor is not None:
        start = user_anchor.start
        if (user_anchor.end - start < width or start + approximate < 0
                or start + approximate + width > len(original)
                or start + width > len(target)
                or any(start < r.end and start + width > r.start for r in regions)):
            raise AlignmentError("The anchor must be at least 0.8 seconds long and not overlap masks.")
        alternatives = [x for x in left + right if abs(x - start) >= width]
        if not alternatives:
            raise AlignmentError("A second independent anchor was not found.")
        anchors = (start, alternatives[0])
    else:
        if not left or not right:
            raise AlignmentError("Independent anchors before and after the mask were not found.")
        anchors = (left[0], right[0])
    shifts = [_measure(original, target, rate, start, width, approximate) for start in anchors]
    if shifts[0] != shifts[1]:
        raise AlignmentError("The left and right anchors give different offsets.")
    return shifts[0]
