"""Load the fuel price CSV into the database, placing each station on the map.

Runs once at setup (and again whenever the price file changes). It makes no
network calls. A station is placed at its interstate exit if
``data/station-exits.csv`` (from ``geocode_exits``) has it, and otherwise at
the centre of its town using the offline ZIP code data in ``fuel.services.places``.

    python manage.py load_stations [--csv path/to/file.csv] [--exits path/to/exits.csv]
"""

import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fuel.models import FuelStation
from fuel.services import places
from fuel.services.stations import reset_index


class Command(BaseCommand):
    help = "Load fuel stations and prices from the CSV, geocoding them offline."

    def add_arguments(self, parser):
        parser.add_argument("--csv", type=Path, default=settings.FUEL["STATIONS_CSV"])
        parser.add_argument("--exits", type=Path, default=settings.FUEL["STATION_EXITS_CSV"])

    def handle(self, *args, **opts):
        path: Path = opts["csv"]
        if not path.exists():
            raise CommandError(f"CSV not found: {path}")

        exact = _read_exits(opts["exits"])
        stations: dict[int, FuelStation] = {}
        skipped_non_us = duplicates = bad_rows = 0
        unplaced: set[tuple[str, str]] = set()

        with path.open(newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                try:
                    opis_id = int(row["OPIS Truckstop ID"])
                    price = Decimal(row["Retail Price"].strip())
                except (KeyError, ValueError, InvalidOperation):
                    bad_rows += 1
                    continue
                city, state = row["City"].strip(), row["State"].strip().upper()
                if state not in places.US_STATES:
                    skipped_non_us += 1  # Canadian stations: the route is always inside the USA
                    continue
                if opis_id in stations:
                    # The same truck stop appears more than once, sometimes at different
                    # prices. Keep one row at the lowest listed price.
                    duplicates += 1
                    stations[opis_id].price = min(stations[opis_id].price, price)
                    continue
                place = places.find_city(city, state)
                if place is None:
                    unplaced.add((city, state))
                    continue
                stations[opis_id] = FuelStation(
                    opis_id=opis_id,
                    name=row["Truckstop Name"].strip(),
                    address=row["Address"].strip(),
                    city=city,
                    state=state,
                    rack_id=int(row["Rack ID"]) if row.get("Rack ID", "").strip().isdigit() else None,
                    price=price,
                    latitude=place.lat,
                    longitude=place.lng,
                )
                if opis_id in exact:
                    st = stations[opis_id]
                    st.latitude, st.longitude = exact[opis_id]
                    st.location_precision = FuelStation.Precision.EXIT

        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations.values(), batch_size=1000)

        reset_index()
        cache.clear()  # cached plans used the old prices

        self.stdout.write(
            self.style.SUCCESS(f"Loaded {len(stations)} stations")
            + f" ({sum(s.location_precision == 'exit' for s in stations.values())} at their exact exit)."
            + f" Merged {duplicates} duplicate rows, skipped {skipped_non_us} non-US rows"
            + (f", {bad_rows} unreadable rows" if bad_rows else "")
            + "."
        )
        if unplaced:
            self.stdout.write(self.style.WARNING(f"Could not place {len(unplaced)} towns: {sorted(unplaced)}"))


def _read_exits(path: Path) -> dict[int, tuple[float, float]]:
    if not path or not path.exists():
        return {}
    with path.open(newline="") as fh:
        return {int(r["opis_id"]): (float(r["latitude"]), float(r["longitude"])) for r in csv.DictReader(fh)}
