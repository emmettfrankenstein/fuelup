"""Turn a user's start/finish text into coordinates inside the USA.

Order of attempts:
1. Offline: "lat,lng", a 5-digit ZIP, or "City, ST" (see ``places``). No HTTP.
2. Online fallback for anything else (a street address, a landmark): one
   Nominatim search, restricted to the US. Results are cached.
"""

import hashlib
import logging

import requests
from django.conf import settings
from django.core.cache import cache

from . import places
from .errors import LocationNotFound, LocationOutsideUSA, UpstreamError
from .routing import USER_AGENT

log = logging.getLogger(__name__)

# Rough boxes around the 50 states. Coordinates outside all of them are rejected
# before any routing call. (OSRM can't route to Hawaii from the mainland anyway.)
US_BOXES = [
    (24.4, 49.5, -125.0, -66.8),  # contiguous states
    (51.2, 71.5, -179.9, -129.9),  # Alaska
    (18.8, 22.4, -160.3, -154.7),  # Hawaii
]


def in_usa(lat: float, lng: float) -> bool:
    return any(s <= lat <= n and w <= lng <= e for s, n, w, e in US_BOXES)


def resolve(text: str, field: str, counter: dict) -> places.Place:
    """Resolve ``text`` to a Place. ``counter['geocoding']`` counts HTTP calls made."""
    text = (text or "").strip()
    if not text:
        raise LocationNotFound(f"'{field}' is required.")

    if places.names_non_us_region(text):
        raise LocationOutsideUSA(f"'{text}' ({field}) is outside the USA.")
    place = places.lookup_offline(text)
    if place is None and places.parse_coordinates(text) is None:
        place = _nominatim(text, counter)
    if place is None:
        raise LocationNotFound(f"Could not find '{text}' ({field}). Try 'City, ST', a ZIP code or 'lat,lng'.")
    if not in_usa(place.lat, place.lng):
        raise LocationOutsideUSA(f"'{text}' ({field}) is outside the USA.")
    return place


def _nominatim(text: str, counter: dict) -> places.Place | None:
    key = "geocode:" + hashlib.sha1(text.lower().encode()).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached or None  # "" caches a miss
    cfg = settings.FUEL
    counter["geocoding"] = counter.get("geocoding", 0) + 1
    try:
        resp = requests.get(
            f"{cfg['NOMINATIM_URL'].rstrip('/')}/search",
            params={"q": text, "format": "jsonv2", "countrycodes": "us", "limit": 1},
            headers={"User-Agent": USER_AGENT},
            timeout=cfg["HTTP_TIMEOUT_SECONDS"],
        )
        resp.raise_for_status()
        results = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise UpstreamError(f"Geocoding service unavailable: {exc}") from exc
    place = None
    if results:
        r = results[0]
        place = places.Place(float(r["lat"]), float(r["lon"]), r.get("display_name", text))
    cache.set(key, place or "")
    return place
