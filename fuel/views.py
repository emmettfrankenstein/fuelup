from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import render
from django.urls import reverse
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .serializers import RoutePlanSerializer, RouteRequestSerializer
from .services.errors import RouteError
from .services.planner import plan_trip
from .services.stations import get_index


def _error(code: str, message, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _plan_from_params(data):
    """Validate input and plan the trip. Returns (plan, None) or (None, error Response)."""
    serializer = RouteRequestSerializer(data=data)
    if not serializer.is_valid():
        return None, _error("invalid_request", serializer.errors, status.HTTP_400_BAD_REQUEST)
    v = serializer.validated_data
    try:
        return plan_trip(v["start"], v["finish"], v.get("start_fuel_gallons"), v.get("stop_cost")), None
    except RouteError as exc:
        return None, _error(exc.code, exc.message, exc.status_code)


@api_view(["GET", "POST"])
def route_plan(request):
    """Plan a trip: route, cheapest fuel stops and total fuel cost.

    GET  /api/route/?start=Chicago, IL&finish=Denver, CO
    POST /api/route/  {"start": "Chicago, IL", "finish": "Denver, CO"}
    """
    data = request.data if request.method == "POST" else request.query_params
    plan, error = _plan_from_params(data)
    if error:
        return error
    params = {"start": plan["start"]["query"], "finish": plan["finish"]["query"]}
    for extra in ("start_fuel_gallons", "stop_cost"):
        if extra in data:
            params[extra] = data[extra]
    plan["map_url"] = request.build_absolute_uri(reverse("route-map") + "?" + urlencode(params))
    return Response(RoutePlanSerializer(plan).data)


def route_map(request):
    """The same plan drawn on a Leaflet map (HTML), for humans and the demo."""
    plan, error = _plan_from_params(request.GET)
    if error:
        return render(request, "fuel/map.html", {"error": error.data["error"]}, status=error.status_code)
    tiles = {"url": settings.FUEL["MAP_TILE_URL"], "attribution": settings.FUEL["MAP_TILE_ATTRIBUTION"]}
    return render(request, "fuel/map.html", {"plan": plan, "tiles": tiles})


@api_view(["GET"])
def health(request):
    index = get_index()
    return Response(
        {
            "status": "ok" if len(index) else "no_stations_loaded",
            "stations": len(index),
            "routing_provider": settings.FUEL["ROUTING_PROVIDER"],
        }
    )


@api_view(["GET"])
def api_root(request):
    example = urlencode({"start": "New York, NY", "finish": "Los Angeles, CA"})
    return Response(
        {
            "plan_route": request.build_absolute_uri(reverse("route-plan")),
            "route_map": request.build_absolute_uri(reverse("route-map")),
            "health": request.build_absolute_uri(reverse("health")),
            "example": request.build_absolute_uri(reverse("route-plan") + "?" + example),
        }
    )
