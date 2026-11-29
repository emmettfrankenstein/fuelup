from unittest import mock

import pytest
import requests
from django.core.management import call_command

from fuel.models import FuelStation
from fuel.services import exits
from fuel.services.exits import ExitRef, Junction


@pytest.mark.parametrize(
    "address,expected",
    [
        ("I-44, EXIT 283 & US-69", ExitRef("44", "283")),
        ("I-94, EXIT 143 & US-12 & SR-21", ExitRef("94", "143")),
        ("I-8, EXIT 119 & SR-85", ExitRef("8", "119")),
        ("I-80 EXIT 137A", ExitRef("80", "137")),
        ("I-10, EXIT #022", ExitRef("10", "22")),
        ("I-355 & SR-7", None),  # no exit number
        ("US-30, EXIT 5", None),  # not an interstate
        ("HWY 1", None),
    ],
)
def test_parse_exit(address, expected):
    assert exits.parse_exit(address) == expected


def test_best_junction_picks_matching_number_nearest_town():
    town = (36.534, -95.2246)  # Big Cabin, OK
    junctions = [
        Junction(36.50, -95.20, "282"),
        Junction(36.52, -95.21, "283"),
        Junction(35.00, -97.00, "283"),  # same number far away (another interstate segment)
        Junction(36.53, -95.22, "283A"),  # split exit right in town
    ]
    assert exits.best_junction(junctions, "283", *town) == junctions[3]


def test_best_junction_rejects_implausible_match():
    assert exits.best_junction([Junction(30.0, -90.0, "283")], "283", 36.534, -95.2246) is None


def test_overpass_query_targets_state_and_interstate():
    q = exits.overpass_query("OK", "44")
    assert '"ISO3166-2"="US-OK"' in q and "I[- ]?44([^0-9]|$)" in q and "motorway_junction" in q


def test_fetch_junctions_parses_nodes():
    session = mock.Mock()
    session.post.return_value.json.return_value = {
        "elements": [
            {"type": "node", "lat": 36.53, "lon": -95.22, "tags": {"highway": "motorway_junction", "ref": "283"}},
            {"type": "node", "lat": 1, "lon": 2, "tags": {}},
        ]
    }
    assert exits.fetch_junctions("OK", "44", session=session) == [Junction(36.53, -95.22, "283")]
    assert "US-OK" in session.post.call_args.kwargs["data"]["data"]


def test_locate_exits_groups_queries_and_survives_failures():
    stations = [
        {"opis_id": 7, "address": "I-44, EXIT 283 & US-69", "state": "OK", "town_lat": 36.534, "town_lng": -95.2246},
        {"opis_id": 8, "address": "I-44, EXIT 289", "state": "OK", "town_lat": 36.60, "town_lng": -95.15},
        {"opis_id": 9, "address": "I-8, EXIT 119", "state": "AZ", "town_lat": 32.95, "town_lng": -112.7},
        {"opis_id": 10, "address": "US-69", "state": "OK", "town_lat": 36.5, "town_lng": -95.2},
    ]
    calls = []

    def fetch(state, interstate):
        calls.append((state, interstate))
        if state == "AZ":
            raise requests.ConnectionError("down")
        return [Junction(36.53, -95.22, "283")]

    found = exits.locate_exits(stations, fetch, pause_seconds=0)
    assert sorted(calls) == [("AZ", "8"), ("OK", "44")]  # one query per (state, interstate)
    assert found == {7: {"latitude": 36.53, "longitude": -95.22, "exit_ref": "283", "interstate": "I-44"}}


CSV = """OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price
7,WOODSHED OF BIG CABIN,"I-44, EXIT 283 & US-69",Big Cabin,OK,307,3.00733333
20,PILOT #1243,"I-8, EXIT 119 & SR-85",Gila Bend,AZ,930,3.899
"""


@pytest.mark.django_db
def test_load_stations_uses_exit_file(tmp_path):
    prices = tmp_path / "prices.csv"
    prices.write_text(CSV)
    exit_file = tmp_path / "exits.csv"
    exit_file.write_text("opis_id,latitude,longitude,interstate,exit_ref\n7,36.5301,-95.2201,I-44,283\n")
    call_command("load_stations", csv=prices, exits=exit_file)
    big_cabin = FuelStation.objects.get(opis_id=7)
    assert (big_cabin.latitude, big_cabin.longitude, big_cabin.location_precision) == (36.5301, -95.2201, "exit")
    assert FuelStation.objects.get(opis_id=20).location_precision == "town"


@pytest.mark.django_db
def test_geocode_exits_command_writes_csv(tmp_path, monkeypatch):
    prices = tmp_path / "prices.csv"
    prices.write_text(CSV)
    call_command("load_stations", csv=prices, exits=tmp_path / "none.csv")
    monkeypatch.setattr(
        "fuel.services.exits.fetch_junctions",
        lambda state, interstate, url: [Junction(36.53, -95.22, "283")] if state == "OK" else [],
    )
    out = tmp_path / "exits.csv"
    call_command("geocode_exits", out=out, pause=0)
    lines = out.read_text().splitlines()
    assert lines[0] == "opis_id,latitude,longitude,interstate,exit_ref"
    assert lines[1:] == ["7,36.53,-95.22,I-44,283"]


@pytest.mark.django_db
def test_geocode_exits_resume_skips_known_and_keeps_them(tmp_path, monkeypatch):
    prices = tmp_path / "prices.csv"
    prices.write_text(CSV)
    call_command("load_stations", csv=prices, exits=tmp_path / "none.csv")
    out = tmp_path / "exits.csv"
    out.write_text("opis_id,latitude,longitude,interstate,exit_ref\n7,36.5,-95.2,I-44,283\n")
    asked = []

    def fake(state, interstate, url):
        asked.append(state)
        return [Junction(32.95, -112.7, "119")]

    monkeypatch.setattr("fuel.services.exits.fetch_junctions", fake)
    call_command("geocode_exits", out=out, pause=0, resume=True)
    assert asked == ["AZ"]  # Big Cabin was already located
    assert out.read_text().splitlines()[1:] == ["7,36.5,-95.2,I-44,283", "20,32.95,-112.7,I-8,119"]
