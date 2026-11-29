"""Small, vectorised geometry helpers (numpy) used by the route matcher."""

import numpy as np

EARTH_RADIUS_MILES = 3958.7613


def haversine_miles(lat1, lon1, lat2, lon2):
    """Great-circle distance in miles. Accepts scalars or numpy arrays."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def to_unit_xyz(lat, lon):
    """Lat/lon in degrees -> points on the unit sphere, shape (n, 3).

    Straight-line (chord) distance between these points is a monotonic
    function of great-circle distance, so a k-d tree over them answers
    "nearest point on the earth" queries exactly.
    """
    lat = np.radians(np.asarray(lat, dtype=float))
    lon = np.radians(np.asarray(lon, dtype=float))
    cos_lat = np.cos(lat)
    return np.column_stack((cos_lat * np.cos(lon), cos_lat * np.sin(lon), np.sin(lat)))


def miles_to_chord(miles: float) -> float:
    """Great-circle miles -> chord length on the unit sphere."""
    return 2 * np.sin(miles / (2 * EARTH_RADIUS_MILES))


def chord_to_miles(chord):
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.clip(np.asarray(chord) / 2, 0.0, 1.0))


def densify(lats: np.ndarray, lons: np.ndarray, max_step_miles: float):
    """Insert points so no segment of the line is longer than ``max_step_miles``.

    Long straight interstate segments can have vertices miles apart; without
    this a station beside the middle of such a segment would look far away.
    Linear interpolation in lat/lon is fine at these short step lengths.
    """
    seg = haversine_miles(lats[:-1], lons[:-1], lats[1:], lons[1:])
    pieces = np.maximum(1, np.ceil(seg / max_step_miles).astype(int))
    if np.all(pieces == 1):
        return lats, lons
    seg_idx = np.repeat(np.arange(len(seg)), pieces)
    starts = np.repeat(np.cumsum(pieces) - pieces, pieces)
    t = (np.arange(seg_idx.size) - starts) / pieces[seg_idx]
    out_lat = lats[seg_idx] + (lats[seg_idx + 1] - lats[seg_idx]) * t
    out_lon = lons[seg_idx] + (lons[seg_idx + 1] - lons[seg_idx]) * t
    return np.append(out_lat, lats[-1]), np.append(out_lon, lons[-1])


def downsample(coords: list, max_points: int) -> list:
    """Keep at most ``max_points`` of a [lng, lat] list, always keeping both ends."""
    n = len(coords)
    if n <= max_points or max_points < 2:
        return coords
    idx = np.unique(np.linspace(0, n - 1, max_points).round().astype(int))
    return [coords[i] for i in idx]
