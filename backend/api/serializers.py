from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

MAX_DEPARTURE_DAYS = 14        # Open-Meteo forecasts reach 16 days; leave room for trip duration
PAST_GRACE = timedelta(minutes=5)
INTERVALS = (10, 25, 50)


class PlaceInputSerializer(serializers.Serializer):
    label = serializers.CharField(required=False, allow_blank=True, max_length=256)
    lat = serializers.FloatField(required=False, min_value=-90, max_value=90)
    lon = serializers.FloatField(required=False, min_value=-180, max_value=180)

    def validate(self, attrs):
        if ("lat" in attrs) != ("lon" in attrs):
            raise serializers.ValidationError("Provide both lat and lon, or neither.")
        if "lat" not in attrs and not attrs.get("label", "").strip():
            raise serializers.ValidationError("Provide coordinates or an address.")
        return attrs


class AnalyzeRequestSerializer(serializers.Serializer):
    origin = PlaceInputSerializer()
    destination = PlaceInputSerializer()
    departure_time = serializers.DateTimeField()
    load_weight_lb = serializers.FloatField(min_value=0, max_value=200_000)
    interval_miles = serializers.ChoiceField(choices=INTERVALS, default=25)

    def validate_departure_time(self, value):
        now = timezone.now()
        if value < now - PAST_GRACE:
            raise serializers.ValidationError("Departure time is in the past.")
        if value > now + timedelta(days=MAX_DEPARTURE_DAYS):
            raise serializers.ValidationError(
                f"Departure must be within {MAX_DEPARTURE_DAYS} days (forecast limit)."
            )
        return value