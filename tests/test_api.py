import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from fuel.services.errors import UpstreamError

pytestmark = pytest.mark.django_db
URL = reverse("route-plan")


@pytest.fixture
def client():
    return APIClient()


def test_get_returns_plan(client, stations, fake_provider):
    r = client.get(URL, {"start": "New York, NY", "finish": "Los Angeles, CA"})
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["distance_miles"] == 2790.0
    assert body["start"]["label"] == "New York, NY"
    assert body["route"]["geometry"]["type"] == "LineString"
    assert body["map_url"].startswith("http://testserver/api/route/map/?start=New+York")
    assert body["meta"] == {**body["meta"], "routing_api_calls": 1, "geocoding_api_calls": 0, "cache_hit": False}

    stops = body["fuel_stops"]
    assert len(stops) >= 5  # 2,790 miles on a 500 mile tank
    # Costs add up, and the cheap Miami station is never used.
    assert body["total_fuel_cost"] == pytest.approx(sum(s["cost"] for s in stops), abs=0.01)
    assert all(s["state"] != "FL" for s in stops)
    for s in stops:
        assert s["cost"] == pytest.approx(s["gallons"] * s["price_per_gallon"], abs=0.02)
        assert s["fuel_in_tank_on_arrival_gallons"] >= 0
        assert s["gallons"] + s["fuel_in_tank_on_arrival_gallons"] <= 50.01
    # Full tank at the start, so purchases cover everything but the first 500 miles.
    assert body["total_gallons_purchased"] == pytest.approx((2790 - 500) / 10, abs=0.01)
    assert body["total_gallons_used"] == pytest.approx(279.0)


def test_never_more_than_500_miles_between_fuel(client, stations, fake_provider):
    body = client.get(URL, {"start": "New York, NY", "finish": "Los Angeles, CA"}).json()
    marks = [0.0] + [s["mile_marker"] for s in body["fuel_stops"]] + [body["distance_miles"]]
    assert max(b - a for a, b in zip(marks, marks[1:], strict=False)) <= 500.0 + 0.1


def test_post_json_and_partial_tank(client, stations, fake_provider):
    full = client.post(URL, {"start": "New York, NY", "finish": "Los Angeles, CA"}, format="json").json()
    partial = client.post(
        URL, {"start": "New York, NY", "finish": "Los Angeles, CA", "start_fuel_gallons": 25}, format="json"
    ).json()
    assert partial["total_fuel_cost"] > full["total_fuel_cost"]
    assert partial["vehicle"]["start_fuel_gallons"] == 25
    assert "start_fuel_gallons=25" in partial["map_url"]


def test_repeat_request_uses_cache_and_no_routing_call(client, stations, fake_provider):
    params = {"start": "New York, NY", "finish": "Los Angeles, CA"}
    client.get(URL, params)
    again = client.get(URL, params).json()
    assert again["meta"]["cache_hit"] is True and again["meta"]["routing_api_calls"] == 0
    assert fake_provider.calls == 1
    # A different start fuel re-plans but reuses the cached route.
    client.get(URL, {**params, "start_fuel_gallons": 10})
    assert fake_provider.calls == 1


def test_missing_params(client):
    r = client.get(URL)
    assert r.status_code == 400
    assert set(r.json()["error"]["message"]) == {"start", "finish"}


def test_start_fuel_over_tank(client):
    r = client.get(URL, {"start": "Chicago, IL", "finish": "Denver, CO", "start_fuel_gallons": 60})
    assert r.status_code == 400


def test_outside_usa(client, db):
    r = client.get(URL, {"start": "48.85, 2.35", "finish": "Denver, CO"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "location_outside_usa"


def test_canadian_city_is_rejected_without_geocoding(client, db, mocker):
    get = mocker.patch("fuel.services.geocoding.requests.get")
    r = client.get(URL, {"start": "Toronto, ON", "finish": "Chicago, IL"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "location_outside_usa"
    get.assert_not_called()


def test_unknown_location_without_network(client, db, mocker):
    mocker.patch("fuel.services.geocoding.requests.get").return_value.json.return_value = []
    r = client.get(URL, {"start": "Gotham City", "finish": "Denver, CO"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "location_not_found"


def test_gap_longer_than_range(client, db, fake_provider):
    # No stations loaded at all: a 2,790 mile trip cannot be done on one tank.
    r = client.get(URL, {"start": "New York, NY", "finish": "Los Angeles, CA"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "range_exceeded"


def test_routing_failure_is_502(client, stations, monkeypatch):
    class Down:
        def route(self, *a):
            raise UpstreamError("Routing service unreachable")

    monkeypatch.setattr("fuel.services.planner.get_provider", lambda: Down())
    r = client.get(URL, {"start": "New York, NY", "finish": "Los Angeles, CA"})
    assert r.status_code == 502 and r.json()["error"]["code"] == "upstream_error"


def test_map_page(client, stations, fake_provider):
    r = client.get(reverse("route-map"), {"start": "New York, NY", "finish": "Los Angeles, CA"})
    assert r.status_code == 200
    html = r.content.decode()
    assert "leaflet" in html and 'id="plan-data"' in html and "New York, NY" in html


def test_map_page_error(client, db):
    r = client.get(reverse("route-map"), {"start": "48.85, 2.35", "finish": "Denver, CO"})
    assert r.status_code == 400 and "outside the USA" in r.content.decode()


def test_health_and_root(client, stations):
    assert client.get(reverse("health")).json()["stations"] == len(stations)
    assert "example" in client.get(reverse("api-root")).json()


def test_stop_cost_trades_a_little_fuel_money_for_fewer_stops(client, stations, fake_provider):
    params = {"start": "New York, NY", "finish": "Los Angeles, CA"}
    pure = client.get(URL, {**params, "stop_cost": 0}).json()
    default = client.get(URL, params).json()
    costly = client.get(URL, {**params, "stop_cost": 200}).json()
    assert default["stop_cost"] == 15
    assert pure["total_fuel_cost"] <= default["total_fuel_cost"] <= costly["total_fuel_cost"]
    assert len(pure["fuel_stops"]) >= len(default["fuel_stops"]) >= len(costly["fuel_stops"])
    assert "stop_cost=0" in pure["map_url"]
    assert fake_provider.calls == 1  # one route, three plans


def test_map_page_uses_configured_tiles_and_sends_referrer(client, stations, fake_provider, settings):
    settings.FUEL = {**settings.FUEL, "MAP_TILE_URL": "https://tiles.test/{z}/{x}/{y}.png"}
    r = client.get(reverse("route-map"), {"start": "New York, NY", "finish": "Los Angeles, CA"})
    html = r.content.decode()
    assert "https://tiles.test/{z}/{x}/{y}.png" in html and "tile.openstreetmap.org" not in html
    # Tile servers need a Referer; Django's default policy would send none.
    assert r["Referrer-Policy"] == "strict-origin-when-cross-origin"
