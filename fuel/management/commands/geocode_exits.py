"""One-off: find each station's exact interstate exit in OpenStreetMap.

    python manage.py load_stations      # stations at town centres
    python manage.py geocode_exits      # one Overpass query per state (~48)
    python manage.py load_stations      # now uses the exit coordinates

Writes ``data/station-exits.csv`` (commit it) after every query, so an interrupted
run keeps its progress; ``--resume`` then skips stations already in the file.
Requests never call Overpass.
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
        parser.add_argument("--overpass-url", default=None, help="use one server instead of rotating mirrors")
        parser.add_argument("--pause", type=float, default=1.0, help="seconds between Overpass queries")
        parser.add_argument("--resume", action="store_true", help="keep rows already in --out and skip them")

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

        def fetch(state):
            return exits.fetch_junctions(state, url=opts["overpass_url"])

        out: Path = opts["out"]
        previous = _read(out) if opts["resume"] else {}

        def save(found):
            _write(out, {**previous, **found})

        found = exits.locate_exits(
            rows,
            fetch,
            pause_seconds=opts["pause"],
            progress=lambda msg: (self.stdout.write(msg), self.stdout.flush()),
            on_group_done=save,
            skip_ids=set(previous),
        )
        found = {**previous, **found}
        _write(out, found)

        with_exit = sum(1 for r in rows if exits.parse_exit(r["address"]))
        self.stdout.write(
            self.style.SUCCESS(f"Located {len(found)} of {with_exit} stations that list an interstate exit.")
            + f" Wrote {out}. Now run `python manage.py load_stations`."
        )


FIELDS = ["opis_id", "latitude", "longitude", "interstate", "exit_ref"]


def _write(path: Path, found: dict[int, dict]) -> None:
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        for opis_id in sorted(found):
            writer.writerow({"opis_id": opis_id, **found[opis_id]})
    tmp.replace(path)


def _read(path: Path) -> dict[int, dict]:
    if not path.exists():
        return {}
    with path.open(newline="") as fh:
        return {int(r.pop("opis_id")): r for r in csv.DictReader(fh)}
