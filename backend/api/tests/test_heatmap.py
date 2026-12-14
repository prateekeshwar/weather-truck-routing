from datetime import datetime, timezone

import pytest
from rest_framework.test import APIClient

from api import views
from api.domain.risk import Risk
from api.services import heatmap, weather

START = datetime(2026, 12, 15, 8, 30, tzinfo=timezone.utc)   # floors to 08:00
LINE = [(0.0, 0.0), (3.0, 0.0)]                              # ~207 mi


def fake_series(points, start, end, **kw):
    assert start.minute == 0                                  # start is floored to the hour
    base = int(start.timestamp())
    s = {base + 3600 * h: (50.0 if h == 5 else 10.0, 0.0, 0.0) for h in range(49)}
    return [s for _ in points]


def test_frame_h_is_start_plus_h_hours(monkeypatch):
    monkeypatch.setattr(weather, "fetch_series", fake_series)
    out = heatmap.build_heatmap([LINE], START, 20_000)
    assert out["start"] == "2026-12-15T08:00:00+00:00" and out["hours"] == 49
    props = out["geojson"]["features"][0]["properties"]
    assert list(props) == [str(h) for h in range(49)]
    assert props["4"] == int(Risk.LOW)
    assert props["5"] == int(Risk.SEVERE)       # 50 mph, light load
    assert props["6"] == int(Risk.LOW)


def test_load_rules_apply_in_heatmap(monkeypatch):
    monkeypatch.setattr(weather, "fetch_series", fake_series)
    props = heatmap.build_heatmap([LINE], START, 50_000)["geojson"]["features"][0]["properties"]
    assert props["5"] == int(Risk.NO_TRAVEL)    # 50 mph with > 30,000 lb


def test_unknown_is_minus_one_never_low(monkeypatch):
    monkeypatch.setattr(weather, "fetch_series", lambda pts, s, e, **k: [None] * len(pts))
    out = heatmap.build_heatmap([LINE], START, 20_000)
    assert out["unknown_points"] == out["point_count"] > 0
    assert all(v == -1 for f in out["geojson"]["features"] for v in f["properties"].values())


def test_hours_missing_from_forecast_are_unknown(monkeypatch):
    def short(points, start, end, **kw):
        base = int(start.timestamp())
        return [{base + 3600 * h: (5.0, 0.0, 0.0) for h in range(10)} for _ in points]

    monkeypatch.setattr(weather, "fetch_series", short)
    props = heatmap.build_heatmap([LINE], START, 0)["geojson"]["features"][0]["properties"]
    assert props["3"] == 0 and props["20"] == -1


def test_corridor_merges_overlapping_routes():
    one = heatmap.corridor_points([LINE])
    assert len(heatmap.corridor_points([LINE, LINE, LINE])) == len(one)
    far = [(0.0, 5.0), (3.0, 5.0)]
    both = heatmap.corridor_points([LINE, far])
    assert len(both) == len(one) + len(heatmap.corridor_points([far]))


def test_corridor_is_capped_for_very_long_trips():
    long_line = [(-120.0, 40.0), (-75.0, 40.0)]               # ~2,400 mi
    pts = heatmap.corridor_points([long_line], max_points=20)
    assert 2 <= len(pts) <= 20
    assert pts[0] == pytest.approx((-120.0, 40.0))


def test_telemetry_scales_continuously_and_tracks_missing_hours(monkeypatch):
    def varying(points, start, end, **kw):
        base = int(start.timestamp())
        return [{base: (2.0, 0.0, 0.0), base + 3600: (22.0, 0.0, 0.0)} for _ in points]

    monkeypatch.setattr(weather, "fetch_series", varying)
    out = heatmap.build_heatmap([LINE], START, 20_000)
    t = out["telemetry"][0]
    assert len(t) == 49
    assert t[0][1] == 2.0 and t[1][1] == 22.0
    assert 0.14 <= t[0][0] < t[1][0] < 0.44   # both Low, higher wind gets higher intensity
    assert t[2] is None                         # missing hour stays None


# ---- HTTP layer --------------------------------------------------------
client = APIClient()


def body(**over):
    b = {
        "origin": {"lat": 32.78, "lon": -96.8},
        "destination": {"lat": 39.74, "lon": -104.99},
        "departure_time": datetime.now(timezone.utc).isoformat(),
        "load_weight_lb": 45000,
    }
    b.update(over)
    return b


def test_endpoint_returns_service_result(monkeypatch):
    monkeypatch.setattr(views, "heatmap_for_trip", lambda *a, **k: {"ok": True})
    r = client.post("/api/heatmap/", body(), format="json")
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_endpoint_validates_input():
    r = client.post("/api/heatmap/", body(departure_time="2020-01-01T00:00:00Z"), format="json")
    assert r.status_code == 400