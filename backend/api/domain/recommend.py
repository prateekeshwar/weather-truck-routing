"""Route ranking. Strict lexicographic order, not a weighted score.

Spec priority: fewest Severe miles, fewest High miles, lowest average risk,
shortest time. Assumption (documented in README): a route with No Travel
miles must never beat one without, so No Travel miles are compared first.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .risk import Risk
from .scoring import RouteScore

# Miles/ratings closer than this are treated as equal, so float noise can't
# decide a ranking that should fall through to the next criterion.
MILE_EPS = 0.05
AVG_DECIMALS = 2


@dataclass(frozen=True)
class RouteCandidate:
    route_id: str
    name: str
    duration_s: float
    score: RouteScore


def _q(miles: float) -> float:
    """Quantise miles so near-equal values compare equal."""
    return round(round(miles / MILE_EPS) * MILE_EPS, 4)


def rank_key(c: RouteCandidate) -> tuple:
    s = c.score
    return (
        _q(s.miles(Risk.NO_TRAVEL)),
        _q(s.miles(Risk.SEVERE)),
        _q(s.miles(Risk.HIGH)),
        round(s.avg_risk, AVG_DECIMALS),
        round(c.duration_s),
    )


_CRITERIA = ["No Travel miles", "Severe miles", "High miles", "average risk", "travel time"]


def _fmt(idx: int, c: RouteCandidate) -> str:
    s = c.score
    if idx == 0:
        return f"{s.miles(Risk.NO_TRAVEL):.1f}"
    if idx == 1:
        return f"{s.miles(Risk.SEVERE):.1f}"
    if idx == 2:
        return f"{s.miles(Risk.HIGH):.1f}"
    if idx == 3:
        return f"{s.avg_risk:.2f}"
    return f"{c.duration_s / 3600:.2f} h"


@dataclass(frozen=True)
class Ranking:
    order: list[str]                 # route_ids, best first
    ranks: dict[str, int]            # route_id -> 1-based rank
    recommended_id: str
    reasons: list[str]               # human-readable, for the UI


def rank_routes(candidates: Sequence[RouteCandidate]) -> Ranking:
    if not candidates:
        raise ValueError("No routes to rank")
    ordered = sorted(candidates, key=rank_key)  # stable: input order breaks exact ties
    best = ordered[0]
    reasons: list[str] = []

    if len(ordered) == 1:
        reasons.append("Only one route was available.")
    for other in ordered[1:]:
        kb, ko = rank_key(best), rank_key(other)
        for i, (a, b) in enumerate(zip(kb, ko)):
            if a != b:
                reasons.append(
                    f"vs {other.name}: lower {_CRITERIA[i]} "
                    f"({_fmt(i, best)} vs {_fmt(i, other)})"
                )
                break
        else:
            reasons.append(f"vs {other.name}: identical on all criteria; listed first")

    ranks = {c.route_id: i + 1 for i, c in enumerate(ordered)}
    return Ranking([c.route_id for c in ordered], ranks, best.route_id, reasons)
