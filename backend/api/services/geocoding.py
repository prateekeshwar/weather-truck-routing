"""Mapbox Geocoding v6 (forward). Used for address autocomplete and as a
fallback when the client sends text instead of coordinates."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import httpx

GEOCODE_URL = "https://api.mapbox.com/search/geocode/v6/forward"
TIMEOUT_S = 10.0


class GeocodingError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message, self.status = message, status


class PlaceNotFound(GeocodingError):
    def __init__(self, query: str):
        super().__init__(f"Could not find a place matching '{query}'", 422)


@dataclass(frozen=True)
class Place:
    label: str
    lon: float
    lat: float

    def as_dict(self) -> dict:
        return {"label": self.label, "lon": self.lon, "lat": self.lat}


def _parse(feature: dict) -> Optional[Place]:
    try:
        lon, lat = feature["geometry"]["coordinates"][:2]  # GeoJSON order: lon, lat
        props = feature.get("properties", {})
        label = props.get("full_address") or ", ".join(
            p for p in (props.get("name"), props.get("place_formatted")) if p
        )
        return Place(label or f"{lat:.4f}, {lon:.4f}", float(lon), float(lat))
    except (KeyError, TypeError, ValueError):
        return None


def search_places(
    query: str,
    token: str,
    *,
    client: Optional[httpx.Client] = None,
    country: str = "us",
    limit: int = 5,
    autocomplete: bool = True,
) -> list[Place]:
    query = (query or "").replace(";", " ").strip()[:256]
    if len(query) < 2:
        return []
    if not token:
        raise GeocodingError("MAPBOX_TOKEN is not configured on the server", 500)

    params = {
        "q": query,
        "access_token": token,
        "limit": max(1, min(limit, 10)),
        "autocomplete": str(autocomplete).lower(),
    }
    if country:
        params["country"] = country

    owns = client is None
    client = client or httpx.Client(timeout=TIMEOUT_S)
    try:
        resp = client.get(GEOCODE_URL, params=params)
    except httpx.HTTPError as exc:
        raise GeocodingError(f"Geocoding service unreachable: {exc}") from exc
    finally:
        if owns:
            client.close()

    if resp.status_code in (401, 403):
        raise GeocodingError("Mapbox rejected the access token", 502)
    if resp.status_code == 429:
        raise GeocodingError("Geocoding rate limit reached, try again shortly", 429)
    if resp.status_code != 200:
        raise GeocodingError(f"Geocoding failed (HTTP {resp.status_code})")

    places = [_parse(f) for f in resp.json().get("features", [])]
    return [p for p in places if p]


def resolve_place(query: str, token: str, *, client: Optional[httpx.Client] = None) -> Place:
    """Best single match for a typed address (autocomplete off = full match)."""
    found = search_places(query, token, client=client, limit=1, autocomplete=False)
    if not found:
        raise PlaceNotFound(query)
    return found[0]