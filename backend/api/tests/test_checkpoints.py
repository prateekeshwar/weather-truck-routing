from datetime import datetime, timedelta, timezone

import pytest

from api.domain.checkpoints import sample_checkpoints
from api.domain.geo import cumulative_miles, haversine_miles

DEP = datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc)

# A straight east-west line near the equator: 1 degree of longitude ~ 69.17 mi.
LINE = [(0.0, 0.0), (1.0, 0.0), (2.0, 0.0), (3.0, 0.0)]
TOTAL = cumulative_miles(LINE)[-1]


def test_haversine_known_distance():
    assert haversine_miles((0, 0), (1, 0)) == pytest.approx(69.17, abs=0.1)


def test_first_checkpoint_is_origin_last_is_destination():
    cps = sample_checkpoints(LINE, 3600 * 5, DEP, 50)
    assert cps[0].mile == 0 and cps[0].eta == DEP
    assert cps[-1].mile == pytest.approx(TOTAL)
    assert (cps[-1].lon, cps[-1].lat) == pytest.approx((3.0, 0.0))
    assert cps[-1].eta == DEP + timedelta(seconds=3600 * 5)


@pytest.mark.parametrize("interval", [10, 25, 50])
def test_spacing_and_count(interval):
    cps = sample_checkpoints(LINE, 18000, DEP, interval)
    miles = [c.mile for c in cps]
    for a, b in zip(miles[:-2], miles[1:-1]):
        assert b - a == pytest.approx(interval)
    assert 0 < miles[-1] - miles[-2] <= interval + 1e-6
    assert len(cps) == int(TOTAL // interval) + 1 + (0 if TOTAL % interval == 0 else 1)


def test_etas_strictly_increase():
    cps = sample_checkpoints(LINE, 18000, DEP, 10)
    etas = [c.eta for c in cps]
    assert etas == sorted(etas) and len(set(etas)) == len(etas)


def test_proportional_eta_fallback():
    cps = sample_checkpoints(LINE, 10000, DEP, 50)
    mid = next(c for c in cps if c.mile == pytest.approx(50))
    assert mid.elapsed_s == pytest.approx(10000 * 50 / TOTAL)


def test_annotation_durations_are_used_and_rescaled():
    # Slow first leg (3000s), fast the rest (1000s each). Router total says 10000s.
    cps = sample_checkpoints(LINE, 10000, DEP, 69.1722, segment_durations_s=[3000, 1000, 1000])
    at_vertex1 = min(cps, key=lambda c: abs(c.mile - cumulative_miles(LINE)[1]))
    assert at_vertex1.elapsed_s == pytest.approx(6000, rel=0.01)  # 3000 * (10000/5000)
    assert cps[-1].elapsed_s == pytest.approx(10000)


def test_bad_annotation_length_falls_back_to_proportional():
    cps = sample_checkpoints(LINE, 10000, DEP, 50, segment_durations_s=[1, 2])
    assert cps[-1].elapsed_s == pytest.approx(10000)


def test_checkpoints_lie_on_route():
    for c in sample_checkpoints(LINE, 18000, DEP, 25):
        assert c.lat == pytest.approx(0.0)
        assert 0.0 <= c.lon <= 3.0


def test_destination_not_duplicated_when_exact_multiple():
    coords = [(0.0, 0.0), (0.0, 1.0)]
    total = cumulative_miles(coords)[-1]
    cps = sample_checkpoints(coords, 3600, DEP, total / 2)
    assert [round(c.mile, 3) for c in cps] == [0.0, round(total / 2, 3), round(total, 3)]


def test_rejects_naive_datetime_and_bad_inputs():
    with pytest.raises(ValueError):
        sample_checkpoints(LINE, 100, datetime(2026, 1, 1), 10)
    with pytest.raises(ValueError):
        sample_checkpoints(LINE, 100, DEP, 0)
    with pytest.raises(ValueError):
        sample_checkpoints([(0, 0)], 100, DEP, 10)
