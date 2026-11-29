import random

import pytest

from fuel.services.errors import UnreachableLeg
from fuel.services.optimizer import greedy_fuel_stops, plan_fuel_stops


def total_cost(purchases, prices):
    return sum(p.gallons * prices[p.stop] for p in purchases)


def simulate(purchases, positions, total, rng, mpg, start_fuel):
    """Drive the plan and check the tank never runs dry or overflows."""
    bought = {p.stop: p.gallons * mpg for p in purchases}
    fuel, here = start_fuel, 0.0
    for k in sorted(range(len(positions)), key=lambda k: positions[k]):
        fuel -= positions[k] - here
        here = positions[k]
        assert fuel >= -1e-6, f"ran dry before station {k}"
        fuel += bought.get(k, 0.0)
        assert fuel <= rng + 1e-6, f"overfilled at station {k}"
    fuel -= total - here
    assert fuel >= -1e-6, "ran dry before the destination"
    return fuel


def brute_force_cost(positions, prices, total, rng, start_fuel, stop_cost=0.0):
    """Exact optimum by dynamic programming over whole-mile fuel levels."""
    nodes = sorted(zip(positions, prices, strict=True))
    best = {start_fuel: 0.0}  # fuel on arrival -> min cost so far
    here = 0
    for pos, price in nodes:
        arrived = {f - (pos - here): c for f, c in best.items() if f - (pos - here) >= 0}
        best = {}
        for f, c in arrived.items():
            for buy in range(0, rng - f + 1):
                key = f + buy
                cost = c + buy * price + (stop_cost if buy else 0)
                if cost < best.get(key, float("inf")):
                    best[key] = cost
        here = pos
    finals = [c for f, c in best.items() if f >= total - here]
    return min(finals) if finals else None


def test_no_stops_needed_when_tank_covers_trip():
    assert greedy_fuel_stops([100, 200], [3.0, 2.0], 450, 500, 10) == []


def test_fills_at_cheapest_and_buys_just_enough_before_cheaper():
    # 900 mile trip, stations at 300 ($4) and 450 ($3). Skip the $4 station, arrive
    # at 450 with 50 miles left, and buy exactly the 400 miles (40 gal) still needed.
    plan = greedy_fuel_stops([300, 450], [4.0, 3.0], 900, 500, 10)
    assert [(p.stop, round(p.gallons, 6)) for p in plan] == [(1, 40.0)]


def test_buys_only_enough_to_reach_cheaper_station():
    # Start full, stations at 400 ($3), 800 ($2), trip 1200.
    # At 400 (arrive with 100 mi): cheaper station at 800 within range, buy 300 mi = 30 gal.
    # At 800 (arrive empty): destination in range, buy 400 mi = 40 gal.
    plan = greedy_fuel_stops([400, 800], [3.0, 2.0], 1200, 500, 10)
    assert [(p.stop, round(p.gallons, 6)) for p in plan] == [(0, 30.0), (1, 40.0)]
    assert total_cost(plan, [3.0, 2.0]) == pytest.approx(30 * 3 + 40 * 2)


def test_fills_up_when_current_station_is_cheapest_in_range():
    # At 400 ($2): nothing cheaper ahead within 500, so fill to 50 gal and go to the
    # cheapest reachable ($2.5 at 850), then buy just enough to finish.
    plan = greedy_fuel_stops([400, 600, 850], [2.0, 3.0, 2.5], 1300, 500, 10)
    assert [(p.stop, round(p.gallons, 6)) for p in plan] == [(0, 40.0), (2, 0.0 + 40.0)]


def test_respects_partial_start_fuel():
    plan = greedy_fuel_stops([50, 300], [3.0, 2.0], 600, 500, 10, start_fuel_miles=100)
    # Arrive at 50 with 50 mi. Cheaper at 300: buy 200 mi there. Then finish from 300: 300 mi.
    assert [(p.stop, round(p.gallons, 6)) for p in plan] == [(0, 20.0), (1, 30.0)]


def test_unreachable_gap_raises():
    with pytest.raises(UnreachableLeg, match="mile 100"):
        greedy_fuel_stops([100, 700], [3.0, 3.0], 900, 500, 10)


def test_unreachable_from_start_with_low_fuel():
    with pytest.raises(UnreachableLeg, match="from the start"):
        greedy_fuel_stops([200], [3.0], 400, 500, 10, start_fuel_miles=100)


def test_ignores_stations_at_or_past_destination():
    plan = greedy_fuel_stops([100, 1000], [3.0, 0.5], 600, 500, 10)
    assert [p.stop for p in plan] == [0]


@pytest.mark.parametrize("seed", range(300))
def test_greedy_matches_brute_force_optimum(seed):
    """The greedy plan costs exactly the brute-force optimum on random trips."""
    rnd = random.Random(seed)
    rng = rnd.randint(5, 12)
    total = rnd.randint(rng + 1, 45)
    positions = sorted(rnd.sample(range(1, total), rnd.randint(1, min(10, total - 1))))
    prices = [rnd.choice([2.0, 2.5, 3.0, 3.5, 4.0, 4.5]) for _ in positions]
    start_fuel = rnd.randint(0, rng) if seed % 3 == 0 else rng

    expected = brute_force_cost(positions, prices, total, rng, start_fuel)
    if expected is None:
        with pytest.raises(UnreachableLeg):
            greedy_fuel_stops(positions, prices, total, rng, 1, start_fuel_miles=start_fuel)
        return
    plan = greedy_fuel_stops(positions, prices, total, rng, 1, start_fuel_miles=start_fuel)
    simulate(plan, positions, total, rng, 1, start_fuel)
    assert total_cost(plan, prices) == pytest.approx(expected)


def test_arrives_with_empty_tank_after_buying():
    positions, prices = [300, 700, 1100], [3.0, 3.2, 2.9]
    plan = greedy_fuel_stops(positions, prices, 1500, 500, 10)
    left = simulate(plan, positions, 1500, 500, 10, 500)
    assert left == pytest.approx(0.0, abs=1e-6)


def test_brute_force_helper_sanity():
    # Two stations, obvious answer: buy everything needed at the cheaper first station.
    assert brute_force_cost([1, 2], [1.0, 5.0], 6, 5, 1) == pytest.approx(5.0)


def random_trip(seed):
    rnd = random.Random(seed)
    rng = rnd.randint(5, 12)
    total = rnd.randint(rng + 1, 45)
    positions = sorted(rnd.sample(range(1, total), rnd.randint(1, min(10, total - 1))))
    prices = [rnd.choice([2.0, 2.5, 3.0, 3.5, 4.0, 4.5]) for _ in positions]
    start_fuel = rnd.randint(0, rng) if seed % 3 == 0 else rng
    return positions, prices, total, rng, start_fuel


@pytest.mark.parametrize("seed", range(300))
@pytest.mark.parametrize("stop_cost", [0.0, 1.0, 5.0])
def test_plan_matches_brute_force_with_stop_cost(seed, stop_cost):
    """The DP minimises fuel cost + stop_cost per stop exactly."""
    positions, prices, total, rng, start_fuel = random_trip(seed)
    expected = brute_force_cost(positions, prices, total, rng, start_fuel, stop_cost)
    if expected is None:
        with pytest.raises(UnreachableLeg):
            plan_fuel_stops(positions, prices, total, rng, 1, start_fuel, stop_cost)
        return
    plan = plan_fuel_stops(positions, prices, total, rng, 1, start_fuel, stop_cost)
    simulate(plan, positions, total, rng, 1, start_fuel)
    assert all(p.gallons > 0 for p in plan)
    assert total_cost(plan, prices) + stop_cost * len(plan) == pytest.approx(expected)


@pytest.mark.parametrize("seed", range(200))
def test_plan_without_stop_cost_equals_greedy_on_real_scale_trips(seed):
    rnd = random.Random(seed)
    positions = sorted(rnd.uniform(0, 2800) for _ in range(rnd.randint(20, 200)))
    prices = [rnd.uniform(2.8, 3.6) for _ in positions]
    try:
        greedy = greedy_fuel_stops(positions, prices, 2800, 500, 10)
    except UnreachableLeg:
        with pytest.raises(UnreachableLeg):
            plan_fuel_stops(positions, prices, 2800, 500, 10)
        return
    plan = plan_fuel_stops(positions, prices, 2800, 500, 10)
    assert total_cost(plan, prices) == pytest.approx(total_cost(greedy, prices), rel=1e-9)


def test_stop_cost_removes_tiny_top_ups():
    # Arriving at A (mile 480) with 20 miles left, the pure optimum buys 1 gallon to
    # reach the 10-cent-cheaper B. With a $10 stop cost one fill at A is better.
    positions, prices = [480, 510], [3.00, 2.90]
    pure = plan_fuel_stops(positions, prices, 980, 500, 10)
    assert [(p.stop, round(p.gallons, 6)) for p in pure] == [(0, 1.0), (1, 47.0)]
    sensible = plan_fuel_stops(positions, prices, 980, 500, 10, stop_cost=10)
    assert [(p.stop, round(p.gallons, 6)) for p in sensible] == [(0, 48.0)]


def test_plan_reports_gap():
    with pytest.raises(UnreachableLeg, match="mile 100"):
        plan_fuel_stops([100, 700], [3.0, 3.0], 900, 500, 10, stop_cost=5)
    with pytest.raises(UnreachableLeg, match="from the start"):
        plan_fuel_stops([200], [3.0], 400, 500, 10, start_fuel_miles=100)
