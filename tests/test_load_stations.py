from decimal import Decimal

import pytest
from django.core.management import call_command

from fuel.models import FuelStation

CSV = """OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price
7,WOODSHED OF BIG CABIN,"I-44, EXIT 283 & US-69",Big Cabin,OK,307,3.00733333
20,PILOT TRAVEL CENTER #1243,"I-8, EXIT 119 & SR-85",Gila Bend,AZ,930,3.899
20,PILOT #1243,"I-8, EXIT 119 & SR-85",Gila Bend,AZ,930,3.799
30,SOME STOP,"HWY 1",Calgary,AB,1,1.50
40,LOST STOP,"HWY 2",Notatown,TX,1,3.00
50,DEFOREST STOP,"I-90",De Forest,WI,1,3.10
"""


@pytest.mark.django_db
def test_load_stations(tmp_path, capsys):
    path = tmp_path / "prices.csv"
    path.write_text(CSV)
    call_command("load_stations", csv=path)

    assert set(FuelStation.objects.values_list("opis_id", flat=True)) == {7, 20, 50}
    gila = FuelStation.objects.get(opis_id=20)
    assert gila.price == Decimal("3.799")  # duplicate merged at the lower price
    assert gila.latitude == pytest.approx(32.95, abs=0.2) and gila.longitude == pytest.approx(-112.7, abs=0.3)
    out = capsys.readouterr().out
    assert "Loaded 3 stations" in out and "Notatown" in out

    # Re-running replaces rather than duplicates.
    call_command("load_stations", csv=path)
    assert FuelStation.objects.count() == 3


@pytest.mark.django_db
def test_bundled_csv_places_every_us_station(capsys):
    call_command("load_stations")
    out = capsys.readouterr().out
    assert "Could not place" not in out
    assert FuelStation.objects.count() > 6000
