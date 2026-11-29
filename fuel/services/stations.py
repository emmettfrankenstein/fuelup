"""In-memory index of fuel stations and matching them to a route.

All ~6,700 US stations are loaded from the database once per process into
numpy arrays. Matching a route then takes a few milliseconds:

1. densify the route line so points are at most 0.5 miles apart;
2. build a k-d tree over those points (on the unit sphere);
3. for every station inside the route's bounding box, ask the tree for the
   nearest route point within the corridor. That point's cumulative distance
   is the station's mile marker along the route.
"""

import hashlib
import threading
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from . import geo

DENSIFY_STEP_MILES = 0.5


@dataclass(frozen=True)
class Candidate:
    index: int  # row in StationIndex arrays
    mile: float  # distance from the start, along the route
    offset_miles: float  # straight-line distance from the route line


class StationIndex:
    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.lat = np.array([r["latitude"] for r in rows], dtype=float)
        self.lng = np.array([r["longitude"] for r in rows], dtype=float)
        self.price = np.array([float(r["price"]) for r in rows], dtype=float)
        self.xyz = geo.to_unit_xyz(self.lat, self.lng) if rows else np.empty((0, 3))
        digest = hashlib.sha1()
        for r in rows:
            digest.update(f"{r['opis_id']}:{r['price']}:{r['latitude']:.5f}:{r['longitude']:.5f};".encode())
        self.version = digest.hexdigest()[:12]

    def __len__(self) -> int:
        return len(self.rows)

    def match_route(self, coords: list[list[float]], corridor_miles: float, route_miles: float | None = None):
        """Stations within ``corridor_miles`` of the route, sorted by mile marker."""
        if len(self) == 0 or len(coords) < 2:
            return []
        line = np.asarray(coords, dtype=float)
        lats, lngs = geo.densify(line[:, 1], line[:, 0], DENSIFY_STEP_MILES)
        steps = geo.haversine_miles(lats[:-1], lngs[:-1], lats[1:], lngs[1:])
        cumulative = np.concatenate(([0.0], np.cumsum(steps)))
        # Scale the geometry length to the router's reported distance so the
        # destination sits exactly at route_miles.
        if route_miles and cumulative[-1] > 0:
            cumulative *= route_miles / cumulative[-1]

        # Cheap bounding-box prefilter (1 degree of latitude ~ 69 miles).
        pad = corridor_miles / 69.0 + 0.01
        lng_pad = pad / max(np.cos(np.radians(min(abs(lats).max(), 80))), 0.1)
        in_box = np.flatnonzero(
            (self.lat >= lats.min() - pad)
            & (self.lat <= lats.max() + pad)
            & (self.lng >= lngs.min() - lng_pad)
            & (self.lng <= lngs.max() + lng_pad)
        )
        if in_box.size == 0:
            return []

        tree = cKDTree(geo.to_unit_xyz(lats, lngs))
        chord, nearest = tree.query(self.xyz[in_box], k=1, distance_upper_bound=geo.miles_to_chord(corridor_miles))
        hit = np.isfinite(chord)
        offsets = geo.chord_to_miles(chord[hit])
        miles = cumulative[nearest[hit]]
        found = [
            Candidate(index=int(i), mile=float(m), offset_miles=float(o))
            for i, m, o in zip(in_box[hit], miles, offsets, strict=True)
        ]
        found.sort(key=lambda c: (c.mile, self.price[c.index]))
        return found


_lock = threading.Lock()
_index: StationIndex | None = None


def get_index() -> StationIndex:
    global _index
    if _index is None:
        with _lock:
            if _index is None:
                from fuel.models import FuelStation

                fields = (
                    "opis_id",
                    "name",
                    "address",
                    "city",
                    "state",
                    "price",
                    "latitude",
                    "longitude",
                    "location_precision",
                )
                _index = StationIndex(list(FuelStation.objects.values(*fields)))
    return _index


def reset_index() -> None:
    """Drop the cached index (after reloading stations, and in tests)."""
    global _index
    with _lock:
        _index = None
