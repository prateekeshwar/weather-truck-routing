"""Per-route risk summary: miles at each risk level and mile-weighted average."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

from .risk import Risk


def attribute_miles(marks: Sequence[float]) -> list[float]:
    """Miles each checkpoint is responsible for.

    A checkpoint owns the stretch halfway to its neighbours, so the values sum
    exactly to the route length (marks[-1] - marks[0]).
    """
    n = len(marks)
    if n == 0:
        return []
    if n == 1:
        return [0.0]
    out = []
    for i in range(n):
        left = marks[i] if i == 0 else (marks[i - 1] + marks[i]) / 2
        right = marks[i] if i == n - 1 else (marks[i] + marks[i + 1]) / 2
        out.append(right - left)
    return out


@dataclass(frozen=True)
class RouteScore:
    miles_by_risk: dict[Risk, float] = field(default_factory=dict)
    unknown_miles: float = 0.0       # stretches with no weather data
    avg_risk: float = 0.0            # mile-weighted, 0 (Low) .. 4 (No Travel)
    max_risk: Optional[Risk] = None

    def miles(self, risk: Risk) -> float:
        return self.miles_by_risk.get(risk, 0.0)


def score_route(marks: Sequence[float], risks: Sequence[Optional[Risk]]) -> RouteScore:
    """`risks[i]` is None when weather for checkpoint i is unavailable."""
    if len(marks) != len(risks):
        raise ValueError("marks and risks must have the same length")
    miles = attribute_miles(marks)
    by_risk: dict[Risk, float] = {r: 0.0 for r in Risk}
    unknown = 0.0
    weighted = 0.0
    known = 0.0
    worst: Optional[Risk] = None
    for m, r in zip(miles, risks):
        if r is None:
            unknown += m
            continue
        by_risk[r] += m
        weighted += m * int(r)
        known += m
        worst = r if worst is None else max(worst, r)
    avg = weighted / known if known > 0 else 0.0
    return RouteScore(by_risk, unknown, avg, worst)
