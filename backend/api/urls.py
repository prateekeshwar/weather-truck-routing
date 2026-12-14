from django.urls import path
from . import views

urlpatterns = [
    path("health/", views.health),
    path("sample-weather/", views.sample_weather),
]