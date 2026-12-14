from datetime import datetime, timedelta, timezone

import pytest
from rest_framework.test import APIClient

from api import views
from api.services.weather import WeatherError

client = APIClient()


def payload(**over):
    body = {
        "origin": {"label": "Dallas, TX"},
        "destination": {"label": "Denver, CO", "lat": 39.7392, "lon": -104.9903},
        "departure_time": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
        "load_weight_lb": 45000,
        "interval_miles": 25,
    }
    body.update(over)
    return body


def post(body):
    return client.post("/api/analyze/", body, format="json")


def test_valid_request_reaches_the_service(monkeypatch):
    seen = {}

    def fake(origin, destination, dep, load, interval, **kw):
        seen.update(interval=interval, load=load, tz=dep.tzinfo)
        return {"ok": True}

    monkeypatch.setattr(views, "analyze_trip", fake)
    r = post(payload())
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert seen["interval"] == 25 and seen["load"] == 45000 and seen["tz"] is not None


def test_past_departure_rejected():
    r = post(payload(departure_time="2020-01-01T00:00:00Z"))
    assert r.status_code == 400 and "departure_time" in r.json()


def test_far_future_departure_rejected():
    far = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    assert post(payload(departure_time=far)).status_code == 400


@pytest.mark.parametrize("bad", [
    {"interval_miles": 15},
    {"load_weight_lb": -1},
    {"origin": {}},
    {"origin": {"lat": 10}},
])
def test_bad_input_rejected(bad):
    assert post(payload(**bad)).status_code == 400


def test_service_errors_become_clean_json(monkeypatch):
    def boom(*a, **k):
        raise WeatherError("Weather data is currently unavailable", 502)

    monkeypatch.setattr(views, "analyze_trip", boom)
    r = post(payload())
    assert r.status_code == 502 and "unavailable" in r.json()["error"]
