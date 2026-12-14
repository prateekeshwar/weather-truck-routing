"""Weather risk classification. Pure Python: no Django, no I/O.

Thresholds come straight from the assignment table.

Boundary conventions (documented in the README):
  * Wind:  Moderate 25-34, High 35-44, Severe 45-54, No Travel >= 55.
           Lower bound inclusive, upper bound exclusive.
  * Rain:  Low <0.10, Moderate 0.10-0.25, High 0.25-0.50, Severe 0.50-1.00,
           No Travel > 1.00.  A shared edge (e.g. exactly 0.25) belongs to the
           HIGHER band; exactly 1.00 is still Severe (spec says "> 1.00").
  * Snow:  same pattern: Severe 2.0-3.0 inclusive, No Travel > 3.0.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Optional


class Risk(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return self.name.replace("_", " ").title()


def wind_risk(mph: float) -> Risk:
    if mph >= 55:
        return Risk.NO_TRAVEL
    if mph >= 45:
        return Risk.SEVERE
    if mph >= 35:
        return Risk.HIGH
    if mph >= 25:
        return Risk.MODERATE
    return Risk.LOW


def rain_risk(in_per_hr: float) -> Risk:
    if in_per_hr > 1.00:
        return Risk.NO_TRAVEL
    if in_per_hr >= 0.50:
        return Risk.SEVERE
    if in_per_hr >= 0.25:
        return Risk.HIGH
    if in_per_hr >= 0.10:
        return Risk.MODERATE
    return Risk.LOW


def snow_risk(in_per_hr: float) -> Risk:
    if in_per_hr > 3.0:
        return Risk.NO_TRAVEL
    if in_per_hr >= 2.0:
        return Risk.SEVERE
    if in_per_hr >= 1.0:
        return Risk.HIGH
    if in_per_hr >= 0.5:
        return Risk.MODERATE
    return Risk.LOW


def apply_load_rules(
    wind_mph: float, load_lb: float, base: Risk
) -> tuple[Risk, Optional[str]]:
    """Escalate risk using wind + load weight. Never lowers risk.

    Returns (risk, rule_text_or_None).
    """
    if wind_mph >= 55:
        return max(base, Risk.NO_TRAVEL), "Wind >= 55 mph: No Travel for any load"
    if 45 <= wind_mph < 55 and load_lb > 30_000:
        return (
            max(base, Risk.NO_TRAVEL),
            "Wind 45-54 mph with load > 30,000 lb: No Travel",
        )
    if 35 <= wind_mph < 45 and load_lb > 40_000:
        return (
            max(base, Risk.SEVERE),
            "Wind 35-44 mph with load > 40,000 lb: at least Severe",
        )
    return base, None


@dataclass(frozen=True)
class Assessment:
    risk: Risk
    wind_risk: Risk
    rain_risk: Risk
    snow_risk: Risk
    load_rule: Optional[str]  # text of the load rule that escalated risk, if any


def assess(
    wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lb: float
) -> Assessment:
    """Final checkpoint risk = max(wind, rain, snow), then load rules."""
    w, r, s = wind_risk(wind_mph), rain_risk(rain_in_hr), snow_risk(snow_in_hr)
    base = max(w, r, s)
    final, rule = apply_load_rules(wind_mph, load_lb, base)
    # Only report the rule if it actually changed the outcome.
    if final == base:
        rule = None
    return Assessment(final, w, r, s, rule)
