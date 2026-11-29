import pytest
from django.core.cache import cache

from fuel.models import FuelStation
from fuel.services import places, routing
from fuel.services.stations import reset_index


@pytest.fixture(autouse=True)
def _clean_state(settings):
    settings.FUEL = {**settings.FUEL, "ROUTING_PROVIDER": "osrm", "OSRM_URL": "http://osrm.test"}
    cache.clear()
    reset_index()
    yield
    cache.clear()
    reset_index()


def place(text):
    p = places.lookup_offline(text)
    assert p is not None, text
    return p


# A rough I-80/I-70-ish line from New York to Los Angeles through real towns.
CROSS_COUNTRY = [
    "New York, NY", "Harrisburg, PA", "Columbus, OH", "Indianapolis, IN", "Saint Louis, MO",
    "Oklahoma City, OK", "Amarillo, TX", "Albuquerque, NM", "Flagstaff, AZ", "Barstow, CA", "Los Angeles, CA",
]  # fmt: skip


class FakeProvider:
    """Stands in for OSRM: returns a fixed line and counts calls."""

    name = "fake"

    def __init__(self, towns=CROSS_COUNTRY, miles=2790.0, hours=41.0):
        self.coords = [[place(t).lng, place(t).lat] for t in towns]
        self.miles, self.hours = miles, hours
        self.calls = 0

    def route(self, start, finish):
        self.calls += 1
        return routing.Route(self.coords, self.miles, self.hours, self.name)


@pytest.fixture
def fake_provider(monkeypatch):
    provider = FakeProvider()
    monkeypatch.setattr("fuel.services.planner.get_provider", lambda: provider)
    return provider


def make_station(opis_id, town, price, name=None):
    p = place(town)
    city, state = town.split(", ")
    return FuelStation(
        opis_id=opis_id,
        name=name or f"STOP {opis_id}",
        address="I-00, EXIT 1",
        city=city,
        state=state,
        price=price,
        latitude=p.lat,
        longitude=p.lng,
    )


@pytest.fixture
def stations(db):
    """A handful of stations along CROSS_COUNTRY, plus one far off the route."""
    rows = [
        make_station(1, "Harrisburg, PA", "3.50"),
        make_station(2, "Columbus, OH", "3.10"),
        make_station(3, "Indianapolis, IN", "3.30"),
        make_station(4, "Saint Louis, MO", "2.90"),
        make_station(5, "Oklahoma City, OK", "2.80"),
        make_station(6, "Amarillo, TX", "3.00"),
        make_station(7, "Albuquerque, NM", "3.20"),
        make_station(8, "Flagstaff, AZ", "3.60"),
        make_station(9, "Barstow, CA", "4.50"),
        make_station(10, "Miami, FL", "1.00"),  # cheap but nowhere near the route
    ]
    FuelStation.objects.bulk_create(rows)
    return rows
