"""Glue: locations -> one routing call -> stations on the route -> cheapest plan."""

import time

from django.conf import settings
from django.core.cache import cache

from . import geo, geocoding
from .optimizer import plan_fuel_stops
from .routing import Route, get_provider
from .stations import get_index


def plan_trip(
    start_text: str, finish_text: str, start_fuel_gallons: float | None = None, stop_cost: float | None = None
) -> dict:
    t0 = time.perf_counter()
    cfg = settings.FUEL
    rng, mpg, corridor = cfg["VEHICLE_RANGE_MILES"], cfg["VEHICLE_MPG"], cfg["CORRIDOR_MILES"]
    tank_gallons = rng / mpg
    if start_fuel_gallons is None:
        start_fuel_gallons = tank_gallons
    if stop_cost is None:
        stop_cost = cfg["STOP_COST_USD"]
    calls = {"routing": 0, "geocoding": 0}

    start = geocoding.resolve(start_text, "start", calls)
    finish = geocoding.resolve(finish_text, "finish", calls)
    index = get_index()

    key = ":".join(
        str(v)
        for v in (
            "plan:v2",
            round(start.lat, 5), round(start.lng, 5), round(finish.lat, 5), round(finish.lng, 5),
            rng, mpg, corridor, round(start_fuel_gallons, 3),
            stop_cost, cfg["ROUTING_PROVIDER"], index.version,
        )
    )  # fmt: skip
    plan = cache.get(key)
    cache_hit = plan is not None
    if plan is None:
        route = _cached_route(start, finish, calls)
        plan = _build_plan(route, index, rng, mpg, corridor, start_fuel_gallons, stop_cost)
        cache.set(key, plan)

    return {
        "start": {"query": start_text, "label": start.label, "lat": start.lat, "lng": start.lng},
        "finish": {"query": finish_text, "label": finish.label, "lat": finish.lat, "lng": finish.lng},
        **plan,
        "vehicle": {
            "range_miles": rng,
            "mpg": mpg,
            "tank_gallons": tank_gallons,
            "start_fuel_gallons": start_fuel_gallons,
        },
        "stop_cost": stop_cost,
        "meta": {
            "routing_api_calls": calls["routing"],
            "geocoding_api_calls": calls["geocoding"],
            "cache_hit": cache_hit,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        },
    }


def _cached_route(start, finish, calls: dict) -> Route:
    """The route itself is cached separately, so changing e.g. start fuel reuses it."""
    provider_name = settings.FUEL["ROUTING_PROVIDER"]
    key = f"route:{provider_name}:{start.lat:.5f},{start.lng:.5f}:{finish.lat:.5f},{finish.lng:.5f}"
    route = cache.get(key)
    if route is None:
        calls["routing"] += 1
        route = get_provider().route((start.lat, start.lng), (finish.lat, finish.lng))
        cache.set(key, route)
    return route


def _build_plan(
    route: Route, index, rng: float, mpg: float, corridor: float, start_fuel_gallons: float, stop_cost: float
) -> dict:
    candidates = index.match_route(route.coordinates, corridor, route.distance_miles)
    purchases = plan_fuel_stops(
        positions=[c.mile for c in candidates],
        prices=[float(index.price[c.index]) for c in candidates],
        total_miles=route.distance_miles,
        range_miles=rng,
        mpg=mpg,
        start_fuel_miles=start_fuel_gallons * mpg,
        stop_cost=stop_cost,
    )

    stops = []
    for n, p in enumerate(purchases, start=1):
        c = candidates[p.stop]
        row = index.rows[c.index]
        price = float(row["price"])
        stops.append(
            {
                "stop": n,
                "opis_id": row["opis_id"],
                "name": row["name"],
                "address": row["address"],
                "city": row["city"],
                "state": row["state"],
                "lat": row["latitude"],
                "lng": row["longitude"],
                "mile_marker": round(c.mile, 1),
                "location_precision": row.get("location_precision", "town"),
                "distance_from_route_miles": round(c.offset_miles, 1),
                "price_per_gallon": round(price, 3),
                "fuel_in_tank_on_arrival_gallons": round(p.fuel_before_gallons, 2),
                "gallons": round(p.gallons, 2),
                "cost": round(p.gallons * price, 2),
            }
        )

    total_gallons_used = route.distance_miles / mpg
    gallons_bought = sum(p.gallons for p in purchases)
    full_coords = route.coordinates
    return {
        "distance_miles": round(route.distance_miles, 1),
        "duration_hours": round(route.duration_hours, 2),
        "fuel_stops": stops,
        "total_fuel_cost": round(sum(s["cost"] for s in stops), 2),
        "total_gallons_purchased": round(gallons_bought, 2),
        "total_gallons_used": round(total_gallons_used, 2),
        "stations_on_route": len(candidates),
        "routing_provider": route.provider,
        "route": {
            "type": "Feature",
            "properties": {"points_in_full_geometry": len(full_coords)},
            "geometry": {
                "type": "LineString",
                "coordinates": geo.downsample(full_coords, settings.FUEL["MAX_RESPONSE_POINTS"]),
            },
        },
    }
