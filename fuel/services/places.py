"""Offline US place lookup: "City, ST" or ZIP code -> coordinates.

Backed by the ``zipcodes`` package, which bundles every US ZIP code with its
city, state and centre point. That covers 7,527 of the 7,531 US rows in the
fuel CSV on an exact match and the rest after normalising spaces (e.g.
"De Forest" -> "DeForest"), so station placement and most user input need no
geocoding API at all.
"""

import re
from dataclasses import dataclass
from functools import lru_cache

import zipcodes

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN",
    "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH",
    "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT",
    "VT", "VA", "WA", "WV", "WI", "WY",
}  # fmt: skip

STATE_NAMES = {
    "ALABAMA": "AL", "ALASKA": "AK", "ARIZONA": "AZ", "ARKANSAS": "AR", "CALIFORNIA": "CA",
    "COLORADO": "CO", "CONNECTICUT": "CT", "DELAWARE": "DE", "DISTRICT OF COLUMBIA": "DC",
    "FLORIDA": "FL", "GEORGIA": "GA", "HAWAII": "HI", "IDAHO": "ID", "ILLINOIS": "IL",
    "INDIANA": "IN", "IOWA": "IA", "KANSAS": "KS", "KENTUCKY": "KY", "LOUISIANA": "LA",
    "MAINE": "ME", "MARYLAND": "MD", "MASSACHUSETTS": "MA", "MICHIGAN": "MI", "MINNESOTA": "MN",
    "MISSISSIPPI": "MS", "MISSOURI": "MO", "MONTANA": "MT", "NEBRASKA": "NE", "NEVADA": "NV",
    "NEW HAMPSHIRE": "NH", "NEW JERSEY": "NJ", "NEW MEXICO": "NM", "NEW YORK": "NY",
    "NORTH CAROLINA": "NC", "NORTH DAKOTA": "ND", "OHIO": "OH", "OKLAHOMA": "OK", "OREGON": "OR",
    "PENNSYLVANIA": "PA", "RHODE ISLAND": "RI", "SOUTH CAROLINA": "SC", "SOUTH DAKOTA": "SD",
    "TENNESSEE": "TN", "TEXAS": "TX", "UTAH": "UT", "VERMONT": "VT", "VIRGINIA": "VA",
    "WASHINGTON": "WA", "WEST VIRGINIA": "WV", "WISCONSIN": "WI", "WYOMING": "WY",
}  # fmt: skip


# Canadian provinces/territories: show up in the fuel CSV and in user input.
NON_US_REGIONS = {"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"}


@dataclass(frozen=True)
class Place:
    lat: float
    lng: float
    label: str


def _key(city: str) -> str:
    city = city.upper().replace(".", "").replace("'", "")
    city = re.sub(r"^(ST|SAINT|STE|SAINTE|FT|MT)\s", lambda m: _ABBR[m.group(1)] + " ", city)
    return re.sub(r"[^A-Z]", "", city)


_ABBR = {"ST": "SAINT", "SAINT": "SAINT", "STE": "SAINTE", "SAINTE": "SAINTE", "FT": "FORT", "MT": "MOUNT"}


@lru_cache(maxsize=1)
def _index():
    """Build {(city_key, state): Place} and {zip: Place}, once per process."""
    primary: dict[tuple[str, str], list] = {}
    alternate: dict[tuple[str, str], list] = {}
    names: dict[tuple[str, str], str] = {}
    by_zip: dict[str, Place] = {}
    for z in zipcodes.list_all():
        if z["state"] not in US_STATES or not z["lat"]:
            continue
        lat, lng = float(z["lat"]), float(z["long"])
        by_zip[z["zip_code"]] = Place(lat, lng, f"{z['city']}, {z['state']} {z['zip_code']}")
        key = (_key(z["city"]), z["state"])
        primary.setdefault(key, []).append((lat, lng))
        names.setdefault(key, z["city"])
        for alt in z["acceptable_cities"]:
            alternate.setdefault((_key(alt), z["state"]), []).append((lat, lng))
            names.setdefault((_key(alt), z["state"]), alt.title())

    by_city: dict[tuple[str, str], Place] = {}
    for source in (alternate, primary):  # primary names win over "acceptable" alternates
        for key, pts in source.items():
            lat = sum(p[0] for p in pts) / len(pts)
            lng = sum(p[1] for p in pts) / len(pts)
            by_city[key] = Place(lat, lng, f"{names[key]}, {key[1]}")
    return by_city, by_zip


def find_city(city: str, state: str) -> Place | None:
    state = state.strip().upper()
    state = STATE_NAMES.get(state, state)
    return _index()[0].get((_key(city), state))


def find_zip(zip_code: str) -> Place | None:
    return _index()[1].get(zip_code.strip()[:5])


_COORDS = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*$")
_ZIP = re.compile(r"^\s*(\d{5})(?:-\d{4})?\s*$")
_CITY_STATE = re.compile(r"^\s*(.+?)\s*,\s*([A-Za-z .]+?)\s*(?:,?\s*(?:USA|US|United States))?\s*$", re.I)


def parse_coordinates(text: str) -> tuple[float, float] | None:
    m = _COORDS.match(text)
    if not m:
        return None
    lat, lng = float(m.group(1)), float(m.group(2))
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None
    return lat, lng


def names_non_us_region(text: str) -> bool:
    """True for input like "Toronto, ON" or "Calgary, Canada"."""
    m = _CITY_STATE.match(text)
    if not m:
        return False
    region = m.group(2).strip().upper()
    return region in NON_US_REGIONS or region in {"CANADA", "MEXICO"}


def lookup_offline(text: str) -> Place | None:
    """Resolve "lat,lng", a ZIP or "City, ST" without any network call."""
    if coords := parse_coordinates(text):
        return Place(coords[0], coords[1], f"{coords[0]:.5f},{coords[1]:.5f}")
    if m := _ZIP.match(text):
        return find_zip(m.group(1))
    if m := _CITY_STATE.match(text):
        return find_city(m.group(1), m.group(2))
    return None
