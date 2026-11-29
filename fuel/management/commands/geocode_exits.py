"""One-off: find each station's exact interstate exit in OpenStreetMap.

    python manage.py load_stations      # stations at town centres
    python manage.py geocode_exits      # ~350 Overpass queries, about 5 to 10 minutes
    python manage.py load_stations      # now uses the exit coordinates

Writes ``data/station-exits.csv`` (commit it). Requests never call Overpass.
"""

import csv
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from fuel.models import FuelStation
from fuel.services import exits, places


class Command(BaseCommand):
    help = "Locate stations at their interstate exit via the OpenStreetMap Overpass API."

    def add_arguments(self, parser):
        parser.add_argument("--out", type=Path, default=settings.FUEL["STATION_EXITS_CSV"])
        parser.add_argument("--overpass-url", default=exits.OVERPASS_URL)
        parser.add_argument("--pause", type=float, default=1.0, help="seconds between Overpass queries")

    def handle(self, *args, **opts):
        rows = []
        for s in FuelStation.objects.all():
            town = places.find_city(s.city, s.state)
            if town:
                rows.append(
                    {
                        "opis_id": s.opis_id,
                        "address": s.address,
                        "state": s.state,
                        "town_lat": town.lat,
                        "town_lng": town.lng,
                    }
                )
        if not rows:
            raise CommandError("No stations in the database. Run `python manage.py load_stations` first.")

        def fetch(state, interstate):
            return exits.fetch_junctions(state, interstate, url=opts["overpass_url"])

        found = exits.locate_exits(rows, fetch, pause_seconds=opts["pause"], progress=self.stdout.write)

        out: Path = opts["out"]
        with out.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["opis_id", "latitude", "longitude", "interstate", "exit_ref"])
            writer.writeheader()
            for opis_id in sorted(found):
                writer.writerow({"opis_id": opis_id, **found[opis_id]})

        with_exit = sum(1 for r in rows if exits.parse_exit(r["address"]))
        self.stdout.write(
            self.style.SUCCESS(f"Located {len(found)} of {with_exit} stations that list an interstate exit.")
            + f" Wrote {out}. Now run `python manage.py load_stations`."
        )
