"""Weather tests use httpx.MockTransport: no network."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from api.services import weather as w
from api.services.weather import (
    WeatherError, fetch_series, fetch_weather_at, nearest_hour, parse_location,
    to_inches, to_mph,
)

T0 = datetime(2026, 12, 15, 0, 0, tzinfo=timezone.utc)
E0 = int(T0.timestamp())


def location(hours=6, wind=10.0, rain=0.0, showers=0.0, snow=0.0, units=None, times=None):
    return {
        "hourly_units": units or {"wind_speed_10m": "mp/h", "rain": "inch",
                                  "showers": "inch", "snowfall": "inch"},
        "hourly": {
            "time": times or [E0 + 3600 * i for i in range(hours)],
            "wind_speed_10m": [wind + i for i in range(hours)],
            "rain": [rain] * hours,
            "showers": [showers] * hours,
            "snowfall": [snow] * hours,
        },
    }


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


NOSLEEP = lambda s: None


# ---------------------------------------------------------------- units
@pytest.mark.parametrize("v,u,expected", [
    (10, "mp/h", 10), (10, "mph", 10), (16.09344, "km/h", 10),
    (10, "m/s", 22.369), (10, "kn", 11.508),
])
def test_to_mph(v, u, expected):
    assert to_mph(v, u) == pytest.approx(expected, rel=1e-3)


@pytest.mark.parametrize("v,u,expected", [
    (1, "inch", 1), (25.4, "mm", 1), (2.54, "cm", 1),
])
def test_to_inches(v, u, expected):
    assert to_inches(v, u) == pytest.approx(expected)


def test_unknown_units_raise_instead_of_guessing():
    with pytest.raises(WeatherError):
        to_mph(1, "furlongs/fortnight")
    with pytest.raises(WeatherError):
        to_inches(1, "parsecs")


# ---------------------------------------------------------------- parsing
def test_rain_is_rain_plus_showers_and_snow_is_separate():
    s = parse_location(location(rain=0.10, showers=0.05, snow=0.4))
    wind, rain, snow = s[E0]
    assert rain == pytest.approx(0.15) and snow == pytest.approx(0.4)


def test_snowfall_in_cm_is_converted_to_inches():
    units = {"wind_speed_10m": "mp/h", "rain": "inch", "showers": "inch", "snowfall": "cm"}
    s = parse_location(location(snow=5.08, units=units))
    assert s[E0][2] == pytest.approx(2.0)


def test_metric_wind_and_mm_rain_are_converted():
    units = {"wind_speed_10m": "km/h", "rain": "mm", "showers": "mm", "snowfall": "cm"}
    s = parse_location(location(wind=16.09344, rain=25.4, units=units))
    assert s[E0][0] == pytest.approx(10) and s[E0][1] == pytest.approx(1.0)


def test_null_values_make_the_hour_unknown_not_low():
    loc = location(hours=3)
    loc["hourly"]["snowfall"][1] = None
    s = parse_location(loc)
    assert E0 + 3600 not in s and E0 in s and E0 + 7200 in s


def test_iso_times_are_treated_as_utc():
    loc = location(hours=2, times=["2026-12-15T00:00", "2026-12-15T01:00"])
    assert set(parse_location(loc)) == {E0, E0 + 3600}


def test_nearest_hour_rounds_and_handles_gaps():
    s = parse_location(location(hours=3))
    assert nearest_hour(s, T0 + timedelta(minutes=29))[0] == E0
    assert nearest_hour(s, T0 + timedelta(minutes=31))[0] == E0 + 3600
    assert nearest_hour(s, T0 + timedelta(hours=10)) is None
    assert nearest_hour(None, T0) is None


# ---------------------------------------------------------------- fetching
def test_batched_into_one_request_with_correct_params():
    seen = []

    def handler(req):
        seen.append(dict(req.url.params))
        return httpx.Response(200, json=[location(), location()])

    pts = [(-96.80, 32.78), (-97.50, 33.10)]
    out = fetch_series(pts, T0, T0 + timedelta(hours=5), client=client_for(handler), sleep=NOSLEEP)
    assert len(seen) == 1 and len(out) == 2
    p = seen[0]
    assert p["latitude"] == "32.78,33.10" and p["longitude"] == "-96.80,-97.50"
    assert p["hourly"] == "wind_speed_10m,rain,showers,snowfall"   # never `precipitation`
    assert p["wind_speed_unit"] == "mph" and p["precipitation_unit"] == "inch"
    assert p["timeformat"] == "unixtime"
    assert p["start_date"] == "2026-12-15" and p["end_date"] == "2026-12-15"


def test_single_location_object_response_is_accepted():
    h = lambda req: httpx.Response(200, json=location())
    out = fetch_series([(-96.8, 32.78)], T0, T0, client=client_for(h), sleep=NOSLEEP)
    assert out[0] and E0 in out[0]


def test_duplicate_points_cost_one_lookup():
    seen = []

    def handler(req):
        seen.append(req.url.params["latitude"])
        return httpx.Response(200, json=location())

    pts = [(-96.801, 32.781), (-96.802, 32.779), (-96.8004, 32.7812)]   # all round to same cell
    out = fetch_series(pts, T0, T0, client=client_for(handler), sleep=NOSLEEP)
    assert seen == ["32.78"] and out[0] is out[1] is out[2]


def test_large_batches_are_chunked():
    calls = []

    def handler(req):
        n = len(req.url.params["latitude"].split(","))
        calls.append(n)
        return httpx.Response(200, json=[location() for _ in range(n)])

    pts = [(-100 + i * 0.1, 30 + i * 0.1) for i in range(95)]
    out = fetch_series(pts, T0, T0, client=client_for(handler), sleep=NOSLEEP)
    assert calls == [40, 40, 15] and all(out)


def test_cache_prevents_second_request():
    store = {}

    class C:
        def get(self, k): return store.get(k)
        def set(self, k, v, t): store[k] = v

    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(200, json=location())

    for _ in range(2):
        fetch_series([(-96.8, 32.78)], T0, T0, client=client_for(handler), cache=C(), sleep=NOSLEEP)
    assert len(calls) == 1


def test_retries_then_succeeds():
    n = {"i": 0}

    def handler(req):
        n["i"] += 1
        return httpx.Response(503) if n["i"] < 3 else httpx.Response(200, json=location())

    out = fetch_series([(-96.8, 32.78)], T0, T0, client=client_for(handler), sleep=NOSLEEP)
    assert n["i"] == 3 and out[0]


def test_total_failure_raises():
    h = lambda req: httpx.Response(500)
    with pytest.raises(WeatherError):
        fetch_series([(-96.8, 32.78)], T0, T0, client=client_for(h), sleep=NOSLEEP)


def test_network_error_retried_then_raises():
    n = {"i": 0}

    def handler(req):
        n["i"] += 1
        raise httpx.ConnectError("down")

    with pytest.raises(WeatherError):
        fetch_series([(-96.8, 32.78)], T0, T0, client=client_for(handler), sleep=NOSLEEP)
    assert n["i"] == w.MAX_ATTEMPTS


def test_one_failed_chunk_degrades_to_unknown_not_crash():
    n = {"i": 0}

    def handler(req):
        n["i"] += 1
        k = len(req.url.params["latitude"].split(","))
        if k == 40 and n["i"] <= 3:       # first chunk fails all 3 attempts
            return httpx.Response(500)
        return httpx.Response(200, json=[location() for _ in range(k)])

    pts = [(-100 + i * 0.1, 30 + i * 0.1) for i in range(50)]
    out = fetch_series(pts, T0, T0, client=client_for(handler), sleep=NOSLEEP)
    assert out[:40] == [None] * 40 and all(out[40:])


def test_provider_400_is_not_retried():
    n = {"i": 0}

    def handler(req):
        n["i"] += 1
        return httpx.Response(400, json={"reason": "bad"})

    with pytest.raises(WeatherError):
        fetch_series([(-96.8, 32.78)], T0, T0, client=client_for(handler), sleep=NOSLEEP)
    assert n["i"] == 1


def test_provider_429_is_not_retried_and_preserves_429_status():
    n = {"i": 0}

    def handler(req):
        n["i"] += 1
        return httpx.Response(429, json={"reason": "rate limit"})

    pts = [(-100 + i * 0.1, 30 + i * 0.1) for i in range(50)]
    with pytest.raises(WeatherError) as exc:
        fetch_series(pts, T0, T0, client=client_for(handler), sleep=NOSLEEP)
    assert exc.value.status == 429 and n["i"] == 1


# ---------------------------------------------------------------- at ETA
def test_weather_is_taken_at_each_checkpoints_own_eta():
    def handler(req):
        return httpx.Response(200, json=[location(hours=24), location(hours=24)])

    pts = [(-96.8, 32.78), (-97.5, 33.1)]
    times = [T0 + timedelta(hours=1), T0 + timedelta(hours=5, minutes=10)]
    a, b = fetch_weather_at(pts, times, client=client_for(handler), sleep=NOSLEEP)
    assert a.wind_mph == pytest.approx(11.0)     # wind = 10 + hour index
    assert b.wind_mph == pytest.approx(15.0)     # 5h10m rounds to hour 5
    assert a.forecast_hour == T0 + timedelta(hours=1)


def test_eta_beyond_forecast_is_unknown():
    h = lambda req: httpx.Response(200, json=[location(hours=6)])
    out = fetch_weather_at([(-96.8, 32.78)], [T0 + timedelta(hours=40)],
                           client=client_for(h), sleep=NOSLEEP)
    assert out == [None]


def test_date_range_spans_midnight():
    seen = {}

    def handler(req):
        seen.update(dict(req.url.params))
        return httpx.Response(200, json=[location()])

    fetch_weather_at([(-96.8, 32.78)], [T0 + timedelta(hours=23, minutes=30)],
                     client=client_for(handler), sleep=NOSLEEP)
    assert seen["start_date"] == "2026-12-15" and seen["end_date"] == "2026-12-16"


def test_length_mismatch_and_empty():
    with pytest.raises(ValueError):
        fetch_weather_at([(0, 0)], [])
    assert fetch_weather_at([], []) == []