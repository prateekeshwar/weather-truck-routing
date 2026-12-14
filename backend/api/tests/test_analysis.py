from api.domain.geo import cumulative_miles
from datetime import datetime, timedelta, timezone

import pytest

from api.services import analysis, directions, weather
from api.services.directions import RouteData
from api.services.weather import WeatherPoint

DEP = datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc)
ORIGIN = {"label": "A", "lat": 0.0, "lon": 0.0}
DEST = {"label": "B", "lat": 0.0, "lon": 3.0}

# Route 1 runs along lat 0 (fast, windy); route 2 along lat 1 (slower, calm).
FAST_WINDY = RouteData("route-1", "Route 1", [(0.0, 0.0), (3.0, 0.0)], 10_000, 207.0, None)
SLOW_CALM = RouteData("route-2", "Route 2", [(0.0, 1.0), (3.0, 1.0)], 12_000, 210.0, None)
CALM_LEN = cumulative_miles(SLOW_CALM.coords)[-1]

@pytest.fixture
def patched(monkeypatch):
    calls = {"times": []}
    monkeypatch.setattr(directions, "get_routes", lambda *a, **k: [FAST_WINDY, SLOW_CALM])

    def fake_weather(points, times, **kw):
        calls["n"] = calls.get("n", 0) + 1
        calls["times"] = list(times)
        return [
            WeatherPoint(50.0 if lat < 0.5 else 10.0, 0.0, 0.0, t)
            for (lon, lat), t in zip(points, times)
        ]

    monkeypatch.setattr(weather, "fetch_weather_at", fake_weather)
    return calls


def run(load_lb=50_000, interval=50):
    return analysis.analyze_trip(ORIGIN, DEST, DEP, load_lb, interval, token="t")


def test_heavy_load_in_50mph_wind_is_no_travel_and_loses_to_slower_calm_route(patched):
    res = run(load_lb=50_000)
    assert res["recommended_route_id"] == "route-2"
    by_id = {r["id"]: r for r in res["routes"]}
    assert by_id["route-1"]["summary"]["miles_by_risk"]["no_travel"] > 0
    assert by_id["route-2"]["summary"]["miles_by_risk"]["low"] == pytest.approx(CALM_LEN, abs=0.5)
    assert res["routes"][0]["id"] == "route-2" and res["routes"][0]["recommended"] is True
    assert any("No Travel" in w for w in res["warnings"])


def test_light_load_in_50mph_wind_is_only_severe(patched):
    res = run(load_lb=20_000)
    r1 = next(r for r in res["routes"] if r["id"] == "route-1")
    assert r1["summary"]["miles_by_risk"]["no_travel"] == 0
    assert r1["summary"]["miles_by_risk"]["severe"] > 0


def test_one_weather_call_and_each_checkpoint_uses_its_own_eta(patched):
    res = run(interval=50)
    assert patched["n"] == 1                              # one batched lookup for all routes
    assert patched["times"][0] == DEP                     # first checkpoint = departure
    r1 = next(r for r in res["routes"] if r["id"] == "route-1")
    etas = [c["eta"] for c in r1["checkpoints"]]
    assert etas == sorted(etas) and len(set(etas)) == len(etas)
    assert r1["summary"]["arrival_time"] == (DEP + timedelta(seconds=10_000)).isoformat()


def test_missing_weather_is_unknown_not_low(monkeypatch):
    monkeypatch.setattr(directions, "get_routes", lambda *a, **k: [SLOW_CALM])
    monkeypatch.setattr(weather, "fetch_weather_at", lambda pts, times, **k: [None] * len(pts))
    res = run()
    s = res["routes"][0]["summary"]
    assert s["unknown_miles"] == pytest.approx(CALM_LEN, abs=0.5)
    assert s["miles_by_risk"]["low"] == 0
    assert any("no forecast" in w for w in res["warnings"])
    assert any("Only 1 distinct route" in w for w in res["warnings"])
