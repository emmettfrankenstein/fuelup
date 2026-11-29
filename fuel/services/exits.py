"""Locate truck stops at their exact interstate exit using OpenStreetMap.

About half the CSV addresses name an interstate exit ("I-44, EXIT 283 & US-69").
Interstate exit numbers are tagged in OpenStreetMap on ``highway=motorway_junction``
nodes. For each state we ask the Overpass API once for every numbered exit and the
motorways they sit on, then match stations by interstate and exit number.

If several exits match (a split exit, or the same number on two interstates near a
town), the one nearest the station's town wins. A match further than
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
    interstates: frozenset[str] = frozenset()  # {"44"}; empty if OSM doesn't say


def parse_exit(address: str) -> ExitRef | None:
    m = _EXIT.search(address or "")
    if not m:
        return None
    return ExitRef(interstate=str(int(m.group(1))), exit_number=str(int(m.group(2))))


def overpass_query(state: str) -> str:
    """Every numbered motorway exit in the state, plus the motorways they belong to."""
    return (
        "[out:json][timeout:300];"
        f'area["ISO3166-2"="US-{state}"][admin_level=4]->.s;'
        "node(area.s)[highway=motorway_junction][ref]->.j;"
        ".j out;"
        "way(bn.j)[highway=motorway][ref];"
        "out body;"
    )


_INTERSTATE = re.compile(r"\bI[- ]?(\d{1,3})\b")


def parse_junctions(data: dict) -> list[Junction]:
    """Overpass JSON -> junctions, each tagged with the interstates its motorways carry."""
    on_interstates: dict[int, set[str]] = {}
    for e in data.get("elements", []):
        if e.get("type") == "way":
            numbers = {str(int(n)) for n in _INTERSTATE.findall(e.get("tags", {}).get("ref", ""))}
            for node_id in e.get("nodes", []):
                on_interstates.setdefault(node_id, set()).update(numbers)
    return [
        Junction(e["lat"], e["lon"], e["tags"]["ref"], frozenset(on_interstates.get(e["id"], ())))
        for e in data.get("elements", [])
        if e.get("type") == "node" and "ref" in e.get("tags", {})
    ]


# Public Overpass servers; the first is tried first, the others take over when it is busy.
OVERPASS_MIRRORS = [
    OVERPASS_URL,
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]


def fetch_junctions(
    state: str,
    url: str | None = None,
    timeout: float = 320,
    session=None,
    attempts: int = 3,
    backoff_seconds: float = 20,
) -> list[Junction]:
    """One state's junctions. Busy servers (429/5xx, timeouts) are retried, rotating mirrors."""
    http = session or requests
    urls = [url] if url else OVERPASS_MIRRORS
    last_exc: Exception | None = None
    for attempt in range(attempts * len(urls)):
        target = urls[attempt % len(urls)]
        try:
            resp = http.post(
                target,
                data={"data": overpass_query(state)},
                timeout=timeout,
                headers={"User-Agent": "fuel-route-api/1.0 (one-off station geocoding)"},
            )
            resp.raise_for_status()
            return parse_junctions(resp.json())
        except (requests.RequestException, ValueError) as exc:
            last_exc = exc
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status is not None and status < 500 and status != 429:
                raise  # a bad query won't get better by retrying
            if (attempt + 1) % len(urls) == 0 and backoff_seconds:
                time.sleep(backoff_seconds * (attempt + 1) // len(urls))
    raise last_exc


def _numbers(ref: str) -> set[str]:
    """Exit numbers a junction ref covers: "283" -> {283}, "137A" -> {137}, "52A-B" / "1;2" -> {52} / {1, 2}."""
    return {str(int(n)) for n in re.findall(r"\d+", ref)}


def best_junction(junctions: list[Junction], ref: ExitRef, town_lat: float, town_lng: float):
    """The junction for this interstate + exit number nearest the town, or None if none is plausible."""
    best, best_miles = None, MAX_MILES_FROM_TOWN
    for j in junctions:
        if ref.exit_number in _numbers(j.ref) and (not j.interstates or ref.interstate in j.interstates):
            miles = float(geo.haversine_miles(town_lat, town_lng, j.lat, j.lng))
            if miles <= best_miles:
                best, best_miles = j, miles
    return best


def locate_exits(
    stations: list[dict],
    fetch: Callable[[str], list[Junction]],
    pause_seconds: float = 1.0,
    progress: Callable[[str], None] = lambda msg: None,
    on_group_done: Callable[[dict[int, dict]], None] = lambda found: None,
    skip_ids: set[int] = frozenset(),
) -> dict[int, dict]:
    """Return {opis_id: {"latitude", "longitude", "exit_ref", "interstate"}} for matched stations.

    ``stations`` rows need opis_id, address, state, town_lat, town_lng.
    ``fetch(state)`` returns that state's junctions (one Overpass query).
    ``on_group_done(found)`` runs after each state so callers can save progress.
    Stations in ``skip_ids`` (already located) are not queried again.
    """
    wanted: dict[str, list[tuple[dict, ExitRef]]] = {}
    for s in stations:
        ref = parse_exit(s["address"])
        if ref and s["opis_id"] not in skip_ids:
            wanted.setdefault(s["state"], []).append((s, ref))

    found: dict[int, dict] = {}
    for n, (state, group) in enumerate(sorted(wanted.items()), start=1):
        t0 = time.monotonic()
        try:
            junctions = fetch(state)
        except (requests.RequestException, ValueError) as exc:
            progress(f"[{n}/{len(wanted)}] {state}: failed ({exc}); keeping town centres")
            continue
        matched = 0
        for s, ref in group:
            j = best_junction(junctions, ref, s["town_lat"], s["town_lng"])
            if j:
                matched += 1
                found[s["opis_id"]] = {
                    "latitude": round(j.lat, 6),
                    "longitude": round(j.lng, 6),
                    "exit_ref": j.ref,
                    "interstate": f"I-{ref.interstate}",
                }
        secs = time.monotonic() - t0
        progress(f"[{n}/{len(wanted)}] {state}: {len(junctions)} exits in {secs:.0f}s, matched {matched}/{len(group)}")
        on_group_done(found)
        if pause_seconds:
            time.sleep(pause_seconds)  # be polite to the public Overpass server
    return found
