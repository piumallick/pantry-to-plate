"""Trip optimizer: which stores, in what order, buying what where.

Every route of up to `max_stops` stores is scored with one number, in minutes:

    travel time
  + a penalty for each extra stop
  + money paid above the cheapest price, converted to minutes
  + a penalty for each item, weighted by the chance of coming home without it

A small miss penalty for optional items is what makes them "worth a short
detour only": a store is added for one only if the detour costs fewer minutes
than the penalty it removes.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum
from itertools import pairwise, permutations

from pydantic import BaseModel, ConfigDict, Field

from pantry_agent.core.domain.sourcing import Choice, SourcedNeed

HOME = "home"
TravelMinutes = Mapping[tuple[str, str], float]


class EstimatedMinutes(dict):
    """Travel times where some or all are rough guesses, not routed."""


class Fulfillment(StrEnum):
    IN_STORE = "in_store"
    PICKUP = "pickup"
    DELIVERY = "delivery"


class OnlineOption(BaseModel):
    """An order slot offered by the conglomerate's order system."""

    model_config = ConfigDict(frozen=True)

    fulfillment: Fulfillment
    store_id: str  # the store whose shelves the order is picked from
    fee: Decimal = Field(ge=0)
    wait_hours: float = Field(ge=0)  # until it can be collected / arrives


class TripPreferences(BaseModel):
    """Starting guesses; users can adjust them and we can learn them later."""

    model_config = ConfigDict(frozen=True)

    max_stops: int = Field(default=3, ge=1, le=4)
    stop_penalty_min: float = Field(default=8, ge=0)
    value_of_time_per_hour: float = Field(default=20, gt=0)
    essential_miss_min: float = Field(default=90, ge=0)
    optional_miss_min: float = Field(default=10, ge=0)
    # A substitute costs (1 - quality) x this. 0.8 quality -> 6 minutes.
    substitution_max_min: float = Field(default=30, ge=0)
    wait_min_per_hour: float = Field(default=5, ge=0)  # waiting for an online slot
    # "Cheapest" is only shown if it saves at least this much over "recommended".
    min_saving_to_show: Decimal = Field(default=Decimal("2.00"), ge=0)


@dataclass(frozen=True)
class Purchase:
    ingredient_id: str
    store_id: str
    choice: Choice
    essential: bool
    # Chance of getting it, counting later stops on the route as backups.
    p_found: float


@dataclass(frozen=True)
class TripPlan:
    stores: tuple[str, ...]
    purchases: tuple[Purchase, ...]
    skipped: tuple[str, ...]  # ingredient ids no stop on this route sells
    travel_min: float
    price: Decimal
    cost_min: float  # the score; lower is better
    fulfillment: Fulfillment = Fulfillment.IN_STORE
    fee: Decimal = Decimal("0")  # included in price
    wait_hours: float = 0.0

    @property
    def p_all_essentials(self) -> float:
        return _product(p.p_found for p in self.purchases if p.essential)


@dataclass(frozen=True)
class TripOption:
    # "recommended", "fastest", "cheapest", "fewest_stops", "pickup", "delivery"
    labels: tuple[str, ...]
    plan: TripPlan


@dataclass(frozen=True)
class TripResult:
    options: tuple[TripOption, ...]
    unavailable: tuple[str, ...]  # no candidate store sells these
    # For items the recommended trip skips: extra travel minutes to get them.
    detours: dict[str, float]


def plan_trips(
    needs: Sequence[SourcedNeed],
    travel: TravelMinutes,
    prefs: TripPreferences | None = None,
    *,
    online: Sequence[OnlineOption] = (),
    online_needs: Sequence[SourcedNeed] | None = None,
) -> TripResult:
    """online_needs: the same needs sourced with online prices and stock, if different."""
    prefs = prefs or TripPreferences()
    pairs = list(zip(needs, needs if online_needs is None else online_needs, strict=True))
    unavailable = tuple(n.line.ingredient_id for n, o in pairs if not (n.by_store or o.by_store))
    pairs = [(n, o) for n, o in pairs if n.by_store or o.by_store]
    obtainable = [n for n, _ in pairs]
    orderable = [o for _, o in pairs]
    if not pairs:
        return TripResult((), unavailable, {})

    stores = sorted({store for n in obtainable for store in n.by_store})
    # One price baseline for both channels, so their scores are comparable.
    cheapest = [min(c.cost for c in (*n.by_store.values(), *o.by_store.values())) for n, o in pairs]
    in_store = [
        _evaluate(route, obtainable, cheapest, travel, prefs)
        for size in range(prefs.max_stops + 1)  # size 0 = don't go at all
        for route in permutations(stores, size)
    ]
    ordered = [_evaluate_online(o, orderable, cheapest, travel, prefs) for o in online]
    plans = in_store + ordered

    # Labels only compare trips that get as many essentials as possible.
    # Without this, "fastest" would always be staying at home.
    best_cover = max(_essentials_bought(p) for p in plans)
    pool = [p for p in plans if _essentials_bought(p) == best_cover]
    trips = [p for p in pool if p.fulfillment is Fulfillment.IN_STORE]

    def best(candidates, *key):
        return min(candidates, key=lambda p: (*(k(p) for k in key), p.stores))

    recommended = best(pool, lambda p: p.cost_min, lambda p: p.travel_min)
    # Prices are only comparable between trips that bring home the same things.
    same_basket = [p for p in pool if _items(p) >= _items(recommended)]
    winners = {
        "recommended": recommended,
        "cheapest": best(same_basket, lambda p: p.price, lambda p: p.travel_min),
    }
    if trips:  # these two only mean something for going yourself
        winners["fastest"] = best(trips, lambda p: p.travel_min, lambda p: p.cost_min)
        winners["fewest_stops"] = best(trips, lambda p: len(p.stores), lambda p: p.cost_min)
    # Always show the best of each online method, even if it misses something.
    for method in (Fulfillment.PICKUP, Fulfillment.DELIVERY):
        of_method = [p for p in ordered if p.fulfillment is method and p.purchases]
        if of_method:
            winners[method.value] = best(
                of_method, lambda p: -_essentials_bought(p), lambda p: p.cost_min
            )
    labelled: dict[int, list[str]] = {}
    for label, plan in winners.items():
        labelled.setdefault(id(plan), []).append(label)
    cheap = winners["cheapest"]
    saving = recommended.price - cheap.price
    if cheap is not recommended and saving < prefs.min_saving_to_show:
        del winners["cheapest"]
        labelled = {}
        for label, plan in winners.items():
            labelled.setdefault(id(plan), []).append(label)
    by_id = {id(p): p for p in winners.values()}
    options = tuple(TripOption(tuple(v), by_id[k]) for k, v in labelled.items())

    detours = {}
    if recommended.fulfillment is Fulfillment.IN_STORE:
        detours = _detours(recommended, trips)
    return TripResult(options, unavailable, detours)


def _evaluate_online(
    option: OnlineOption,
    needs: Sequence[SourcedNeed],
    cheapest: Sequence[Decimal],
    travel: TravelMinutes,
    prefs: TripPreferences,
) -> TripPlan:
    """An order is a one-store "route" with a fee and a wait, and no travel if delivered."""
    base = _evaluate((option.store_id,), needs, cheapest, travel, prefs, option.fulfillment)
    cost = (
        base.cost_min
        + float(option.fee) / prefs.value_of_time_per_hour * 60
        + option.wait_hours * prefs.wait_min_per_hour
    )
    return replace(
        base,
        price=base.price + option.fee,
        cost_min=cost,
        fee=option.fee,
        wait_hours=option.wait_hours,
    )


def _evaluate(
    route: tuple[str, ...],
    needs: Sequence[SourcedNeed],
    cheapest: Sequence[Decimal],
    travel: TravelMinutes,
    prefs: TripPreferences,
    fulfillment: Fulfillment = Fulfillment.IN_STORE,
) -> TripPlan:
    stops = (HOME, *route, HOME)
    travels = route and fulfillment is not Fulfillment.DELIVERY
    travel_min = sum(_minutes(travel, a, b) for a, b in pairwise(stops)) if travels else 0.0
    cost = travel_min + prefs.stop_penalty_min * max(0, len(route) - 1)

    purchases: list[Purchase] = []
    skipped: list[str] = []
    for need, floor in zip(needs, cheapest, strict=True):
        essential = need.line.essential
        miss_min = prefs.essential_miss_min if essential else prefs.optional_miss_min

        best: tuple[float, str, float] | None = None  # (score, store, p_found)
        for position, store in enumerate(route):
            choice = need.by_store.get(store)
            if choice is None:
                continue
            # If it's not on this shelf, later stops are a second chance.
            later = (need.by_store.get(s) for s in route[position:])
            p_found = 1 - _product(1 - c.offer.p_available for c in later if c)
            premium = float(choice.cost - floor) / prefs.value_of_time_per_hour * 60
            score = premium + miss_min * (1 - p_found)
            if choice.substitution:
                score += (1 - choice.substitution.quality) * prefs.substitution_max_min
            if best is None or score < best[0]:
                best = (score, store, p_found)

        if best is None:
            cost += miss_min
            skipped.append(need.line.ingredient_id)
        else:
            score, store, p_found = best
            cost += score
            purchases.append(
                Purchase(need.line.ingredient_id, store, need.by_store[store], essential, p_found)
            )

    price = sum((p.choice.cost for p in purchases), Decimal("0"))
    return TripPlan(route, tuple(purchases), tuple(skipped), travel_min, price, cost, fulfillment)


def _detours(recommended: TripPlan, pool: Sequence[TripPlan]) -> dict[str, float]:
    extra = {}
    for ingredient_id in recommended.skipped:
        with_item = [
            p.travel_min for p in pool if any(x.ingredient_id == ingredient_id for x in p.purchases)
        ]
        if with_item:
            extra[ingredient_id] = min(with_item) - recommended.travel_min
    return extra


def _items(plan: TripPlan) -> set[str]:
    return {p.ingredient_id for p in plan.purchases}


def _essentials_bought(plan: TripPlan) -> int:
    return sum(p.essential for p in plan.purchases)


def _minutes(travel: TravelMinutes, a: str, b: str) -> float:
    if (a, b) in travel:
        return travel[(a, b)]
    if (b, a) in travel:
        return travel[(b, a)]
    raise KeyError(f"No travel time between {a!r} and {b!r}")


def _product(values) -> float:
    result = 1.0
    for value in values:
        result *= value
    return result
