"""Cheapest refuelling plan along a fixed route.

This is the classic "gas station problem" for a single fixed route
(Khuller, Malekian & Mestre, "To fill or not to fill", 2007).

``plan_fuel_stops`` (used by the API) minimises

    fuel cost + stop_cost x number of stops

``stop_cost`` stands for the time a stop takes. Without it the cheapest plan
is often a string of tiny top-ups (0.2 gallons here, 1.5 there) to catch a
station a cent cheaper. With ``stop_cost=0`` it returns the pure minimum
fuel cost, the same cost as the greedy rule below.

It is an exact dynamic program built on a property of optimal plans: at every
stop you either fill the tank, or buy just enough to reach the next stop
empty. So the fuel on arrival at a stop is either zero, or a full tank minus
the distance from the previous stop, which keeps the states few. Leaving
full doesn't depend on how you arrived, and "just enough" is a prefix minimum
over sorted arrival levels, so each station costs O(range x log range).

``greedy_fuel_stops`` is the textbook greedy, provably optimal with no stop
cost:

  At each station, look ahead one full tank's range.
  * If there is a cheaper station within range, buy only enough fuel to
    reach the first such station, and drive there.
  * Otherwise fill the tank here, and drive to the cheapest station within
    range (or straight to the destination if it is in range).

Intuition: never carry fuel bought at price p past a station selling it for
less, and when the current station is the cheapest you can reach, buy as
much of it as you can carry.

Both functions are pure (no Django, no I/O) so they are easy to test.
"""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass

from .errors import UnreachableLeg

EPS = 1e-9


@dataclass(frozen=True)
class Purchase:
    stop: int  # index into the ``positions`` / ``prices`` input lists
    gallons: float
    fuel_before_gallons: float  # how much was in the tank on arrival


def greedy_fuel_stops(
    positions: list[float],
    prices: list[float],
    total_miles: float,
    range_miles: float,
    mpg: float,
    start_fuel_miles: float | None = None,
) -> list[Purchase]:
    """Return the purchases of the cheapest plan, ignoring the cost of stopping.

    ``positions`` are mile markers of stations along the route, sorted
    ascending, with ``prices`` in USD/gallon. The vehicle starts with
    ``start_fuel_miles`` of range (default: a full tank) and cannot buy fuel
    at the start or the destination.

    Raises ``UnreachableLeg`` if some gap is longer than the range.
    """
    if range_miles <= 0 or mpg <= 0:
        raise ValueError("range_miles and mpg must be positive")
    start_fuel = range_miles if start_fuel_miles is None else min(start_fuel_miles, range_miles)

    # Node 0 = start, 1..n = stations, n+1 = destination.
    stations = [(k, p, c) for k, (p, c) in enumerate(zip(positions, prices, strict=True)) if 0 <= p < total_miles]
    x = [0.0] + [p for _, p, _ in stations] + [float(total_miles)]
    cost = [float("inf")] + [c for _, _, c in stations] + [float("-inf")]
    dest = len(x) - 1

    purchases: list[Purchase] = []
    i, fuel = 0, start_fuel  # fuel measured in miles of range

    # Leaving the start: nothing to buy, so just drive to the first node.
    # (Carrying the fuel to it and applying the greedy rule there is optimal.)
    if x[1] - x[0] > start_fuel + EPS:
        raise UnreachableLeg(_gap_message(x[0], x[1], start_fuel, at_start=True))

    while i != dest:
        reach = bisect_right(x, x[i] + range_miles + EPS) - 1  # last node within a full tank
        if reach <= i:
            raise UnreachableLeg(_gap_message(x[i], x[i + 1], range_miles))

        if i == 0:
            nxt, buy = 1, 0.0
        else:
            cheaper = next((k for k in range(i + 1, reach + 1) if cost[k] < cost[i]), None)
            if cheaper is not None:
                nxt = cheaper
                buy = max(0.0, (x[nxt] - x[i]) - fuel)
            else:
                nxt = min(range(i + 1, reach + 1), key=lambda k: (cost[k], -x[k]))
                buy = range_miles - fuel

        if buy > EPS:
            purchases.append(Purchase(stop=stations[i - 1][0], gallons=buy / mpg, fuel_before_gallons=fuel / mpg))
        fuel = fuel + buy - (x[nxt] - x[i])
        i = nxt

    return purchases


def _gap_message(a: float, b: float, rng: float, at_start: bool = False) -> str:
    where = "from the start" if at_start else f"at mile {a:.0f}"
    return (
        f"No fuel station within {rng:.0f} miles {where}: the next one is at mile {b:.0f}. "
        "Try a wider corridor or a different route."
    )


def plan_fuel_stops(
    positions: list[float],
    prices: list[float],
    total_miles: float,
    range_miles: float,
    mpg: float,
    start_fuel_miles: float | None = None,
    stop_cost: float = 0.0,
) -> list[Purchase]:
    """Purchases minimising fuel cost + ``stop_cost`` per stop. Same inputs as ``greedy_fuel_stops``.

    Raises ``UnreachableLeg`` if some gap is longer than the range.
    """
    if range_miles <= 0 or mpg <= 0:
        raise ValueError("range_miles and mpg must be positive")
    R = float(range_miles)
    start_fuel = R if start_fuel_miles is None else min(float(start_fuel_miles), R)
    D = float(total_miles)

    order = sorted((p, k) for k, p in enumerate(positions) if 0 <= p < D)
    x = [p for p, _ in order]
    orig = [k for _, k in order]
    per_mile = [prices[k] / mpg for k in orig]
    n = len(x)
    DEST = n

    # states[j]: {arrival fuel (miles): (cost so far, back pointer)}.
    # back pointer: None = came straight from the start, else (prev station, arrival there, "fill"|"just").
    states: list[dict[float, tuple[float, tuple | None]]] = [{} for _ in range(n + 1)]

    def offer(k: int, arrival: float, cost: float, back) -> None:
        key = arrival
        if cost < states[k].get(key, (float("inf"),))[0] - 1e-12:
            states[k][key] = (cost, back)

    # Leaving the start with the fuel already in the tank.
    for k in range(n):
        if x[k] > start_fuel + EPS:
            break
        offer(k, start_fuel - x[k], 0.0, None)
    if D <= start_fuel + EPS:
        offer(DEST, start_fuel - D, 0.0, None)

    for j in range(n):
        if not states[j]:
            continue
        arrivals = sorted(states[j])
        costs = [states[j][a][0] for a in arrivals]
        last = bisect_right(x, x[j] + R + EPS)  # stations j+1 .. last-1 are within a full tank
        targets = list(range(j + 1, last)) + ([DEST] if D - x[j] <= R + EPS else [])

        # Option 1: fill the tank here. The best way to do that ignores where we go next.
        fill_cost, fill_from = min((c + (R - a) * per_mile[j], a) for a, c in zip(arrivals, costs, strict=True))
        fill_cost += stop_cost

        # Option 2: buy just enough to reach target k with an empty tank (needs arrival < distance).
        # cost = min over a < d of (c - a * price) + d * price, i.e. a prefix minimum.
        prefix, best = [], (float("inf"), None)
        for a, c in zip(arrivals, costs, strict=True):
            best = min(best, (c - a * per_mile[j], a))
            prefix.append(best)

        for k in targets:
            d = (D if k == DEST else x[k]) - x[j]
            offer(k, R - d, fill_cost, (j, fill_from, "fill"))
            i = bisect_left(arrivals, d - EPS)  # arrivals[:i] are < d
            if i:
                base, a = prefix[i - 1]
                offer(k, 0.0, base + d * per_mile[j] + stop_cost, (j, a, "just"))

    if not states[DEST]:
        _raise_gap(x, D, R, start_fuel)

    # Walk the back pointers from the destination.
    _, (cost, back) = min(states[DEST].items(), key=lambda kv: kv[1][0])
    purchases, here = [], DEST
    while back is not None:
        j, arrival, kind = back
        d = (D if here == DEST else x[here]) - x[j]
        bought = (R - arrival) if kind == "fill" else (d - arrival)
        purchases.append(Purchase(stop=orig[j], gallons=bought / mpg, fuel_before_gallons=arrival / mpg))
        here = j
        back = states[j][arrival][1]
    purchases.reverse()
    return purchases


def _raise_gap(x: list[float], total: float, rng: float, start_fuel: float) -> None:
    points = [0.0] + x + [total]
    if points[1] - points[0] > start_fuel + EPS:
        raise UnreachableLeg(_gap_message(points[0], points[1], start_fuel, at_start=True))
    for a, b in zip(points, points[1:], strict=False):
        if b - a > rng + EPS:
            raise UnreachableLeg(_gap_message(a, b, rng))
    raise UnreachableLeg("No feasible refuelling plan for this route.")
