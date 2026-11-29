class RouteError(Exception):
    """A problem the client should hear about, with an HTTP status to use."""

    status_code = 400
    code = "route_error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class LocationNotFound(RouteError):
    status_code = 400
    code = "location_not_found"


class LocationOutsideUSA(RouteError):
    status_code = 400
    code = "location_outside_usa"


class NoRouteFound(RouteError):
    status_code = 422
    code = "no_route"


class UnreachableLeg(RouteError):
    """Some stretch of the route is longer than the tank range with no station."""

    status_code = 422
    code = "range_exceeded"


class UpstreamError(RouteError):
    status_code = 502
    code = "upstream_error"
