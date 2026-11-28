"""Read verified ACE-Step multi-mask metadata and user-supplied regions."""

import json
import math
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Region:
    """Half-open repaint interval in samples on the generation timeline."""

    start: int
    end: int


def regions_from_seconds(values: list, rate: int, frames: int) -> tuple[Region, ...]:
    """Validate non-overlapping time intervals and convert them to sample positions."""
    result = []
    for value in values:
        if len(value) != 2:
            raise ValueError("An interval must contain a start and end.")
        a, b = map(float, value)
        if not math.isfinite(a) or not math.isfinite(b):
            raise ValueError("Interval boundaries must be finite numbers.")
        start, end = round(a * rate), round(b * rate)
        if start < 0 or end <= start or end > frames:
            raise ValueError("The mask interval is empty or outside the generation.")
        result.append(Region(start, end))
    result.sort(key=lambda item: item.start)
    if not result or any(a.end > b.start for a, b in zip(result, result[1:])):
        raise ValueError("Masks must be nonempty and must not overlap.")
    return tuple(result)


def parse_metadata(data: dict, rate: int, frames: int) -> tuple[tuple[Region, ...], dict]:
    """Validate decoded ACE-Step result metadata or a controlled manifest."""
    params = data.get("params", data)
    values = params.get("repainting_regions") or data.get("regions_s")
    if not values:
        start, end = params.get("repainting_start"), params.get("repainting_end")
        if start is None or end is None or float(end) < 0:
            raise ValueError("Metadata contains no valid repaint boundaries.")
        values = [[start, end]]
    return regions_from_seconds(values, rate, frames), params


def load_metadata(path: str | Path, rate: int, frames: int) -> tuple[tuple[Region, ...], dict]:
    """Read ACE-Step result JSON or controlled generation manifest."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return parse_metadata(data, rate, frames)
