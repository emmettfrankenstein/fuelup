"""Cheapest refuelling plan along a fixed route.

This is the classic "gas station problem" for a single fixed route. The
greedy rule below is provably optimal when fuel cost is linear and the tank
has a fixed size (Khuller, Malekian & Mestre, "To fill or not to fill", 2007):

  At each station, look ahead one full tank's range.
  * If there is a cheaper station within range, buy only enough fuel to
    reach the first such station, and drive there.
  * Otherwise fill the tank here, and drive to the cheapest station within
    range (or straight to the destination if it is in range).

Intuition: never carry fuel bought at price p past a station selling it for
less, and when the current station is the cheapest you can reach, buy as
much of it as you can carry.

The function is pure (no Django, no I/O) so it is easy to test.
"""

from bisect import bisect_right
from dataclasses import dataclass

from .errors import UnreachableLeg

EPS = 1e-9


@dataclass(frozen=True)
class Purchase:
    stop: int  # index into the ``positions`` / ``prices`` input lists
    gallons: float
    fuel_before_gallons: float  # how much was in the tank on arrival


def plan_fuel_stops(
    positions: list[float],
    prices: list[float],
    total_miles: float,
    range_miles: float,
    mpg: float,
    start_fuel_miles: float | None = None,
) -> list[Purchase]:
    """Return the purchases of the cheapest plan.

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
