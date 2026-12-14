import httpx
from rest_framework.decorators import api_view
from rest_framework.response import Response


@api_view(["GET"])
def health(request):
    return Response({"status": "ok"})


@api_view(["GET"])
def sample_weather(request):
    """Proves the full chain: React -> Django -> third-party API."""
    lat = request.query_params.get("lat", "32.7767")    # Dallas
    lon = request.query_params.get("lon", "-96.7970")
    try:
        r = httpx.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "hourly": "wind_speed_10m,precipitation,snowfall",
                "wind_speed_unit": "mph",       # API converts units for us
                "precipitation_unit": "inch",
                "forecast_days": 2,
            },
            timeout=10,
        )
        r.raise_for_status()
    except httpx.HTTPError as exc:
        return Response({"error": f"Weather provider failed: {exc}"}, status=502)

    h = r.json()["hourly"]
    rows = [
        {"time": t, "wind_mph": w, "rain_in": p, "snow_in": s}
        for t, w, p, s in zip(
            h["time"][:6], h["wind_speed_10m"][:6], h["precipitation"][:6], h["snowfall"][:6]
        )
    ]
    return Response({"lat": lat, "lon": lon, "hours": rows})