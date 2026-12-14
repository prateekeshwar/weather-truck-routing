import pytest

from api.domain.recommend import RouteCandidate, rank_routes
from api.domain.risk import Risk
from api.domain.scoring import attribute_miles, score_route

L, M, H, S, N = Risk.LOW, Risk.MODERATE, Risk.HIGH, Risk.SEVERE, Risk.NO_TRAVEL


# ---- mile attribution -----------------------------------------------------
def test_attribution_sums_to_route_length():
    marks = [0, 25, 50, 75, 90]
    assert sum(attribute_miles(marks)) == pytest.approx(90)


def test_attribution_values():
    assert attribute_miles([0, 25, 50]) == [12.5, 25.0, 12.5]


def test_attribution_edge_cases():
    assert attribute_miles([]) == []
    assert attribute_miles([0]) == [0.0]
    assert attribute_miles([0, 10]) == [5.0, 5.0]


# ---- scoring --------------------------------------------------------------
def test_miles_by_risk_and_average():
    s = score_route([0, 25, 50], [L, S, N])  # owns 12.5, 25, 12.5
    assert s.miles(L) == pytest.approx(12.5)
    assert s.miles(S) == pytest.approx(25)
    assert s.miles(N) == pytest.approx(12.5)
    assert s.avg_risk == pytest.approx((0 * 12.5 + 3 * 25 + 4 * 12.5) / 50)
    assert s.max_risk == N


def test_all_low_route():
    s = score_route([0, 10, 20], [L, L, L])
    assert s.avg_risk == 0 and s.max_risk == L and s.miles(S) == 0


def test_unknown_weather_is_not_counted_as_low():
    s = score_route([0, 10, 20], [None, H, None])
    assert s.unknown_miles == pytest.approx(10)  # 5 + 5
    assert s.miles(L) == 0
    assert s.avg_risk == pytest.approx(2.0)  # average over known miles only


def test_all_unknown():
    s = score_route([0, 10], [None, None])
    assert s.avg_risk == 0 and s.max_risk is None and s.unknown_miles == pytest.approx(10)


def test_length_mismatch_rejected():
    with pytest.raises(ValueError):
        score_route([0, 10], [L])


# ---- ranking --------------------------------------------------------------
def cand(rid, risks, duration, marks=None):
    marks = marks or [i * 25 for i in range(len(risks))]
    return RouteCandidate(rid, f"Route {rid}", duration, score_route(marks, risks))


def test_fewest_severe_miles_wins_over_faster_time():
    fast_but_severe = cand("A", [L, S, L], 3600)
    slow_but_safe = cand("B", [L, H, L], 9000)
    assert rank_routes([fast_but_severe, slow_but_safe]).recommended_id == "B"


def test_high_miles_break_severe_tie():
    a = cand("A", [L, H, H], 5000)
    b = cand("B", [L, H, L], 9000)
    assert rank_routes([a, b]).recommended_id == "B"


def test_avg_risk_breaks_tie_after_severe_and_high():
    a = cand("A", [M, M, M], 5000)
    b = cand("B", [L, L, M], 9000)
    assert rank_routes([a, b]).recommended_id == "B"


def test_time_is_final_tiebreaker():
    a = cand("A", [L, L, L], 5000)
    b = cand("B", [L, L, L], 4000)
    r = rank_routes([a, b])
    assert r.recommended_id == "B" and r.ranks == {"B": 1, "A": 2}


def test_no_travel_route_never_beats_a_route_without():
    blocked = cand("A", [L, N, L], 1000)
    severe = cand("B", [S, S, S], 9000)
    assert rank_routes([blocked, severe]).recommended_id == "B"


def test_exact_tie_keeps_input_order():
    a = cand("A", [L, L], 100)
    b = cand("B", [L, L], 100)
    assert rank_routes([a, b]).order == ["A", "B"]
    assert rank_routes([b, a]).order == ["B", "A"]


def test_float_noise_does_not_override_next_criterion():
    # Severe miles differ by 1e-9 only; time must decide.
    a = cand("A", [L, S], 9000, marks=[0, 25.0000000001])
    b = cand("B", [L, S], 4000, marks=[0, 25.0])
    assert rank_routes([a, b]).recommended_id == "B"


def test_reasons_name_the_deciding_criterion():
    safe = cand("A", [L, L, L], 9000)
    risky = cand("B", [L, S, L], 3000)
    r = rank_routes([safe, risky])
    assert r.recommended_id == "A"
    assert any("Severe miles" in x and "Route B" in x for x in r.reasons)


def test_single_route_and_empty():
    r = rank_routes([cand("A", [L, L], 100)])
    assert r.recommended_id == "A" and r.ranks == {"A": 1}
    with pytest.raises(ValueError):
        rank_routes([])
