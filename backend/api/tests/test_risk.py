import pytest

from api.domain.risk import (
    Risk, assess, apply_load_rules, rain_risk, snow_risk, wind_risk,
)

L, M, H, S, N = Risk.LOW, Risk.MODERATE, Risk.HIGH, Risk.SEVERE, Risk.NO_TRAVEL


@pytest.mark.parametrize("mph,expected", [
    (0, L), (24.9, L), (25, M), (34.9, M), (35, H), (44.9, H),
    (45, S), (54.9, S), (55, N), (80, N),
])
def test_wind_boundaries(mph, expected):
    assert wind_risk(mph) == expected


@pytest.mark.parametrize("v,expected", [
    (0, L), (0.099, L), (0.10, M), (0.249, M), (0.25, H), (0.499, H),
    (0.50, S), (1.00, S), (1.001, N), (3, N),
])
def test_rain_boundaries(v, expected):
    assert rain_risk(v) == expected


@pytest.mark.parametrize("v,expected", [
    (0, L), (0.499, L), (0.5, M), (0.999, M), (1.0, H), (1.999, H),
    (2.0, S), (3.0, S), (3.001, N), (6, N),
])
def test_snow_boundaries(v, expected):
    assert snow_risk(v) == expected


# ---- load rules -----------------------------------------------------------
def test_wind_55_is_no_travel_for_any_load():
    assert assess(55, 0, 0, 0).risk == N
    assert assess(55, 0, 0, 1_000).risk == N


def test_wind_45_54_heavy_load_is_no_travel():
    assert assess(45, 0, 0, 30_001).risk == N
    assert assess(54.9, 0, 0, 80_000).risk == N


def test_wind_45_54_at_or_below_30000_stays_severe():
    a = assess(50, 0, 0, 30_000)  # ">30,000" is strict
    assert a.risk == S and a.load_rule is None
    assert assess(50, 0, 0, 10_000).risk == S


def test_wind_35_44_heavy_load_is_severe():
    a = assess(35, 0, 0, 40_001)
    assert a.risk == S and a.load_rule is not None
    assert assess(44.9, 0, 0, 80_000).risk == S


def test_wind_35_44_at_or_below_40000_stays_high():
    a = assess(40, 0, 0, 40_000)  # ">40,000" is strict
    assert a.risk == H and a.load_rule is None


def test_wind_below_35_ignores_load():
    assert assess(34.9, 0, 0, 80_000).risk == M
    assert assess(10, 0, 0, 80_000).risk == L


def test_load_rules_never_lower_risk():
    # Heavy rain already No Travel; wind rule (Severe) must not lower it.
    assert assess(40, 1.5, 0, 50_000).risk == N
    assert apply_load_rules(40, 50_000, N)[0] == N


def test_final_risk_is_max_of_hazards():
    a = assess(wind_mph=10, rain_in_hr=0.3, snow_in_hr=2.5, load_lb=10_000)
    assert (a.wind_risk, a.rain_risk, a.snow_risk) == (L, H, S)
    assert a.risk == S


def test_rule_reported_only_when_it_changes_outcome():
    # Rain already makes it No Travel, so the wind load rule is not the cause.
    assert assess(50, 1.5, 0, 50_000).load_rule is None
    assert assess(50, 0, 0, 50_000).load_rule is not None


def test_zero_weather_is_low():
    assert assess(0, 0, 0, 80_000).risk == L
