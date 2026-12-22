"""Sourcing: for each thing to buy, which product would the user pick up at each store?

The result is the grid the trip optimizer (step 4) works from:
    need x store -> product, number of packs, cost, chance it is on the shelf
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict, Field

from pantry_agent.core.domain.gap import GapLine, GapReport
from pantry_agent.core.domain.ingredients import Allergen
from pantry_agent.core.domain.ontology import Ontology, convert_like, lineage
from pantry_agent.core.domain.quantities import Quantity
from pantry_agent.core.domain.recommend import is_safe_ingredient
from pantry_agent.core.domain.substitutions import Substitution

# A product at least this likely to be on the shelf counts as "likely".
LIKELY_AVAILABLE = 0.6
# Preferring smaller packs stops making sense beyond this many of them.
MAX_SENSIBLE_PACKS = 3


class Product(BaseModel):
    """A store product (SKU). Comes from the conglomerate's catalog."""

    model_config = ConfigDict(frozen=True)

    sku: str
    ingredient_id: str
    name: str
    pack: Quantity
    allergens: frozenset[Allergen] = frozenset()
    store_brand: bool = False


class Offer(BaseModel):
    """One product at one store, right now."""

    model_config = ConfigDict(frozen=True)

    store_id: str
    sku: str
    price: Decimal = Field(gt=0)
    p_available: float = Field(ge=0, le=1)
    # How fresh the stock signal is and what kind it was, so the UI can say so.
    as_of: datetime | None = None
    basis: str | None = None


class PackPreference(StrEnum):
    LEAST_LEFTOVER = "least_leftover"
    BEST_UNIT_PRICE = "best_unit_price"


@dataclass(frozen=True)
class Choice:
    product: Product
    offer: Offer
    packs: int
    # False when we couldn't compare the pack with the amount needed
    # (e.g. need "2 each", product sold by weight with no piece weight).
    amount_verified: bool
    # Set when this product replaces what the recipe asked for.
    substitution: Substitution | None = None

    @property
    def cost(self) -> Decimal:
        return self.offer.price * self.packs


@dataclass(frozen=True)
class SourcedNeed:
    line: GapLine
    by_store: dict[str, Choice]  # a store is absent if it has nothing suitable


def source_needs(
    report: GapReport,
    products: Iterable[Product],
    offers: Iterable[Offer],
    ontology: Ontology,
    *,
    preference: PackPreference = PackPreference.LEAST_LEFTOVER,
    avoid: Collection[Allergen] = (),
    substitutions: Collection[Substitution] = (),
    waived: Mapping[str, Collection[Allergen]] = MappingProxyType({}),
) -> tuple[SourcedNeed, ...]:
    """Pick one product per store for every line the user has to buy.

    waived: ingredient id -> allergens the customer chose to ignore for that ingredient,
    because a recipe they confirmed needs it. It lets those products through for that
    line only; every other line keeps the full allergy filter.
    """
    products = list(products)
    pools: dict[frozenset, list[Product]] = {}

    def safe_for(line: GapLine) -> list[Product]:
        line_avoid = frozenset(avoid) - frozenset(waived.get(line.ingredient_id, ()))
        if line_avoid not in pools:  # hard filter, on the product and on its ingredient
            pools[line_avoid] = [
                p
                for p in products
                if p.allergens.isdisjoint(line_avoid)
                and is_safe_ingredient(p.ingredient_id, line_avoid, ontology)
            ]
        return pools[line_avoid]

    offers_by_sku: dict[str, list[Offer]] = {}
    for offer in offers:
        if offer.p_available > 0:
            offers_by_sku.setdefault(offer.sku, []).append(offer)

    sourced = []
    for line in report.to_buy:
        candidates: dict[str, list[tuple[tuple, Choice]]] = {}
        swaps = [s for s in substitutions if s.ingredient_id == line.ingredient_id]
        for product in safe_for(line):
            kinds = lineage(product.ingredient_id, ontology)
            # The exact ingredient (or a more specific kind), else a substitute.
            sub = None
            if line.ingredient_id not in kinds:
                usable = [s for s in swaps if s.substitute_id in kinds]
                if not usable:
                    continue
                sub = max(usable, key=lambda s: s.quality)
            for offer in offers_by_sku.get(product.sku, ()):
                key, choice = _evaluate(line, product, offer, ontology, preference, sub)
                # Exact beats substitute; better substitutes beat worse ones.
                exactness = (0, 0.0) if sub is None else (1, -sub.quality)
                candidates.setdefault(offer.store_id, []).append(((*exactness, *key), choice))
        by_store = {store: _pick(found) for store, found in candidates.items()}
        sourced.append(SourcedNeed(line, by_store))
    return tuple(sourced)


def _evaluate(
    line: GapLine,
    product: Product,
    offer: Offer,
    ontology: Ontology,
    preference: PackPreference,
    sub: Substitution | None,
) -> tuple[tuple, Choice]:
    """Build the choice and its sort key (lower is better)."""
    size = None
    target = line.missing
    if target and sub:
        target = target.model_copy(update={"amount": target.amount * sub.ratio})
    if target:
        size = convert_like(product.pack, target, product.ingredient_id, ontology)

    if size and size.amount > 0:
        packs = max(1, math.ceil(target.amount / size.amount - 1e-9))
    else:
        packs = 1  # no amount to compare against: one pack

    choice = Choice(
        product, offer, packs, amount_verified=bool(size) or not target, substitution=sub
    )
    unverified = not choice.amount_verified

    if size and preference is PackPreference.BEST_UNIT_PRICE:
        key = (unverified, float(offer.price) / size.amount, choice.cost)
    elif size:
        key = (unverified, packs > MAX_SENSIBLE_PACKS, packs * size.amount, packs, choice.cost)
    else:
        key = (unverified, choice.cost)
    return key, choice


def _pick(found: list[tuple[tuple, Choice]]) -> Choice:
    """Best-ranked among the likely-available; otherwise the most likely one."""
    likely = [f for f in found if f[1].offer.p_available >= LIKELY_AVAILABLE]
    if likely:
        return min(likely, key=lambda f: (f[0], f[1].product.sku))[1]
    return min(found, key=lambda f: (-f[1].offer.p_available, f[0], f[1].product.sku))[1]
