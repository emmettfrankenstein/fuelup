import pytest

from fuel.services.stations import get_index
from tests.conftest import FakeProvider


def test_matches_only_stations_near_route(stations):
    route = FakeProvider()
    found = get_index().match_route(route.coords, corridor_miles=5, route_miles=route.miles)
    ids = [get_index().rows[c.index]["opis_id"] for c in found]
    assert ids == [1, 2, 3, 4, 5, 6, 7, 8, 9]  # in order along the route; Miami excluded
    miles = [c.mile for c in found]
    assert miles == sorted(miles)
    assert all(c.offset_miles < 0.5 for c in found)  # towns are vertices of the fake route


def test_mile_markers_scale_to_router_distance(stations):
    route = FakeProvider()
    found = get_index().match_route(route.coords, 5, route_miles=route.miles)
    assert found[-1].mile < route.miles
    # Barstow is about 120 road miles from LA.
    assert route.miles - found[-1].mile == pytest.approx(120, abs=40)


def test_corridor_width_matters(stations):
    # A line 20 miles north of Columbus, OH only matches it with a wide corridor.
    coords = [[-84.0, 40.25], [-82.0, 40.25]]
    assert get_index().match_route(coords, corridor_miles=5) == []
    assert len(get_index().match_route(coords, corridor_miles=25)) == 1


def test_empty_index(db):
    assert get_index().match_route([[-84, 40], [-83, 40]], 5) == []
