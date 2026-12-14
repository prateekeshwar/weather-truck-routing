"""Mapbox Directions -> up to three distinct, normalised routes.

Mapbox returns *up to* 3 routes for a two-point request, often fewer. When it
returns fewer, we synthesise extra candidates by routing through a waypoint
pushed sideways off the fastest route, then drop near-duplicates and absurd
detours.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import httpx

from api.domain.geo import (
    METERS_PER_MILE, Coord, approx_miles, cumulative_miles, offset_point,
    point_at_mile, resample,
)

DIRECTIONS_URL = "https://api.mapbox.com/directions/v5/mapbox/driving/{coords}"
TIMEOUT_S = 20.0

WANT_ROUTES = 3
DUPLICATE_OVERLAP = 0.92     # a candidate sharing >= 92% of its path with a kept route is a duplicate
MAX_DURATION_RATIO = 1.6     # synthesised detours slower than 1.6x the fastest are rejected
OVERLAP_BASE_TOL_MILES = 1.5
# (fraction along fastest route, side, offset multiplier)
VIA_ATTEMPTS = [(0.5, +1, 1.0), (0.5, -1, 1.0), (0.5, +1, 1.8), (0.5, -1, 1.8)]


class DirectionsError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message, self.status = message, status


class NoRouteError(DirectionsError):
    def __init__(self):
        super().__init__("No drivable route found between these places", 422)


@dataclass(frozen=True)
class RouteData:
    id: str
    name: str
    coords: list          # [(lon, lat), ...]
    duration_s: float
    distance_mi: float
    segment_durations_s: Optional[list]  # per-vertex-gap seconds, or None if unusable


# --------------------------------------------------------------------------
# Mapbox request + normalisation
# --------------------------------------------------------------------------
def _request(client: httpx.Client, token: str, points: list, alternatives: bool) -> list[dict]:
    coord_str = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in points)
    params = {
        "access_token": token,
        "alternatives": str(alternatives).lower(),
        "geometries": "geojson",
        "overview": "full",
        "annotations": "duration,distance",
    }
    try:
        resp = client.get(DIRECTIONS_URL.format(coords=coord_str), params=params)
    except httpx.HTTPError as exc:
        raise DirectionsError(f"Routing service unreachable: {exc}") from exc

    try:
        data = resp.json()
    except ValueError:
        data = {}
    code = data.get("code")

    if resp.status_code in (401, 403):
        raise DirectionsError("Mapbox rejected the access token", 502)
    if resp.status_code == 429:
        raise DirectionsError("Routing rate limit reached, try again shortly", 429)
    if code in ("NoRoute", "NoSegment"):
        raise NoRouteError()
    if resp.status_code != 200 or code not in (None, "Ok"):
        raise DirectionsError(f"Routing failed: {data.get('message') or resp.status_code}")
    routes = data.get("routes") or []
    if not routes:
        raise NoRouteError()
    return routes


def _normalize(route: dict, duration_factor: float) -> Optional[RouteData]:
    try:
        coords = [(float(c[0]), float(c[1])) for c in route["geometry"]["coordinates"]]
        duration = float(route["duration"]) * duration_factor
        distance_mi = float(route["distance"]) / METERS_PER_MILE
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    if len(coords) < 2:
        return None

    segs: list = []
    for leg in route.get("legs", []):
        segs.extend((leg.get("annotation") or {}).get("duration") or [])
    # Only trust annotations if they line up with the geometry exactly.
    segments = [float(s) * duration_factor for s in segs] if len(segs) == len(coords) - 1 else None
    return RouteData("", "", coords, duration, distance_mi, segments)


# --------------------------------------------------------------------------
# De-duplication
# --------------------------------------------------------------------------
def overlap_fraction(candidate: list, existing: list) -> float:
    """Share of `candidate`'s length lying within a small tolerance of `existing`."""
    total = cumulative_miles(candidate)[-1]
    step = max(1.0, total / 300)
    ref = resample(existing, step)
    pts = resample(candidate, step)
    tol = step + OVERLAP_BASE_TOL_MILES
    close = sum(1 for p in pts if min(approx_miles(p, q) for q in ref) <= tol)
    return close / len(pts)


def _is_duplicate(cand: RouteData, kept: list[RouteData]) -> bool:
    return any(
        overlap_fraction(cand.coords, k.coords) >= DUPLICATE_OVERLAP for k in kept
    )


def _via_point(route: RouteData, fraction: float, side: int, offset_miles: float) -> Coord:
    """A point beside the route at `fraction` of its length, pushed perpendicular."""
    cum = cumulative_miles(route.coords)
    total = cum[-1]
    mid = point_at_mile(route.coords, cum, total * fraction)
    a = point_at_mile(route.coords, cum, max(total * fraction - 5, 0))
    b = point_at_mile(route.coords, cum, min(total * fraction + 5, total))
    # local direction of travel in miles (east, north)
    east = (b[0] - a[0]) * 69.17 * math.cos(math.radians(mid[1]))
    north = (b[1] - a[1]) * 69.0
    norm = (east**2 + north**2) ** 0.5 or 1.0
    # left-hand perpendicular is (-north, east); `side` flips it
    pe, pn = (-north / norm) * side * offset_miles, (east / norm) * side * offset_miles
    return offset_point(mid, pe, pn)


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
def get_routes(
    origin: Coord,
    destination: Coord,
    token: str,
    *,
    client: Optional[httpx.Client] = None,
    want: int = WANT_ROUTES,
    duration_factor: float = 1.0,
) -> list[RouteData]:
    """Up to `want` distinct routes sorted fastest-first, with ids route-1..N.

    `duration_factor` > 1 slows the ETA to approximate a loaded truck
    (Mapbox only has a car profile). Raises DirectionsError / NoRouteError
    only if the *primary* request fails; failed fallback attempts are skipped.
    """
    if not token:
        raise DirectionsError("MAPBOX_TOKEN is not configured on the server", 500)

    owns = client is None
    client = client or httpx.Client(timeout=TIMEOUT_S)
    try:
        kept: list[RouteData] = []
        for raw in _request(client, token, [origin, destination], alternatives=True):
            r = _normalize(raw, duration_factor)
            if r and not _is_duplicate(r, kept):
                kept.append(r)
        if not kept:
            raise NoRouteError()
        kept.sort(key=lambda r: r.duration_s)

        if len(kept) < want:
            fastest = kept[0]
            offset_base = min(max(0.10 * fastest.distance_mi, 2.0), 60.0)
            for fraction, side, mult in VIA_ATTEMPTS:
                if len(kept) >= want:
                    break
                via = _via_point(fastest, fraction, side, offset_base * mult)
                try:
                    raws = _request(client, token, [origin, via, destination], alternatives=False)
                except DirectionsError:
                    continue
                cand = _normalize(raws[0], duration_factor)
                if (
                    cand
                    and cand.duration_s <= fastest.duration_s * MAX_DURATION_RATIO
                    and not _is_duplicate(cand, kept)
                ):
                    kept.append(cand)
    finally:
        if owns:
            client.close()

    kept.sort(key=lambda r: r.duration_s)
    return [
        RouteData(f"route-{i}", f"Route {i}", r.coords, r.duration_s, r.distance_mi,
                  r.segment_durations_s)
        for i, r in enumerate(kept[:want], start=1)
    ]