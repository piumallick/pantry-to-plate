"""In-memory implementations of every port, for tests, demos and local development."""

from __future__ import annotations

import json
import math
import os
import threading
from collections.abc import Collection, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from pantry_agent.adapters.memory import sample_metro as data
from pantry_agent.adapters.memory.events import MemoryEventLog
from pantry_agent.adapters.memory.review import MemoryReviewQueue
from pantry_agent.adapters.reported_stock import ReportedAvailability
from pantry_agent.core.domain.optimizer import (
    HOME,
    EstimatedMinutes,
    Fulfillment,
    OnlineOption,
)
from pantry_agent.core.domain.pantry import PantryItem
from pantry_agent.core.domain.quantities import Quantity, Unit
from pantry_agent.core.ports import (
    AvailabilityEstimate,
    Channel,
    GeoPoint,
    Ports,
    Purchase,
    Store,
    TravelMode,
    UserProfile,
)
from pantry_agent.core.review import ReviewedRecipes, ReviewQueue

# Rough speeds in km/h. Real routing comes from the Azure Maps adapter.
_SPEED = {TravelMode.DRIVE: 30, TravelMode.TRANSIT: 18, TravelMode.WALK: 5}
_DETOUR_FACTOR = 1.3  # streets are longer than straight lines


def _km(a: GeoPoint, b: GeoPoint) -> float:
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat, dlon = lat2 - lat1, math.radians(b.lon - a.lon)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


class MemoryCatalog:
    def ontology(self):
        return {i.id: i for i in data.INGREDIENTS}

    def products(self):
        return data.PRODUCTS

    def substitutions(self):
        return data.SUBSTITUTIONS


class MemoryRecipes:
    def all(self):
        return data.RECIPES

    def get(self, recipe_id):
        return next(r for r in data.RECIPES if r.id == recipe_id)

    def sides(self, recipe_id):
        return [self.get(side) for side in data.PAIRINGS.get(recipe_id, ())]


class KeywordSearch:
    """Stand-in for search by meaning: counts shared words."""

    def search(self, text, limit):
        words = set(text.lower().replace("-", " ").split()) - {"a", "and", "some", "the", "with"}
        scored = []
        for recipe in data.RECIPES:
            names = [i.ingredient_id.split(":")[-1] for i in recipe.ingredients]
            document = " ".join([recipe.title, *names]).lower().replace("_", " ")
            score = len(words & set(document.replace("-", " ").split()))
            # Most of the words must fit, or "chocolate cake" would find any cake.
            if score * 2 > len(words):
                scored.append((-score, recipe.id))
        return [recipe_id for _, recipe_id in sorted(scored)][:limit]


class MemoryStores:
    def nearby(self, origin: GeoPoint, limit: int) -> Sequence[Store]:
        return sorted(data.STORES, key=lambda s: _km(origin, s.location))[:limit]


def _carried(store_ids: Collection[str], skus: Collection[str]):
    for store_id in store_ids:
        for sku in skus:
            if sku not in data.NOT_CARRIED[store_id]:
                yield store_id, sku


class MemoryPrices:
    def prices(self, store_ids, skus, channel: Channel):
        # Both channels are priced alike here (open question D10).
        return {
            (store, sku): _price(store, sku, data.DEALS.get((store, sku), "1"))
            for store, sku in _carried(store_ids, skus)
        }


def _price(store: str, sku: str, share: str = "1") -> Decimal:
    full = data.BASE_PRICES[sku] * Decimal(data.PRICE_FACTOR[store])
    return (full * Decimal(share)).quantize(Decimal("0.01"))


class MemoryDeals:
    def regular_prices(self, store_ids, skus):
        return {
            (store, sku): _price(store, sku)
            for store, sku in _carried(store_ids, skus)
            if (store, sku) in data.DEALS
        }


class MemoryAvailability:
    def availability(self, store_ids, skus, channel: Channel):
        # Both channels alike here too (open question D11).
        as_of = datetime.now(UTC)
        return [
            AvailabilityEstimate(
                store,
                sku,
                data.AVAILABILITY.get((store, sku), data.DEFAULT_AVAILABILITY),
                as_of,
                "snapshot",
            )
            for store, sku in _carried(store_ids, skus)
        ]


class StraightLineTravel:
    def minutes(self, origin: GeoPoint, stores: Sequence[Store], mode: TravelMode):
        points = {HOME: origin} | {s.id: s.location for s in stores}
        return EstimatedMinutes(
            {
                (a, b): _km(points[a], points[b]) * _DETOUR_FACTOR / _SPEED[mode] * 60
                for a in points
                for b in points
                if a != b
            }
        )


class MemoryOrderOptions:
    def options(self, stores: Sequence[Store]) -> Sequence[OnlineOption]:
        found = []
        pickup = next((s for s in stores if s.pickup), None)  # nearest first
        if pickup:
            found.append(
                OnlineOption(
                    fulfillment=Fulfillment.PICKUP,
                    store_id=pickup.id,
                    fee=Decimal("0"),
                    wait_hours=1,
                )
            )
        delivery = next((s for s in stores if s.delivery), None)
        if delivery:
            found.append(
                OnlineOption(
                    fulfillment=Fulfillment.DELIVERY,
                    store_id=delivery.id,
                    fee=Decimal("5.99"),
                    wait_hours=3,
                )
            )
        return found


class MemoryPantry:
    def __init__(self) -> None:
        self._items: dict[str, list[PantryItem]] = {}

    def get(self, customer_ref):
        return list(self._items.get(customer_ref, []))

    def save(self, customer_ref, items):
        self._items[customer_ref] = list(items)


class MemoryHistory:
    """Made-up purchases, the same for everyone."""

    def recent(self, customer_ref):
        return [
            Purchase("ing:onion", None, 3),
            Purchase("ing:spinach", None, 3),
            Purchase("ing:rice", Quantity(amount=2, unit=Unit.LB), 6),
            Purchase("ing:spaghetti", Quantity(amount=1, unit=Unit.LB), 12),
        ]


class MemoryProfiles:
    def __init__(self) -> None:
        self.profiles: dict[str, UserProfile] = {}

    def get(self, customer_ref):
        return self.profiles.get(customer_ref, UserProfile())

    def save(self, customer_ref, profile):
        self.profiles[customer_ref] = profile

    def delete(self, customer_ref):
        self.profiles.pop(customer_ref, None)


class FileProfiles(MemoryProfiles):
    """Keeps preferences across restarts of the local server."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path, self._mutex = path, threading.RLock()
        if path.exists():
            rows = json.loads(path.read_text())
            self.profiles = {k: UserProfile.model_validate(v) for k, v in rows.items()}

    def save(self, customer_ref, profile):
        with self._mutex:
            super().save(customer_ref, profile)
            self._write()

    def delete(self, customer_ref):
        with self._mutex:
            super().delete(customer_ref)
            self._write()

    def _write(self):
        temp = self._path.with_name(self._path.name + ".tmp")
        rows = {k: v.model_dump(mode="json") for k, v in self.profiles.items()}
        temp.write_text(json.dumps(rows, indent=1))
        os.replace(temp, self._path)


def sample_ports(review: ReviewQueue | None = None) -> Ports:
    review = review or MemoryReviewQueue()
    events = MemoryEventLog()
    return Ports(
        catalog=MemoryCatalog(),
        recipes=ReviewedRecipes(MemoryRecipes(), review),
        review=review,
        stores=MemoryStores(),
        prices=MemoryPrices(),
        availability=ReportedAvailability(MemoryAvailability(), events),
        events=events,
        deals=MemoryDeals(),
        travel=StraightLineTravel(),
        orders=MemoryOrderOptions(),
        pantry=MemoryPantry(),
        profiles=MemoryProfiles(),
        search=KeywordSearch(),
        history=MemoryHistory(),
    )
