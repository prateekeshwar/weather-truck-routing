from django.urls import path
from . import views

urlpatterns = [
    path("health/", views.health),
    path("sample-weather/", views.sample_weather),
    path("analyze/", views.analyze),
    path("geocode/", views.geocode),
    path("heatmap/", views.heatmap),
]
