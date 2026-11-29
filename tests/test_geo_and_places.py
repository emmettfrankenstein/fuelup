import numpy as np
import pytest

from fuel.services import geo, geocoding, places
from fuel.services.errors import LocationNotFound, LocationOutsideUSA


def test_haversine_known_distance():
    # New York to Los Angeles is about 2,445 miles as the crow flies.
    assert geo.haversine_miles(40.7128, -74.0060, 34.0522, -118.2437) == pytest.approx(2445, rel=0.01)


def test_densify_caps_segment_length():
    lats, lngs = geo.densify(np.array([40.0, 40.0]), np.array([-100.0, -99.0]), 0.5)
    steps = geo.haversine_miles(lats[:-1], lngs[:-1], lats[1:], lngs[1:])
    assert steps.max() <= 0.5 + 1e-9
    assert (lats[0], lngs[0], lats[-1], lngs[-1]) == (40.0, -100.0, 40.0, -99.0)


def test_chord_round_trip():
    assert geo.chord_to_miles(geo.miles_to_chord(5.0)) == pytest.approx(5.0)


def test_downsample_keeps_ends():
    coords = [[i, i] for i in range(10_000)]
    out = geo.downsample(coords, 100)
    assert len(out) == 100 and out[0] == coords[0] and out[-1] == coords[-1]


@pytest.mark.parametrize(
    "text,label",
    [
        ("Chicago, IL", "Chicago, IL"),
        ("chicago, illinois", "Chicago, IL"),
        ("St. Louis, MO", "Saint Louis, MO"),
        ("Ft Worth, TX", "Fort Worth, TX"),
        ("De Forest, WI", "Deforest, WI"),
        ("Los Angeles, CA, USA", "Los Angeles, CA"),
        ("10001", "New York, NY 10001"),
        ("41.88, -87.63", "41.88000,-87.63000"),
    ],
)
def test_offline_lookup(text, label):
    assert places.lookup_offline(text).label == label


def test_offline_lookup_misses():
    assert places.lookup_offline("Springfield") is None
    assert places.lookup_offline("Toronto, ON") is None


def test_resolve_rejects_coordinates_outside_usa():
    with pytest.raises(LocationOutsideUSA):
        geocoding.resolve("51.5, -0.12", "start", {})  # London


def test_resolve_requires_text():
    with pytest.raises(LocationNotFound):
        geocoding.resolve("  ", "start", {})


def test_resolve_falls_back_to_nominatim_once(mocker):
    get = mocker.patch("fuel.services.geocoding.requests.get")
    get.return_value.json.return_value = [{"lat": "38.8977", "lon": "-77.0365", "display_name": "White House"}]
    calls = {}
    p = geocoding.resolve("1600 Pennsylvania Ave NW, Washington DC", "start", calls)
    assert (p.lat, p.lng, calls["geocoding"]) == (38.8977, -77.0365, 1)
    # Second time is served from cache.
    geocoding.resolve("1600 Pennsylvania Ave NW, Washington DC", "start", calls)
    assert get.call_count == 1 and calls["geocoding"] == 1


def test_resolve_unknown_place(mocker):
    mocker.patch("fuel.services.geocoding.requests.get").return_value.json.return_value = []
    with pytest.raises(LocationNotFound):
        geocoding.resolve("Atlantis under the sea", "finish", {})
