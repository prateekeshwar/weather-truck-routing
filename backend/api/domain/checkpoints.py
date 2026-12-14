"""Checkpoint sampling along a route, with truck ETA at each checkpoint."""
from __future__ import annotations

import bisect
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, Sequence

from .geo import Coord, cumulative_miles, interpolate


@dataclass(frozen=True)
class Checkpoint:
    index: int
    mile: float          # miles from origin along the route geometry
    lon: float
    lat: float
    elapsed_s: float     # driving seconds from departure
    eta: datetime        # departure + elapsed (timezone-aware)


def _elapsed_at_vertices(
    cum_miles: Sequence[float],
    total_duration_s: float,
    segment_durations_s: Optional[Sequence[float]],
) -> list[float]:
    """Cumulative driving seconds at every vertex.

    Prefers the router's per-segment durations (Mapbox `annotations=duration`),
    rescaled so they sum exactly to the route's total duration. Falls back to
    distance-proportional time when annotations are missing or unusable.
    """
    n = len(cum_miles)
    if segment_durations_s and len(segment_durations_s) == n - 1:
        total = float(sum(segment_durations_s))
        if total > 0:
            scale = total_duration_s / total
            out = [0.0]
            for d in segment_durations_s:
                out.append(out[-1] + d * scale)
            return out
    total_miles = cum_miles[-1] or 1.0
    return [total_duration_s * m / total_miles for m in cum_miles]


def sample_checkpoints(
    coords: Sequence[Coord],
    total_duration_s: float,
    departure: datetime,
    interval_miles: float,
    segment_durations_s: Optional[Sequence[float]] = None,
) -> list[Checkpoint]:
    """Checkpoints at mile 0, every `interval_miles`, and the destination.

    `departure` must be timezone-aware so ETAs are unambiguous.
    """
    if len(coords) < 2:
        raise ValueError("A route needs at least two coordinates")
    if interval_miles <= 0:
        raise ValueError("interval_miles must be positive")
    if departure.tzinfo is None:
        raise ValueError("departure must be timezone-aware")

    cum = cumulative_miles(coords)
    total = cum[-1]
    elapsed_v = _elapsed_at_vertices(cum, total_duration_s, segment_durations_s)

    marks: list[float] = []
    m = 0.0
    while m < total - 1e-9:
        marks.append(m)
        m += interval_miles
    marks.append(total)  # always include the destination
    # Avoid a destination checkpoint practically on top of the previous one.
    if len(marks) >= 2 and marks[-1] - marks[-2] < 1e-6:
        marks.pop(-2)

    result: list[Checkpoint] = []
    for i, mile in enumerate(marks):
        j = bisect.bisect_right(cum, mile) - 1
        j = min(max(j, 0), len(coords) - 2)
        seg_len = cum[j + 1] - cum[j]
        t = 0.0 if seg_len <= 0 else min(max((mile - cum[j]) / seg_len, 0.0), 1.0)
        lon, lat = interpolate(coords[j], coords[j + 1], t)
        elapsed = elapsed_v[j] + (elapsed_v[j + 1] - elapsed_v[j]) * t
        result.append(
            Checkpoint(i, mile, lon, lat, elapsed, departure + timedelta(seconds=elapsed))
        )
    return result
