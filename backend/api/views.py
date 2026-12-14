import httpx
from rest_framework.decorators import api_view
from rest_framework.response import Response

from django.conf import settings
from django.core.cache import cache
from rest_framework import status

from api.serializers import AnalyzeRequestSerializer
from api.services.analysis import analyze_trip
from api.services.directions import DirectionsError
from api.services.geocoding import GeocodingError, search_places
from api.services.weather import WeatherError
from api.services.heatmap import heatmap_for_trip

SERVICE_ERRORS = (DirectionsError, GeocodingError, WeatherError)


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



@api_view(["POST"])
def analyze(request):
    ser = AnalyzeRequestSerializer(data=request.data)
    ser.is_valid(raise_exception=True)          # -> 400 with per-field errors
    d = ser.validated_data
    try:
        result = analyze_trip(
            d["origin"], d["destination"], d["departure_time"],
            d["load_weight_lb"], int(d["interval_miles"]),
            token=settings.MAPBOX_TOKEN,
            truck_factor=settings.TRUCK_SPEED_FACTOR,
            cache=cache,
        )
    except SERVICE_ERRORS as exc:
        return Response({"error": exc.message}, status=exc.status)
    return Response(result)


@api_view(["GET"])
def geocode(request):
    q = request.query_params.get("q", "")
    try:
        places = search_places(q, settings.MAPBOX_TOKEN)
    except GeocodingError as exc:
        return Response({"error": exc.message}, status=exc.status)
    return Response({"results": [p.as_dict() for p in places]})

@api_view(["POST"])
def heatmap(request):
    ser = AnalyzeRequestSerializer(data=request.data)   # same body as analyze; interval is ignored
    ser.is_valid(raise_exception=True)
    d = ser.validated_data
    try:
        result = heatmap_for_trip(
            d["origin"], d["destination"], d["departure_time"], d["load_weight_lb"],
            token=settings.MAPBOX_TOKEN,
            truck_factor=settings.TRUCK_SPEED_FACTOR,
            cache=cache,
        )
    except SERVICE_ERRORS as exc:
        return Response({"error": exc.message}, status=exc.status)
    return Response(result)
