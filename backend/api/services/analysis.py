"""One /api/analyze/ request, end to end.

geocode -> routes -> checkpoints (with ETAs) -> ONE batched weather call
-> risk per checkpoint -> per-route score -> ranking -> JSON-ready dict.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Optional

from api.domain.checkpoints import sample_checkpoints
from api.domain.recommend import RouteCandidate, rank_routes
from api.domain.risk import Risk, assess
from api.domain.scoring import score_route
from api.services import directions, geocoding, weather

ROUTE_CACHE_TTL_S = 10 * 60
UNKNOWN_WARN_MILES = 0.5


def _resolve(spec: dict, token: str) -> geocoding.Place:
    """Use coordinates if the client sent them, otherwise geocode the text."""
    lat, lon = spec.get("lat"), spec.get("lon")
    if lat is not None and lon is not None:
        return geocoding.Place(spec.get("label") or f"{lat:.4f}, {lon:.4f}", float(lon), float(lat))
    return geocoding.resolve_place(spec["label"], token)


def _resolve_both(origin: dict, destination: dict, token: str):
    with ThreadPoolExecutor(max_workers=2) as pool:
        fo = pool.submit(_resolve, origin, token)
        fd = pool.submit(_resolve, destination, token)
        return fo.result(), fd.result()


def _routes(o: geocoding.Place, d: geocoding.Place, token: str, factor: float, cache):
    key = f"dir:{o.lon:.3f},{o.lat:.3f}:{d.lon:.3f},{d.lat:.3f}:{factor}"
    if cache is not None:
        hit = cache.get(key)
        if hit:
            return hit
    routes = directions.get_routes(
        (o.lon, o.lat), (d.lon, d.lat), token, duration_factor=factor
    )
    if cache is not None:
        cache.set(key, routes, ROUTE_CACHE_TTL_S)
    return routes

def find_routes(origin: dict, destination: dict, *, token: str, truck_factor: float = 1.0, cache=None):
    """Resolve both places and fetch routes (shared by analyze and heatmap)."""
    o, d = _resolve_both(origin, destination, token)
    return o, d, _routes(o, d, token, truck_factor, cache)

def _risk(r: Optional[Risk]):
    return None if r is None else {"level": int(r), "label": r.label}


def _checkpoint_json(cp, wx, a) -> dict:
    return {
        "index": cp.index,
        "mile": round(cp.mile, 1),
        "lon": round(cp.lon, 5),
        "lat": round(cp.lat, 5),
        "eta": cp.eta.isoformat(),
        "weather": None if wx is None else {
            "wind_mph": round(wx.wind_mph, 1),
            "rain_in_hr": round(wx.rain_in_hr, 3),
            "snow_in_hr": round(wx.snow_in_hr, 3),
            "forecast_hour": wx.forecast_hour.isoformat(),
        },
        "risk": None if a is None else _risk(a.risk),
        "hazards": None if a is None else {
            "wind": a.wind_risk.label, "rain": a.rain_risk.label, "snow": a.snow_risk.label,
        },
        "load_rule": None if a is None else a.load_rule,
    }


def analyze_trip(
    origin: dict,
    destination: dict,
    departure: datetime,
    load_lb: float,
    interval_miles: int,
    *,
    token: str,
    truck_factor: float = 1.0,
    cache=None,
) -> dict:
    o, d, routes = find_routes(
        origin, destination, token=token, truck_factor=truck_factor, cache=cache
    )

    # 1. checkpoints (with truck ETA) for every route
    samples = [
        sample_checkpoints(r.coords, r.duration_s, departure, interval_miles, r.segment_durations_s)
        for r in routes
    ]

    # 2. ONE weather lookup for every checkpoint of every route, at its own ETA
    flat = [c for cps in samples for c in cps]
    wx_flat = weather.fetch_weather_at(
        [(c.lon, c.lat) for c in flat], [c.eta for c in flat], cache=cache
    )

    # 3. risk + score per route
    out_routes, candidates, warnings = {}, [], []
    pos = 0
    for r, cps in zip(routes, samples):
        wxs = wx_flat[pos:pos + len(cps)]
        pos += len(cps)
        assessments = [
            assess(w.wind_mph, w.rain_in_hr, w.snow_in_hr, load_lb) if w else None for w in wxs
        ]
        score = score_route([c.mile for c in cps], [a.risk if a else None for a in assessments])
        candidates.append(RouteCandidate(r.id, r.name, r.duration_s, score))

        if score.unknown_miles > UNKNOWN_WARN_MILES:
            warnings.append(
                f"{r.name}: no forecast available for {score.unknown_miles:.0f} mi "
                "(beyond the forecast window or provider gap); these miles are not counted as Low."
            )
        if score.miles(Risk.NO_TRAVEL) > 0:
            warnings.append(f"{r.name} has {score.miles(Risk.NO_TRAVEL):.0f} mi rated No Travel.")

        out_routes[r.id] = {
            "id": r.id,
            "name": r.name,
            "geometry": {"type": "LineString",
                         "coordinates": [[round(x, 5), round(y, 5)] for x, y in r.coords]},
            "summary": {
                "distance_mi": round(r.distance_mi, 1),
                "duration_s": round(r.duration_s),
                "arrival_time": cps[-1].eta.isoformat(),
                "miles_by_risk": {k.name.lower(): round(score.miles(k), 1) for k in Risk},
                "unknown_miles": round(score.unknown_miles, 1),
                "avg_risk": round(score.avg_risk, 2),
                "max_risk": None if score.max_risk is None else score.max_risk.label,
            },
            "checkpoints": [_checkpoint_json(c, w, a) for c, w, a in zip(cps, wxs, assessments)],
        }

    # 4. strict lexicographic ranking
    ranking = rank_routes(candidates)
    for rid, rank in ranking.ranks.items():
        out_routes[rid]["rank"] = rank
        out_routes[rid]["recommended"] = rid == ranking.recommended_id

    if len(routes) < 3:
        warnings.insert(0, f"Only {len(routes)} distinct route(s) could be found for this trip.")

    return {
        "request": {
            "origin": o.as_dict(),
            "destination": d.as_dict(),
            "departure_time": departure.isoformat(),
            "load_weight_lb": load_lb,
            "interval_miles": interval_miles,
        },
        "routes": [out_routes[rid] for rid in ranking.order],   # best first
        "recommended_route_id": ranking.recommended_id,
        "reasons": ranking.reasons,
        "warnings": warnings,
    }