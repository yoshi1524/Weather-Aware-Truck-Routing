from django.urls import path
from .views import analyze_route_view, geocode_view, health_view

urlpatterns = [
    path("health/", health_view, name="health"),
    path("geocode/", geocode_view, name="geocode"),
    path("routes/analyze/", analyze_route_view, name="analyze-route"),
]
