"""Routing providers. Each makes exactly ONE HTTP call per route.

OSRM's public server is the default because it needs no key, so anyone can
clone the repo and run it. OpenRouteService (free key) is the alternative.
"""

import logging
from dataclasses import dataclass

import requests
from django.conf import settings

from .errors import NoRouteFound, UpstreamError

log = logging.getLogger(__name__)
METERS_PER_MILE = 1609.344
USER_AGENT = "fuel-route-api/1.0 (take-home assessment)"


@dataclass
class Route:
    coordinates: list[list[float]]  # [[lng, lat], ...] as in GeoJSON
    distance_miles: float
    duration_hours: float
    provider: str


class OSRMProvider:
    name = "osrm"

    def __init__(self, base_url: str | None = None, timeout: float | None = None):
        cfg = settings.FUEL
        self.base_url = (base_url or cfg["OSRM_URL"]).rstrip("/")
        self.timeout = timeout or cfg["HTTP_TIMEOUT_SECONDS"]

    def route(self, start: tuple[float, float], finish: tuple[float, float]) -> Route:
        (lat1, lng1), (lat2, lng2) = start, finish
        url = f"{self.base_url}/route/v1/driving/{lng1},{lat1};{lng2},{lat2}"
        params = {"overview": "full", "geometries": "geojson", "alternatives": "false", "steps": "false"}
        try:
            resp = requests.get(url, params=params, timeout=self.timeout, headers={"User-Agent": USER_AGENT})
        except requests.RequestException as exc:
            raise UpstreamError(f"Routing service unreachable: {exc}") from exc
        data = _json(resp)
        if data.get("code") == "NoRoute" or (resp.ok and not data.get("routes")):
            raise NoRouteFound("No drivable route between these locations.")
        if not resp.ok or data.get("code") != "Ok":
            raise UpstreamError(f"Routing service error: {data.get('message') or resp.status_code}")
        r = data["routes"][0]
        return Route(
            coordinates=r["geometry"]["coordinates"],
            distance_miles=r["distance"] / METERS_PER_MILE,
            duration_hours=r["duration"] / 3600,
            provider=self.name,
        )


class ORSProvider:
    name = "ors"

    def __init__(self, api_key: str | None = None, base_url: str | None = None, timeout: float | None = None):
        cfg = settings.FUEL
        self.api_key = api_key or cfg["ORS_API_KEY"]
        self.base_url = (base_url or cfg["ORS_URL"]).rstrip("/")
        self.timeout = timeout or cfg["HTTP_TIMEOUT_SECONDS"]
        if not self.api_key:
            raise UpstreamError("ROUTING_PROVIDER=ors needs ORS_API_KEY to be set.")

    def route(self, start: tuple[float, float], finish: tuple[float, float]) -> Route:
        (lat1, lng1), (lat2, lng2) = start, finish
        url = f"{self.base_url}/v2/directions/driving-hgv/geojson"
        body = {"coordinates": [[lng1, lat1], [lng2, lat2]], "instructions": False}
        headers = {"Authorization": self.api_key, "User-Agent": USER_AGENT}
        try:
            resp = requests.post(url, json=body, timeout=self.timeout, headers=headers)
        except requests.RequestException as exc:
            raise UpstreamError(f"Routing service unreachable: {exc}") from exc
        data = _json(resp)
        if not resp.ok:
            msg = (data.get("error") or {}).get("message") if isinstance(data.get("error"), dict) else data.get("error")
            if resp.status_code == 404 or (msg and "route" in str(msg).lower()):
                raise NoRouteFound(f"No drivable route between these locations. {msg or ''}".strip())
            raise UpstreamError(f"Routing service error: {msg or resp.status_code}")
        feature = data["features"][0]
        summary = feature["properties"]["summary"]
        return Route(
            coordinates=feature["geometry"]["coordinates"],
            distance_miles=summary["distance"] / METERS_PER_MILE,
            duration_hours=summary["duration"] / 3600,
            provider=self.name,
        )


def _json(resp: requests.Response) -> dict:
    try:
        return resp.json()
    except ValueError:
        return {}


def get_provider():
    name = settings.FUEL["ROUTING_PROVIDER"].lower()
    if name == "ors":
        return ORSProvider()
    if name == "osrm":
        return OSRMProvider()
    raise UpstreamError(f"Unknown ROUTING_PROVIDER {name!r}; use 'osrm' or 'ors'.")
