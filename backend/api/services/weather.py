"""Open-Meteo hourly forecast client (batched, cached, unit-safe).

Design notes
  * One request covers many coordinates (comma-separated lat/lon lists).
  * Rain = `rain` + `showers`. We never use `precipitation`, because it also
    contains snowfall (water equivalent) and would double count snow.
  * Units are requested as mph/inch but each response's `hourly_units` is
    still checked and converted, so a surprise unit cannot silently corrupt
    risk levels.
  * Failures degrade to `None` (unknown) instead of crashing the analysis;
    only a total failure raises WeatherError.
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Sequence

import httpx

log = logging.getLogger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARS = "wind_speed_10m,rain,showers,snowfall"
CHUNK_SIZE = 40            # coordinates per request (keeps URLs short)
TIMEOUT_S = 10.0
MAX_ATTEMPTS = 3
MAX_CHUNK_WORKERS = 3
CACHE_TTL_S = 30 * 60
COORD_DECIMALS = 2         # ~1.1 km grid; neighbouring checkpoints share cache entries

# epoch-hour -> (wind_mph, rain_in_per_hr, snow_in_per_hr)
Series = dict


class WeatherError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message, self.status = message, status


@dataclass(frozen=True)
class WeatherPoint:
    wind_mph: float
    rain_in_hr: float
    snow_in_hr: float
    forecast_hour: datetime   # the forecast hour actually used (UTC)


# --------------------------------------------------------------------------
# Unit conversion
# --------------------------------------------------------------------------
def to_mph(value: float, unit: str) -> float:
    u = (unit or "mp/h").strip().lower().replace(" ", "")
    if u in ("mp/h", "mph"):
        return value
    if u in ("km/h", "kmh"):
        return value / 1.609344
    if u in ("m/s", "ms"):
        return value * 2.2369363
    if u in ("kn", "kt", "kts", "knots"):
        return value * 1.1507794
    raise WeatherError(f"Unexpected wind unit from weather provider: {unit!r}")


def to_inches(value: float, unit: str) -> float:
    u = (unit or "inch").strip().lower()
    if u in ("inch", "in", "inches"):
        return value
    if u == "mm":
        return value / 25.4
    if u == "cm":
        return value / 2.54
    raise WeatherError(f"Unexpected precipitation unit from weather provider: {unit!r}")


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------
def _epoch(t: Any) -> int:
    """Accept unix seconds (requested) or ISO strings (treated as UTC)."""
    if isinstance(t, (int, float)):
        return int(t)
    dt = datetime.fromisoformat(str(t))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def parse_location(loc: dict) -> Series:
    """One Open-Meteo location object -> {epoch_hour: (wind, rain, snow)}."""
    hourly = loc.get("hourly") or {}
    units = loc.get("hourly_units") or {}
    times = hourly.get("time") or []
    wind = hourly.get("wind_speed_10m") or []
    rain = hourly.get("rain") or []
    showers = hourly.get("showers") or []
    snow = hourly.get("snowfall") or []

    series: Series = {}
    for i, t in enumerate(times):
        try:
            w, r, sh, sn = wind[i], rain[i], showers[i], snow[i]
        except IndexError:
            continue
        if w is None or r is None or sh is None or sn is None:
            continue  # incomplete hour -> unknown, never "Low"
        series[_epoch(t)] = (
            to_mph(w, units.get("wind_speed_10m", "mp/h")),
            to_inches(r, units.get("rain", "inch")) + to_inches(sh, units.get("showers", "inch")),
            to_inches(sn, units.get("snowfall", "inch")),
        )
    return series


def nearest_hour(series: Optional[Series], when: datetime) -> Optional[tuple[int, tuple]]:
    """Forecast for the hour closest to `when`, or None if outside the data."""
    if not series:
        return None
    key = int(round(when.timestamp() / 3600.0)) * 3600
    vals = series.get(key)
    return (key, vals) if vals is not None else None


# --------------------------------------------------------------------------
# HTTP with retry
# --------------------------------------------------------------------------
def _get_with_retry(client: httpx.Client, params: dict, sleep=time.sleep) -> Any:
    last: Exception | None = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            resp = client.get(FORECAST_URL, params=params)
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 429:   # retrying immediately worsens rate-limit throttling
                raise WeatherError(
                    "Weather provider rate limit reached, please wait a moment and try again",
                    status=429,
                )
            if resp.status_code == 400:   # our request is wrong; retrying won't help
                raise WeatherError(f"Weather provider rejected the request: {resp.text[:200]}")
            last = WeatherError(f"Weather provider returned HTTP {resp.status_code}")
        except httpx.HTTPError as exc:
            last = exc
        if attempt < MAX_ATTEMPTS - 1:
            sleep(0.5 * (3 ** attempt))   # 0.5s, 1.5s
    raise WeatherError(f"Weather provider unavailable: {last}")


def _fetch_chunk(
    client: httpx.Client,
    chunk: list[tuple],
    s_date: str,
    e_date: str,
    sleep,
) -> dict[tuple, Series]:
    params = {
        "latitude": ",".join(f"{k[1]:.{COORD_DECIMALS}f}" for k in chunk),
        "longitude": ",".join(f"{k[0]:.{COORD_DECIMALS}f}" for k in chunk),
        "hourly": HOURLY_VARS,
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timeformat": "unixtime",
        "timezone": "GMT",
        "start_date": s_date,
        "end_date": e_date,
    }
    data = _get_with_retry(client, params, sleep)
    locs = data if isinstance(data, list) else [data]
    if len(locs) != len(chunk):
        raise WeatherError("Weather provider returned an unexpected number of locations")
    return {k: parse_location(loc) for k, loc in zip(chunk, locs)}


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
def _round(pt: tuple) -> tuple:
    return (round(pt[0], COORD_DECIMALS), round(pt[1], COORD_DECIMALS))


def fetch_series(
    points: Sequence[tuple],
    start: datetime,
    end: datetime,
    *,
    client: Optional[httpx.Client] = None,
    cache=None,
    sleep=time.sleep,
) -> list[Optional[Series]]:
    """Hourly series for each (lon, lat) covering [start, end] (UTC dates).

    Returns a list aligned with `points`; an entry is None if its data could
    not be fetched. Raises WeatherError only if *every* lookup failed.
    `cache` is any object with get(key) / set(key, value, timeout) (e.g.
    django.core.cache.cache).
    """
    if not points:
        return []
    s_date = start.astimezone(timezone.utc).date().isoformat()
    e_date = end.astimezone(timezone.utc).date().isoformat()

    keys = [_round(p) for p in points]
    unique = list(dict.fromkeys(keys))      # de-duplicate, keep order
    results: dict[tuple, Optional[Series]] = {}

    def ckey(k):
        return f"om:{k[1]:.{COORD_DECIMALS}f}:{k[0]:.{COORD_DECIMALS}f}:{s_date}:{e_date}"

    missing = []
    for k in unique:
        hit = cache.get(ckey(k)) if cache is not None else None
        if hit is not None:
            results[k] = hit
        else:
            missing.append(k)

    owns = client is None
    client = client or httpx.Client(timeout=httpx.Timeout(TIMEOUT_S, connect=5.0))
    chunks = [missing[i:i + CHUNK_SIZE] for i in range(0, len(missing), CHUNK_SIZE)]
    failures = 0
    last_error: Optional[WeatherError] = None

    def handle_result(chunk: list[tuple], parsed: dict[tuple, Series]):
        for k, series in parsed.items():
            results[k] = series
            if cache is not None and series:
                cache.set(ckey(k), series, CACHE_TTL_S)

    def handle_error(chunk: list[tuple], exc: WeatherError):
        nonlocal failures, last_error
        if exc.status == 429:
            raise exc
        log.warning("Weather chunk failed: %s", exc.message)
        last_error = exc
        failures += len(chunk)
        for k in chunk:
            results[k] = None

    try:
        if owns and len(chunks) > 1:
            with ThreadPoolExecutor(max_workers=min(MAX_CHUNK_WORKERS, len(chunks))) as pool:
                futs = [(c, pool.submit(_fetch_chunk, client, c, s_date, e_date, sleep)) for c in chunks]
                for c, fut in futs:
                    try:
                        handle_result(c, fut.result())
                    except WeatherError as exc:
                        handle_error(c, exc)
        else:
            for c in chunks:
                try:
                    handle_result(c, _fetch_chunk(client, c, s_date, e_date, sleep))
                except WeatherError as exc:
                    handle_error(c, exc)
    finally:
        if owns:
            client.close()

    if missing and failures == len(missing):
        if last_error and last_error.status == 429:
            raise last_error
        raise WeatherError("Weather data is currently unavailable, please try again shortly")
    return [results.get(k) for k in keys]


def fetch_weather_at(
    points: Sequence[tuple],
    times: Sequence[datetime],
    **kwargs,
) -> list[Optional[WeatherPoint]]:
    """Weather for points[i] at times[i] (nearest forecast hour). None = unknown."""
    if len(points) != len(times):
        raise ValueError("points and times must have the same length")
    if not points:
        return []
    start, end = min(times), max(times) + timedelta(hours=1)
    series = fetch_series(points, start, end, **kwargs)
    out: list[Optional[WeatherPoint]] = []
    for s, t in zip(series, times):
        hit = nearest_hour(s, t)
        if hit is None:
            out.append(None)
        else:
            key, (w, r, sn) = hit
            out.append(WeatherPoint(w, r, sn, datetime.fromtimestamp(key, tz=timezone.utc)))
    return out