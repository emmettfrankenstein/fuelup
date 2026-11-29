# Fuel Route API

A Django REST API that takes a start and finish anywhere in the USA and returns:

- the driving route (GeoJSON, plus a ready-to-open map page),
- the **cheapest set of fuel stops** along it for a truck with a **500-mile range**,
- how many gallons to buy at each stop, and the **total fuel cost** at **10 mpg**.

It makes **one routing API call per new route** (zero for a repeated one), no
geocoding calls for normal input, and answers in tens of milliseconds once the
route is back.

```http
GET /api/route/?start=New York, NY&finish=Los Angeles, CA
```

## Quick start

Python 3.12+ (Django 6.1 needs it).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python manage.py migrate
python manage.py load_stations        # loads + places 6,626 US stations, ~3 s, no network
                                      # (uses data/station-exits.csv for exact exit positions when present)
python manage.py runserver
```

Then open <http://127.0.0.1:8000/api/route/map/?start=New%20York,%20NY&finish=Los%20Angeles,%20CA>
or import `postman/fuel-route-api.postman_collection.json` into Postman.

No API keys are needed. Settings are environment variables (see `.env.example`).

## API

### `GET /api/route/` or `POST /api/route/`

| Parameter | Required | Example | Notes |
|---|---|---|---|
| `start` | yes | `Chicago, IL` | `City, ST`, `City, State`, a ZIP (`60601`), `lat,lng`, or a street address |
| `finish` | yes | `Houston, TX` | same formats |
| `start_fuel_gallons` | no | `25` | fuel in the tank at the start, 0 to 50. Default: full (50) |
| `stop_cost` | no | `0` | USD charged per stop when choosing stops (driver time). Default 15. `0` = pure cheapest fuel |

POST takes the same fields as JSON: `{"start": "Chicago, IL", "finish": "Houston, TX"}`.

Response (trimmed; from a live run, 6 stops in total):

```json
{
  "start":  {"query": "New York, NY", "label": "New York, NY", "lat": 40.7554, "lng": -73.9829},
  "finish": {"query": "Los Angeles, CA", "label": "Los Angeles, CA", "lat": 34.0326, "lng": -118.2779},
  "distance_miles": 2798.6,
  "total_fuel_cost": 706.64,
  "total_gallons_purchased": 229.85,
  "total_gallons_used": 279.86,
  "fuel_stops": [
    {
      "stop": 1,
      "opis_id": 72445,
      "name": "SHEETZ #639",
      "address": "I-80 Exit 223",
      "city": "Youngstown", "state": "OH",
      "lat": 41.1239, "lng": -80.7675,
      "location_precision": "exit",
      "mile_marker": 397.4,
      "distance_from_route_miles": 0.0,
      "price_per_gallon": 3.059,
      "fuel_in_tank_on_arrival_gallons": 10.26,
      "gallons": 36.07,
      "cost": 110.35
    }
  ],
  "stations_on_route": 370,
  "vehicle": {"range_miles": 500, "mpg": 10, "tank_gallons": 50, "start_fuel_gallons": 50},
  "stop_cost": 15.0,
  "map_url": "http://127.0.0.1:8000/api/route/map/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA",
  "route": {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[-73.98, 40.75], "..."]}},
  "routing_provider": "osrm",
  "meta": {"routing_api_calls": 1, "geocoding_api_calls": 0, "cache_hit": false, "elapsed_ms": 1848.4}
}
```

`meta` shows exactly how many external calls the request made and how long it took.

### `GET /api/route/map/`

Same parameters. Returns an HTML page with the route, numbered fuel stops and a
cost summary on a MapLibre GL map. The JSON response links to it in `map_url`.
Tiles come from [OpenFreeMap](https://openfreemap.org/): free OpenStreetMap
vector tiles with no API key or sign-up, which apps may use (the OpenStreetMap
Foundation's own tile servers don't allow that). Set `MAP_STYLE_URL` to use
another style.

### `GET /api/health/`

Station count and routing provider.

### Errors

Errors are JSON `{"error": {"code": "...", "message": "..."}}`:

| Status | Code | When |
|---|---|---|
| 400 | `invalid_request` | missing or invalid parameters |
| 400 | `location_not_found` / `location_outside_usa` | input can't be found, or isn't in the USA |
| 422 | `no_route` | no drivable route (e.g. Hawaii to the mainland) |
| 422 | `range_exceeded` | a stretch longer than 500 miles has no station |
| 502 | `upstream_error` | the routing service failed |

## How it works

```
start, finish ──► places (offline)  ──► routing provider (1 HTTP call, cached)
                                              │ full route geometry
                                              ▼
           stations index (in memory) ──► match stations to the route (k-d tree)
                                              │ stations sorted by mile marker
                                              ▼
                                         optimizer (greedy, provably optimal)
                                              │
                                              ▼
                                       JSON / map page
```

### 1. Placing the stations, once, offline

The CSV gives highway exits (`I-44, EXIT 283 & US-69`), not street addresses.
Street geocoders (Nominatim, the Census geocoder) can't match those reliably,
and at one request per second 6,600 stations would take about two hours. So
stations are placed in two offline steps, and requests never geocode:

1. **Exact exit, when the address names one.** 3,507 of the 6,626 stations do, and 3,240 of those (92%) were found.
   `python manage.py geocode_exits` asks the OpenStreetMap
   [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API) once per
   state for every numbered `motorway_junction` and the interstates it sits on,
   and matches stations by interstate and exit number (nearest to the town if
   several match; rejected if over 30 miles away). Busy servers are retried
   across public Overpass mirrors. The result is committed as
   `data/station-exits.csv`, so it runs once, not per request or per setup.
2. **Town centre otherwise.** `python manage.py load_stations` uses the
   [`zipcodes`](https://pypi.org/project/zipcodes/) package, which bundles every
   US ZIP code with its coordinates. Every one of the 7,531 US rows is placed
   (a small normaliser handles `St.`/`Saint`, `Ft`/`Fort`, `De Forest`/`DeForest`).

Each stop in the response says which it is (`location_precision`: `exit` or `town`).
`load_stations` also:

- skips the 620 Canadian rows, since routes are always in the USA;
- merges the 905 repeated rows for the same OPIS truck stop, keeping its lowest price;
- stores coordinates in the database, so requests never geocode stations.

### 2. Start and finish

`City, ST`, ZIP codes and coordinates are resolved offline from the same data.
Only free text (a street address or landmark) falls back to one
[Nominatim](https://nominatim.org/) call, which is cached. Coordinates outside
the 50 states and Canadian inputs are rejected before any routing call.

### 3. One routing call

The default provider is the public [OSRM](https://project-osrm.org/) server: free,
no key, and one request returns distance, duration and the full route geometry.
Set `ROUTING_PROVIDER=ors` and `ORS_API_KEY=...` to use
[OpenRouteService](https://openrouteservice.org/) instead (its `driving-hgv`
truck profile). Routes and whole plans are cached (Django cache, 24 h), so a
repeated request makes no external calls.

### 4. Which stations are on the route

All stations are loaded into numpy arrays once per process. For each route the
line is densified to points at most 0.5 miles apart, a SciPy k-d tree is built
over them (on the unit sphere, so distances are true great-circle distances),
and every station in the route's bounding box is matched to its nearest route
point. Stations within `CORRIDOR_MILES` (default 5, allowing for town-centre
placement) count as on route, and the matched point's distance gives the
station's mile marker. This takes a few milliseconds for a cross-country trip.

### 5. The cheapest plan

`fuel/services/optimizer.py` solves the fixed-route "gas station problem"
(Khuller, Malekian and Mestre, *To fill or not to fill*, 2007). It minimises

```
fuel cost + stop_cost × number of stops
```

| Live run | Default (`stop_cost=15`) | Pure cheapest (`stop_cost=0`) |
|---|---|---|
| New York to Los Angeles | 6 stops, $706.64 | 14 stops, $701.38 |
| Chicago to Houston | 2 stops, $170.10 | 5 stops, $169.26 |
| Seattle to Miami | 7 stops, $861.69 | 19 stops, $849.84 |
| Denver to Phoenix | 1 stop, $111.85 | 6 stops, $108.47 |

**Why a stop cost.** The pure cheapest plan is mathematically right but looks
wrong to a driver. On the live New York to Los Angeles run it made 14 stops,
including top-ups of 1.4 and 1.5 gallons to reach a station a cent cheaper,
and on Denver to Phoenix it stopped for 0.15 gallons ($0.45). A stop costs
15 to 20 minutes of driver time, so by default each stop is charged $15
(`STOP_COST_USD`, or `stop_cost` per request). That removes the silly
top-ups for a tiny rise in fuel spend. `stop_cost=0` gives the pure minimum.

**How.** An exact dynamic program built on a property of optimal plans: at
every stop you either fill the tank, or buy just enough to reach the next stop
empty. So the fuel on arrival at a stop is either zero or a full tank minus the
distance from the previous stop, which keeps the states few. Leaving full
doesn't depend on how you arrived, and "buy just enough" is a prefix minimum
over sorted arrival levels. About 25 ms for 370 stations on a 2,800-mile route.

**Checked three ways in the tests:** against a brute-force solver on hundreds of
random trips with and without a stop cost, and, with `stop_cost=0`, against
the textbook greedy rule, which is provably optimal without a stop cost:

> At each station, look ahead one tank (500 miles).
> If a cheaper station is in range, buy only enough to reach the first one.
> Otherwise fill up here and drive to the cheapest station in range.

## Assumptions

- **The truck starts with a full tank** (50 gallons), and `total_fuel_cost` is
  the fuel bought during the trip, excluding the stop cost. The plan usually
  finishes nearly empty. Pass `start_fuel_gallons` to start with less.
- **Optimal means cheapest, counting each stop as $15 of driver time** (see above).
  The detour to reach a station (at most `CORRIDOR_MILES` from the route) is not charged.
- **Stations without an interstate exit in their address sit at their town centre**,
  accurate to a few miles. In a big city such a stop may be across town.
- Prices are the `Retail Price` column, taken as current.

## Performance

- 1 routing call per new route, 0 geocoding calls for `City, ST`/ZIP/`lat,lng` input.
- With the route in hand, matching and optimising a 2,800-mile trip takes about 40 ms
  (including loading the station index on first use). A cached request takes under 1 ms.
- Overall latency is dominated by the routing call: 0.6 to 1.4 s per new route on the public OSRM server in the live smoke test (1.8 to 2.7 s for the very first request, which also loads the station index). Repeats take under 1 ms server-side.
- The response carries at most 1,500 route points (`MAX_RESPONSE_POINTS`); the full
  geometry is still used for matching.

## Tests

```bash
pytest            # ~1,500 tests (most are randomised optimizer checks), ~4 s, no network
ruff check . && ruff format --check .
```

External calls are mocked; a fake routing provider supplies a cross-country line.
GitHub Actions runs lint, Django checks, a migrations check and the tests on every push.

## Project layout

```
config/                     Django settings and root URLs
fuel/
  models.py                 FuelStation
  serializers.py            request validation and response shape
  views.py                  function-based DRF views
  urls.py
  services/
    places.py               offline "City, ST" / ZIP lookup
    exits.py                interstate exit lookup in OpenStreetMap (one-off)
    geocoding.py            input resolution, US checks, Nominatim fallback
    routing.py              OSRM and OpenRouteService providers
    stations.py             in-memory station index and route matching
    optimizer.py            cheapest refuelling plan: DP with stop cost + greedy (pure functions)
    planner.py              ties it together, caching
  management/commands/     load_stations, geocode_exits
  templates/fuel/map.html   MapLibre GL map
data/fuel-prices.csv        the provided price list
data/station-exits.csv      exact exit coordinates (output of geocode_exits)
postman/                    Postman collection
tests/
```

## Possible improvements

- Place the non-interstate stations (US/state highways) more precisely too.
- Self-host OSRM with a truck profile for production volume and truck restrictions.
- Redis cache shared across workers.
