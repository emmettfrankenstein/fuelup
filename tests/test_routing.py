import pytest
import requests

from fuel.services.errors import NoRouteFound, UpstreamError
from fuel.services.routing import ORSProvider, OSRMProvider, get_provider


def osrm_ok():
    return {
        "code": "Ok",
        "routes": [
            {"distance": 160934.4, "duration": 7200, "geometry": {"coordinates": [[-87.6, 41.8], [-88.0, 41.0]]}}
        ],
    }


def test_osrm_parses_route_with_one_call(mocker):
    get = mocker.patch("fuel.services.routing.requests.get")
    get.return_value.ok = True
    get.return_value.json.return_value = osrm_ok()
    route = OSRMProvider().route((41.8, -87.6), (41.0, -88.0))
    assert route.distance_miles == pytest.approx(100.0)
    assert route.duration_hours == pytest.approx(2.0)
    assert route.coordinates[0] == [-87.6, 41.8]
    assert get.call_count == 1
    url = get.call_args.args[0]
    assert url.endswith("/route/v1/driving/-87.6,41.8;-88.0,41.0")  # OSRM wants lng,lat
    assert get.call_args.kwargs["params"]["overview"] == "full"


def test_osrm_no_route(mocker):
    get = mocker.patch("fuel.services.routing.requests.get")
    get.return_value.ok = False
    get.return_value.json.return_value = {"code": "NoRoute", "message": "Impossible route"}
    with pytest.raises(NoRouteFound):
        OSRMProvider().route((21.3, -157.8), (41.0, -88.0))


def test_osrm_network_error(mocker):
    mocker.patch("fuel.services.routing.requests.get", side_effect=requests.ConnectionError("boom"))
    with pytest.raises(UpstreamError):
        OSRMProvider().route((41.8, -87.6), (41.0, -88.0))


def test_ors_parses_route(mocker):
    post = mocker.patch("fuel.services.routing.requests.post")
    post.return_value.ok = True
    post.return_value.json.return_value = {
        "features": [
            {
                "geometry": {"coordinates": [[-87.6, 41.8], [-88.0, 41.0]]},
                "properties": {"summary": {"distance": 160934.4, "duration": 3600}},
            }
        ]
    }
    route = ORSProvider(api_key="test-key").route((41.8, -87.6), (41.0, -88.0))
    assert route.distance_miles == pytest.approx(100.0)
    assert post.call_args.kwargs["headers"]["Authorization"] == "test-key"


def test_ors_requires_key(settings):
    settings.FUEL = {**settings.FUEL, "ORS_API_KEY": ""}
    with pytest.raises(UpstreamError):
        ORSProvider()


def test_get_provider(settings):
    assert isinstance(get_provider(), OSRMProvider)
    settings.FUEL = {**settings.FUEL, "ROUTING_PROVIDER": "nope"}
    with pytest.raises(UpstreamError):
        get_provider()
