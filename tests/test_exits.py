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


def test_best_junction_picks_matching_interstate_and_number_nearest_town():
    town = (36.534, -95.2246)  # Big Cabin, OK
    junctions = [
        Junction(36.50, -95.20, "282", frozenset({"44"})),
        Junction(36.53, -95.21, "283", frozenset({"35"})),  # right number, wrong interstate
        Junction(35.00, -97.00, "283", frozenset({"44"})),  # right exit, too far from town
        Junction(36.52, -95.23, "283A", frozenset({"44"})),
        Junction(36.60, -95.30, "283", frozenset({"44"})),
    ]
    assert exits.best_junction(junctions, ExitRef("44", "283"), *town) == junctions[3]


def test_best_junction_accepts_junction_without_interstate_info():
    j = Junction(36.53, -95.22, "283")
    assert exits.best_junction([j], ExitRef("44", "283"), 36.534, -95.2246) == j


def test_best_junction_rejects_implausible_match():
    assert exits.best_junction([Junction(30.0, -90.0, "283")], ExitRef("44", "283"), 36.534, -95.2246) is None


def test_overpass_query_targets_state():
    q = exits.overpass_query("OK")
    assert '"ISO3166-2"="US-OK"' in q and "motorway_junction" in q and "way(bn.j)" in q


OVERPASS_JSON = {
    "elements": [
        {"type": "node", "id": 1, "lat": 36.53, "lon": -95.22, "tags": {"highway": "motorway_junction", "ref": "283"}},
        {"type": "node", "id": 2, "lat": 36.0, "lon": -95.9, "tags": {"highway": "motorway_junction", "ref": "5"}},
        {"type": "way", "id": 10, "nodes": [9, 1, 8], "tags": {"highway": "motorway", "ref": "I 44;US 69"}},
        {"type": "way", "id": 11, "nodes": [2], "tags": {"highway": "motorway", "ref": "I-244"}},
    ]
}


def test_parse_junctions_tags_interstates():
    assert exits.parse_junctions(OVERPASS_JSON) == [
        Junction(36.53, -95.22, "283", frozenset({"44"})),
        Junction(36.0, -95.9, "5", frozenset({"244"})),
    ]


def test_fetch_junctions_posts_query():
    session = mock.Mock()
    session.post.return_value.json.return_value = OVERPASS_JSON
    assert len(exits.fetch_junctions("OK", session=session)) == 2
    assert "US-OK" in session.post.call_args.kwargs["data"]["data"]


def test_locate_exits_one_query_per_state_and_survives_failures():
    stations = [
        {"opis_id": 7, "address": "I-44, EXIT 283 & US-69", "state": "OK", "town_lat": 36.534, "town_lng": -95.2246},
        {"opis_id": 8, "address": "I-35, EXIT 289", "state": "OK", "town_lat": 36.60, "town_lng": -95.15},
        {"opis_id": 9, "address": "I-8, EXIT 119", "state": "AZ", "town_lat": 32.95, "town_lng": -112.7},
        {"opis_id": 10, "address": "US-69", "state": "OK", "town_lat": 36.5, "town_lng": -95.2},
    ]
    calls = []

    def fetch(state):
        calls.append(state)
        if state == "AZ":
            raise requests.ConnectionError("down")
        return [Junction(36.53, -95.22, "283", frozenset({"44"}))]

    found = exits.locate_exits(stations, fetch, pause_seconds=0)
    assert sorted(calls) == ["AZ", "OK"]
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
        lambda state, url: [Junction(36.53, -95.22, "283")] if state == "OK" else [],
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

    def fake(state, url):
        asked.append(state)
        return [Junction(32.95, -112.7, "119")]

    monkeypatch.setattr("fuel.services.exits.fetch_junctions", fake)
    call_command("geocode_exits", out=out, pause=0, resume=True)
    assert asked == ["AZ"]  # Big Cabin was already located
    assert out.read_text().splitlines()[1:] == ["7,36.5,-95.2,I-44,283", "20,32.95,-112.7,I-8,119"]


def _response(status, payload=None):
    resp = mock.Mock(status_code=status)
    resp.json.return_value = payload or {}
    if status >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(f"{status}", response=resp)
    return resp


def test_fetch_junctions_retries_busy_servers_across_mirrors():
    session = mock.Mock()
    session.post.side_effect = [_response(502), _response(504), _response(200, OVERPASS_JSON)]
    assert len(exits.fetch_junctions("OK", session=session, backoff_seconds=0)) == 2
    used = [c.args[0] for c in session.post.call_args_list]
    assert used == exits.OVERPASS_MIRRORS[:3]


def test_fetch_junctions_gives_up_after_attempts():
    session = mock.Mock()
    session.post.side_effect = lambda *a, **k: _response(502)
    with pytest.raises(requests.HTTPError):
        exits.fetch_junctions("OK", url="http://one.test", session=session, attempts=2, backoff_seconds=0)
    assert session.post.call_count == 2


def test_fetch_junctions_does_not_retry_bad_request():
    session = mock.Mock()
    session.post.side_effect = [_response(400)]
    with pytest.raises(requests.HTTPError):
        exits.fetch_junctions("OK", session=session, backoff_seconds=0)
    assert session.post.call_count == 1
