"""Locate truck stops at their exact interstate exit using OpenStreetMap.

About half the CSV addresses name an interstate exit ("I-44, EXIT 283 & US-69").
Interstate exit numbers are tagged in OpenStreetMap on ``highway=motorway_junction``
nodes, so for each (state, interstate) pair we ask the Overpass API once for every
numbered exit on that interstate in that state, then match stations by exit number.

If one exit number appears more than once (a split exit, or a number reused after a
state line), the one nearest the station's town wins. A match further than
``MAX_MILES_FROM_TOWN`` from the town is rejected as implausible.

This runs once, offline, through ``manage.py geocode_exits``. Its output is a CSV that
``load_stations`` reads, so requests never call Overpass.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass

import requests

from . import geo

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
MAX_MILES_FROM_TOWN = 30.0

# "I-44, EXIT 283", "I-94 EXIT 143", "I-80 & I-35, EXIT 137A", "I 10, EXIT #22"
_EXIT = re.compile(r"\bI-?\s?(\d{1,3})\b[^,]*?,?\s*EXIT\s*#?\s*(\d+)\s*([A-Z])?\b", re.I)


@dataclass(frozen=True)
class ExitRef:
    interstate: str  # "44"
    exit_number: str  # "283"


@dataclass(frozen=True)
class Junction:
    lat: float
    lng: float
    ref: str


def parse_exit(address: str) -> ExitRef | None:
    m = _EXIT.search(address or "")
    if not m:
        return None
    return ExitRef(interstate=str(int(m.group(1))), exit_number=str(int(m.group(2))))


def overpass_query(state: str, interstate: str) -> str:
    return (
        "[out:json][timeout:60];"
        f'area["ISO3166-2"="US-{state}"][admin_level=4]->.s;'
        f'way(area.s)[highway=motorway][ref~"(^|;) *I[- ]?{interstate}([^0-9]|$)"];'
        "node(w)[highway=motorway_junction][ref];"
        "out;"
    )


def fetch_junctions(
    state: str, interstate: str, url: str = OVERPASS_URL, timeout: float = 90, session=None
) -> list[Junction]:
    http = session or requests
    resp = http.post(
        url,
        data={"data": overpass_query(state, interstate)},
        timeout=timeout,
        headers={"User-Agent": "fuel-route-api/1.0 (one-off station geocoding)"},
    )
    resp.raise_for_status()
    return [
        Junction(lat=e["lat"], lng=e["lon"], ref=e["tags"]["ref"])
        for e in resp.json().get("elements", [])
        if e.get("type") == "node" and "ref" in e.get("tags", {})
    ]


def _numbers(ref: str) -> set[str]:
    """Exit numbers a junction ref covers: "283" -> {283}, "137A" -> {137}, "52A-B" / "1;2" -> {52} / {1, 2}."""
    return {str(int(n)) for n in re.findall(r"\d+", ref)}


def best_junction(junctions: list[Junction], exit_number: str, town_lat: float, town_lng: float):
    """The junction with this exit number nearest the town, or None if none is plausible."""
    best, best_miles = None, MAX_MILES_FROM_TOWN
    for j in junctions:
        if exit_number in _numbers(j.ref):
            miles = float(geo.haversine_miles(town_lat, town_lng, j.lat, j.lng))
            if miles <= best_miles:
                best, best_miles = j, miles
    return best


def locate_exits(
    stations: list[dict],
    fetch: Callable[[str, str], list[Junction]],
    pause_seconds: float = 1.0,
    progress: Callable[[str], None] = lambda msg: None,
    on_group_done: Callable[[dict[int, dict]], None] = lambda found: None,
    skip_ids: set[int] = frozenset(),
) -> dict[int, dict]:
    """Return {opis_id: {"latitude", "longitude", "exit_ref", "interstate"}} for matched stations.

    ``stations`` rows need opis_id, address, state, town_lat, town_lng.
    ``fetch(state, interstate)`` returns that interstate's junctions in that state.
    ``on_group_done(found)`` runs after each query so callers can save progress.
    Stations in ``skip_ids`` (already located) are not queried again.
    """
    wanted: dict[tuple[str, str], list[tuple[dict, ExitRef]]] = {}
    for s in stations:
        ref = parse_exit(s["address"])
        if ref and s["opis_id"] not in skip_ids:
            wanted.setdefault((s["state"], ref.interstate), []).append((s, ref))

    found: dict[int, dict] = {}
    for n, ((state, interstate), group) in enumerate(sorted(wanted.items()), start=1):
        try:
            junctions = fetch(state, interstate)
        except (requests.RequestException, ValueError) as exc:
            progress(f"[{n}/{len(wanted)}] I-{interstate} {state}: failed ({exc}); keeping town centres")
            continue
        matched = 0
        for s, ref in group:
            j = best_junction(junctions, ref.exit_number, s["town_lat"], s["town_lng"])
            if j:
                matched += 1
                found[s["opis_id"]] = {
                    "latitude": round(j.lat, 6),
                    "longitude": round(j.lng, 6),
                    "exit_ref": j.ref,
                    "interstate": f"I-{interstate}",
                }
        progress(f"[{n}/{len(wanted)}] I-{interstate} {state}: {len(junctions)} exits, matched {matched}/{len(group)}")
        on_group_done(found)
        if pause_seconds:
            time.sleep(pause_seconds)  # be polite to the public Overpass server
    return found
