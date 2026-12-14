"""Service tests use httpx.MockTransport: no network, no Mapbox token needed."""
import json

import httpx
import pytest

from api.domain.geo import approx_miles, cumulative_miles, point_at_mile
from api.services import directions as d
from api.services.directions import (
    DirectionsError, NoRouteError, get_routes, overlap_fraction,
)
from api.services.geocoding import (
    GeocodingError, PlaceNotFound, resolve_place, search_places,
)

DALLAS, DENVER = (-96.797, 32.7767), (-104.9903, 39.7392)


# ---------------------------------------------------------------- helpers
def line(a, b, bulge=0.0, n=60):
    """Polyline a->b bulging sideways by `bulge` degrees of latitude at the middle."""
    pts = []
    for i in range(n + 1):
        t = i / n
        pts.append((a[0] + (b[0] - a[0]) * t,
                    a[1] + (b[1] - a[1]) * t + bulge * (1 - (2 * t - 1) ** 2)))
    return pts


def mapbox_route(coords, duration_s, legs=1):
    segs = [duration_s / (len(coords) - 1)] * (len(coords) - 1)
    return {
        "geometry": {"type": "LineString", "coordinates": [list(c) for c in coords]},
        "duration": duration_s,
        "distance": cumulative_miles(coords)[-1] * 1609.344,
        "legs": [{"annotation": {"duration": segs}}],
    }


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def ok(routes):
    return httpx.Response(200, json={"code": "Ok", "routes": routes})


def n_points(request):
    path = request.url.path.rsplit("/", 1)[-1]
    return len(path.split(";"))


MAIN = line(DALLAS, DENVER, 0.0)
ALT = line(DALLAS, DENVER, 3.0)
ALT2 = line(DALLAS, DENVER, -3.0)


# ---------------------------------------------------------------- directions
def test_three_routes_from_mapbox_need_no_fallback():
    calls = []

    def handler(req):
        calls.append(n_points(req))
        return ok([mapbox_route(MAIN, 50000), mapbox_route(ALT, 52000), mapbox_route(ALT2, 54000)])

    routes = get_routes(DALLAS, DENVER, "tok", client=client_for(handler))
    assert [r.id for r in routes] == ["route-1", "route-2", "route-3"]
    assert calls == [2]  # a single API call


def test_fallback_builds_third_route_when_mapbox_returns_two():
    calls = []

    def handler(req):
        calls.append(n_points(req))
        if n_points(req) == 2:
            return ok([mapbox_route(MAIN, 50000), mapbox_route(ALT, 52000)])
        return ok([mapbox_route(ALT2, 56000)])

    routes = get_routes(DALLAS, DENVER, "tok", client=client_for(handler))
    assert len(routes) == 3
    assert calls[0] == 2 and calls[1] == 3          # primary, then one via request
    assert [r.duration_s for r in routes] == sorted(r.duration_s for r in routes)
    assert len({r.id for r in routes}) == 3


def test_duplicate_fallback_routes_are_dropped_and_two_is_returned():
    def handler(req):
        if n_points(req) == 2:
            return ok([mapbox_route(MAIN, 50000), mapbox_route(ALT, 52000)])
        return ok([mapbox_route(MAIN, 50500)])      # same road again

    routes = get_routes(DALLAS, DENVER, "tok", client=client_for(handler))
    assert len(routes) == 2


def test_absurd_detour_is_rejected():
    def handler(req):
        if n_points(req) == 2:
            return ok([mapbox_route(MAIN, 50000)])
        return ok([mapbox_route(ALT2, 50000 * 2.5)])   # 2.5x slower than fastest

    routes = get_routes(DALLAS, DENVER, "tok", client=client_for(handler))
    assert len(routes) == 1


def test_failed_fallback_requests_are_skipped_not_fatal():
    def handler(req):
        if n_points(req) == 2:
            return ok([mapbox_route(MAIN, 50000)])
        return httpx.Response(200, json={"code": "NoRoute"})

    routes = get_routes(DALLAS, DENVER, "tok", client=client_for(handler))
    assert len(routes) == 1


def test_no_route_raises():
    h = lambda req: httpx.Response(200, json={"code": "NoRoute", "routes": []})
    with pytest.raises(NoRouteError):
        get_routes(DALLAS, DENVER, "tok", client=client_for(h))


def test_bad_token_and_missing_token():
    h = lambda req: httpx.Response(401, json={"message": "Not Authorized"})
    with pytest.raises(DirectionsError, match="token"):
        get_routes(DALLAS, DENVER, "bad", client=client_for(h))
    with pytest.raises(DirectionsError, match="not configured"):
        get_routes(DALLAS, DENVER, "")


def test_network_error_becomes_directions_error():
    def h(req):
        raise httpx.ConnectError("boom")

    with pytest.raises(DirectionsError, match="unreachable"):
        get_routes(DALLAS, DENVER, "tok", client=client_for(h))


def test_duration_factor_scales_route_and_segments():
    h = lambda req: ok([mapbox_route(MAIN, 50000), mapbox_route(ALT, 52000), mapbox_route(ALT2, 54000)])
    base = get_routes(DALLAS, DENVER, "t", client=client_for(h))[0]
    slow = get_routes(DALLAS, DENVER, "t", client=client_for(h), duration_factor=1.1)[0]
    assert slow.duration_s == pytest.approx(base.duration_s * 1.1)
    assert sum(slow.segment_durations_s) == pytest.approx(slow.duration_s)


def test_segment_durations_discarded_when_misaligned():
    bad = mapbox_route(MAIN, 50000)
    bad["legs"][0]["annotation"]["duration"] = [1, 2, 3]      # wrong length
    h = lambda req: ok([bad, mapbox_route(ALT, 52000), mapbox_route(ALT2, 54000)])
    routes = get_routes(DALLAS, DENVER, "t", client=client_for(h))
    assert routes[0].segment_durations_s is None


def test_multi_leg_annotations_are_concatenated():
    # A via route has 2 legs; the shared via vertex means durations still line up.
    coords = line(DALLAS, DENVER, 3.0, n=10)
    r = mapbox_route(coords, 1000)
    per = 1000 / 10
    r["legs"] = [{"annotation": {"duration": [per] * 5}}, {"annotation": {"duration": [per] * 5}}]
    h = lambda req: ok([r])
    out = get_routes(DALLAS, DENVER, "t", client=client_for(h), want=1)
    assert len(out[0].segment_durations_s) == len(out[0].coords) - 1


def test_request_asks_for_what_we_need():
    seen = {}

    def handler(req):
        seen.update(dict(req.url.params))
        return ok([mapbox_route(MAIN, 5), mapbox_route(ALT, 6), mapbox_route(ALT2, 7)])

    get_routes(DALLAS, DENVER, "tok", client=client_for(handler))
    assert seen["alternatives"] == "true" and seen["geometries"] == "geojson"
    assert seen["overview"] == "full" and seen["annotations"] == "duration,distance"


# ---------------------------------------------------------------- overlap / via
def test_overlap_fraction_identical_disjoint_partial():
    assert overlap_fraction(MAIN, MAIN) == pytest.approx(1.0)
    assert overlap_fraction(MAIN, line(DALLAS, DENVER, 6.0)) < 0.2
    # shares the first half with MAIN, then diverges
    half = MAIN[:30] + line(MAIN[30], DENVER, 5.0, n=30)[1:]
    assert 0.3 < overlap_fraction(half, MAIN) < 0.8


def test_via_point_is_beside_the_route_at_requested_distance():
    r = d.RouteData("x", "x", MAIN, 1, cumulative_miles(MAIN)[-1], None)
    mid = point_at_mile(MAIN, cumulative_miles(MAIN), cumulative_miles(MAIN)[-1] / 2)
    up = d._via_point(r, 0.5, +1, 40)
    down = d._via_point(r, 0.5, -1, 40)
    assert approx_miles(mid, up) == pytest.approx(40, rel=0.05)
    assert approx_miles(mid, down) == pytest.approx(40, rel=0.05)
    assert approx_miles(up, down) == pytest.approx(80, rel=0.05)   # opposite sides


# ---------------------------------------------------------------- geocoding
def feature(label, lon, lat):
    return {"geometry": {"coordinates": [lon, lat]},
            "properties": {"full_address": label, "name": label}}


def test_search_places_parses_lon_lat_order():
    def handler(req):
        assert "country" not in req.url.params and req.url.params["q"] == "dallas"
        return httpx.Response(200, json={"features": [feature("Dallas, Texas, United States", -96.797, 32.7767)]})

    out = search_places("dallas", "tok", client=client_for(handler))
    assert out[0].lon == -96.797 and out[0].lat == 32.7767
    assert out[0].label.startswith("Dallas")


def test_search_places_supports_optional_country_filter():
    def handler(req):
        assert req.url.params["country"] == "us" and req.url.params["q"] == "dallas"
        return httpx.Response(200, json={"features": [feature("Dallas, Texas, United States", -96.797, 32.7767)]})

    out = search_places("dallas", "tok", client=client_for(handler), country="us")
    assert len(out) == 1


def test_search_short_query_makes_no_request():
    def handler(req):
        raise AssertionError("should not call API")

    assert search_places("d", "tok", client=client_for(handler)) == []


def test_semicolons_are_stripped_from_query():
    def handler(req):
        assert ";" not in req.url.params["q"]
        return httpx.Response(200, json={"features": []})

    search_places("a;b", "tok", client=client_for(handler))


def test_label_falls_back_to_name_and_place():
    f = {"geometry": {"coordinates": [1, 2]},
         "properties": {"name": "Main St", "place_formatted": "Austin, TX"}}
    h = lambda req: httpx.Response(200, json={"features": [f, {"bad": True}]})
    out = search_places("main", "tok", client=client_for(h))
    assert [p.label for p in out] == ["Main St, Austin, TX"]   # malformed feature skipped


def test_resolve_place_not_found_and_errors():
    empty = lambda req: httpx.Response(200, json={"features": []})
    with pytest.raises(PlaceNotFound):
        resolve_place("zzzzzz", "tok", client=client_for(empty))
    with pytest.raises(GeocodingError, match="token"):
        search_places("dallas", "tok", client=client_for(lambda r: httpx.Response(401)))
    with pytest.raises(GeocodingError, match="rate limit"):
        search_places("dallas", "tok", client=client_for(lambda r: httpx.Response(429)))
    with pytest.raises(GeocodingError, match="not configured"):
        search_places("dallas", "")
        