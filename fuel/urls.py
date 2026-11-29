from django.urls import path

from . import views

urlpatterns = [
    path("", views.api_root, name="api-root"),
    path("api/route/", views.route_plan, name="route-plan"),
    path("api/route/map/", views.route_map, name="route-map"),
    path("api/health/", views.health, name="health"),
]
