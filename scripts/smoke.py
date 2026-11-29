"""Hit a running API with real routes and print a summary of each plan.

python scripts/smoke.py http://127.0.0.1:8000 [out_dir]
"""

import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROUTES = [
    ("New York, NY", "Los Angeles, CA"),
    ("Chicago, IL", "Houston, TX"),
    ("Seattle, WA", "Miami, FL"),
    ("10001", "94103"),
    ("39.7392,-104.9903", "33.4484,-112.0740"),
]


def main(base: str, out_dir: str | None) -> int:
    out = Path(out_dir) if out_dir else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    failures = 0
    for start, finish in ROUTES:
        for attempt in ("cold", "warm"):
            url = f"{base}/api/route/?" + urllib.parse.urlencode({"start": start, "finish": finish})
            t0 = time.perf_counter()
            try:
                with urllib.request.urlopen(url, timeout=60) as resp:
                    body = json.load(resp)
            except urllib.error.HTTPError as exc:
                failures += 1
                print(f"FAIL {start} -> {finish}: HTTP {exc.code} {exc.read()[:300]!r}")
                break
            wall = (time.perf_counter() - t0) * 1000
            stops = body["fuel_stops"]
            print(
                f"{attempt:4} {start} -> {finish}: {body['distance_miles']} mi, {len(stops)} stops, "
                f"${body['total_fuel_cost']}, {body['stations_on_route']} stations on route, "
                f"calls={body['meta']['routing_api_calls']}, server {body['meta']['elapsed_ms']} ms, wall {wall:.0f} ms"
            )
            if attempt == "cold":
                for s in stops:
                    print(
                        f"       {s['stop']}. mile {s['mile_marker']:>7} {s['name']} ({s['city']}, {s['state']}) "
                        f"[{s['location_precision']}, {s['distance_from_route_miles']} mi off] "
                        f"{s['gallons']} gal @ ${s['price_per_gallon']} = ${s['cost']}"
                    )
                pure_url = url + "&stop_cost=0"
                with urllib.request.urlopen(pure_url, timeout=60) as resp:
                    pure = json.load(resp)
                print(
                    f"       (stop_cost=0 would be {len(pure['fuel_stops'])} stops, ${pure['total_fuel_cost']}; "
                    f"default stop_cost={body['stop_cost']})"
                )
                if out:
                    name = f"{start}_{finish}".replace(",", "").replace(" ", "-").replace(".", "")
                    (out / f"{name}.json").write_text(json.dumps(body, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1].rstrip("/"), sys.argv[2] if len(sys.argv) > 2 else None))
