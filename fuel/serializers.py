from django.conf import settings
from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=200, help_text="'City, ST', a ZIP code, 'lat,lng' or an address")
    finish = serializers.CharField(max_length=200, help_text="Same formats as start")
    start_fuel_gallons = serializers.FloatField(
        required=False,
        min_value=0,
        help_text="Fuel in the tank at the start. Defaults to a full tank.",
    )

    stop_cost = serializers.FloatField(
        required=False,
        min_value=0,
        max_value=1000,
        help_text="USD charged per fuel stop when choosing stops (driver time). 0 = pure cheapest fuel.",
    )

    def validate_start_fuel_gallons(self, value):
        tank = settings.FUEL["VEHICLE_RANGE_MILES"] / settings.FUEL["VEHICLE_MPG"]
        if value > tank:
            raise serializers.ValidationError(f"Cannot exceed the tank size of {tank:g} gallons.")
        return value


class LocationSerializer(serializers.Serializer):
    query = serializers.CharField()
    label = serializers.CharField()
    lat = serializers.FloatField()
    lng = serializers.FloatField()


class FuelStopSerializer(serializers.Serializer):
    stop = serializers.IntegerField()
    opis_id = serializers.IntegerField()
    name = serializers.CharField()
    address = serializers.CharField()
    city = serializers.CharField()
    state = serializers.CharField()
    lat = serializers.FloatField()
    lng = serializers.FloatField()
    location_precision = serializers.CharField(help_text="'exit' (exact interstate exit) or 'town' (town centre)")
    mile_marker = serializers.FloatField()
    distance_from_route_miles = serializers.FloatField()
    price_per_gallon = serializers.FloatField()
    fuel_in_tank_on_arrival_gallons = serializers.FloatField()
    gallons = serializers.FloatField()
    cost = serializers.FloatField()


class RoutePlanSerializer(serializers.Serializer):
    """Shape of a successful response. Field order here is the JSON order."""

    start = LocationSerializer()
    finish = LocationSerializer()
    distance_miles = serializers.FloatField()
    duration_hours = serializers.FloatField()
    total_fuel_cost = serializers.FloatField()
    total_gallons_purchased = serializers.FloatField()
    total_gallons_used = serializers.FloatField()
    fuel_stops = FuelStopSerializer(many=True)
    stations_on_route = serializers.IntegerField()
    vehicle = serializers.DictField()
    stop_cost = serializers.FloatField()
    map_url = serializers.CharField()
    route = serializers.DictField()
    routing_provider = serializers.CharField()
    meta = serializers.DictField()
