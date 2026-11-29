from django.db import models


class FuelStation(models.Model):
    """A truck stop from the provided fuel price list, placed on the map.

    The CSV lists highway exits rather than street addresses. A station is placed
    at its exact interstate exit when ``geocode_exits`` found it in OpenStreetMap,
    and otherwise at the centre of its town (see ``fuel.services.places``).
    """

    class Precision(models.TextChoices):
        EXIT = "exit", "Interstate exit"
        TOWN = "town", "Town centre"

    opis_id = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField(null=True, blank=True)
    price = models.DecimalField(max_digits=7, decimal_places=4, help_text="USD per gallon")
    latitude = models.FloatField()
    longitude = models.FloatField()
    location_precision = models.CharField(max_length=4, choices=Precision.choices, default=Precision.TOWN)

    class Meta:
        ordering = ["opis_id"]

    def __str__(self) -> str:
        return f"{self.name} ({self.city}, {self.state}) ${self.price}"
