"""Gap analysis: compare what recipes need with what the pantry holds.

Pure function. Passing several recipes at once (a main plus a side) makes them
share the same stock, so one onion is never counted twice.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from pantry_agent.core.domain.ontology import Ontology, convert_like, lineage
from pantry_agent.core.domain.pantry import PantryItem
from pantry_agent.core.domain.quantities import Quantity
from pantry_agent.core.domain.recipes import Recipe

# Below this, we ask the user to check rather than trust the pantry entry.
MIN_CONFIDENCE = 0.7
OPTIONAL_WEIGHT = 0.25  # an optional ingredient counts a quarter as much
_EPSILON = 1e-6


class GapStatus(StrEnum):
    HAVE = "have"
    CHECK = "check"  # probably have it; amount, kind or existence unverified
    PARTIAL = "partial"
    MISSING = "missing"
    STAPLE = "staple"  # assumed on hand


@dataclass(frozen=True)
class GapLine:
    ingredient_id: str
    status: GapStatus
    essential: bool
    needed: Quantity | None
    missing: Quantity | None = None  # amount to buy; None if nothing or unknown
    note: str = ""

    @property
    def must_buy(self) -> bool:
        return self.status in (GapStatus.PARTIAL, GapStatus.MISSING)


@dataclass(frozen=True)
class GapReport:
    lines: tuple[GapLine, ...]

    @property
    def to_buy(self) -> tuple[GapLine, ...]:
        return tuple(line for line in self.lines if line.must_buy)

    @property
    def to_confirm(self) -> tuple[GapLine, ...]:
        return tuple(line for line in self.lines if line.status is GapStatus.CHECK)

    @property
    def coverage(self) -> float:
        """Weighted share (0..1) of the ingredients already on hand.

        Staples are left out, otherwise salt and water would inflate the score.
        CHECK counts as on hand: the UI asks the user to confirm it.
        """
        total = have = 0.0
        for line in self.lines:
            if line.status is GapStatus.STAPLE:
                continue
            weight = 1.0 if line.essential else OPTIONAL_WEIGHT
            total += weight
            have += weight * _fraction_on_hand(line)
        return have / total if total else 1.0


def _fraction_on_hand(line: GapLine) -> float:
    if line.status in (GapStatus.HAVE, GapStatus.CHECK):
        return 1.0
    if line.status is GapStatus.PARTIAL and line.needed and line.missing:
        return 1 - line.missing.amount / line.needed.amount
    return 0.0


@dataclass
class _Need:
    ingredient_id: str
    quantity: Quantity | None
    essential: bool


@dataclass
class _Stock:
    item: PantryItem
    remaining: Quantity | None = field(init=False)

    def __post_init__(self) -> None:
        self.remaining = self.item.quantity


def analyze_gap(
    recipes: Sequence[Recipe],
    pantry: Sequence[PantryItem],
    ontology: Ontology,
    *,
    servings: int | None = None,
    out_of: Collection[str] = (),
) -> GapReport:
    """Work out what is missing to cook `recipes`.

    servings: scale every recipe to this many people (None = as written).
    out_of:   staple ids the user says they've run out of.
    """
    needs = _collect_needs(recipes, ontology, servings)
    stock = [_Stock(item) for item in pantry]

    # Most specific needs go first: "yellow onion" takes its yellow onion
    # before a plain "onion" need can use it up.
    order = sorted(
        range(len(needs)),
        key=lambda i: len(lineage(needs[i].ingredient_id, ontology)),
        reverse=True,
    )
    lines = {i: _resolve(needs[i], stock, ontology, out_of) for i in order}
    return GapReport(tuple(lines[i] for i in range(len(needs))))


def _collect_needs(
    recipes: Sequence[Recipe], ontology: Ontology, servings: int | None
) -> list[_Need]:
    """Scale recipe lines and merge repeats (butter for the pan AND the sauce)."""
    needs: list[_Need] = []
    for recipe in recipes:
        scale = servings / recipe.servings if servings else 1.0
        for line in recipe.ingredients:
            quantity = line.quantity
            if quantity:
                quantity = quantity.model_copy(update={"amount": quantity.amount * scale})
            _merge(needs, _Need(line.ingredient_id, quantity, line.essential), ontology)
    return needs


def _merge(needs: list[_Need], new: _Need, ontology: Ontology) -> None:
    for need in needs:
        if need.ingredient_id != new.ingredient_id:
            continue
        if new.quantity is None:
            need.essential |= new.essential
            return
        if need.quantity is None:
            need.quantity = new.quantity
            need.essential |= new.essential
            return
        added = convert_like(new.quantity, need.quantity, new.ingredient_id, ontology)
        if added:
            total = need.quantity.amount + added.amount
            need.quantity = need.quantity.model_copy(update={"amount": total})
            need.essential |= new.essential
            return
    needs.append(new)  # first sighting, or units that can't be added together


def _resolve(
    need: _Need, stock: list[_Stock], ontology: Ontology, out_of: Collection[str]
) -> GapLine:
    def line(status: GapStatus, missing: Quantity | None = None, note: str = "") -> GapLine:
        return GapLine(need.ingredient_id, status, need.essential, need.quantity, missing, note)

    ingredient = ontology.get(need.ingredient_id)
    if ingredient and ingredient.is_staple and need.ingredient_id not in out_of:
        return line(GapStatus.STAPLE)

    # Pantry entries that are this ingredient or a more specific kind of it.
    matches = [s for s in stock if need.ingredient_id in lineage(s.item.ingredient_id, ontology)]
    trusted = [s for s in matches if s.item.confidence >= MIN_CONFIDENCE]

    if need.quantity is None:
        if trusted:
            return line(GapStatus.HAVE)
        if matches:
            return line(GapStatus.CHECK, note="not sure you still have this")
    else:
        remaining = need.quantity.amount
        unmeasured = False
        for s in trusted:
            if s.remaining is None:
                unmeasured = True
                continue
            available = convert_like(s.remaining, need.quantity, s.item.ingredient_id, ontology)
            if available is None:
                unmeasured = True
                continue
            used = min(available.amount, remaining)
            remaining -= used
            left = available.model_copy(update={"amount": available.amount - used})
            s.remaining = left
            if remaining <= _EPSILON:
                return line(GapStatus.HAVE)

        if unmeasured:
            return line(GapStatus.CHECK, note="check you have enough")
        if len(trusted) < len(matches):
            return line(GapStatus.CHECK, note="not sure you still have this")
        if remaining < need.quantity.amount - _EPSILON:
            short = need.quantity.model_copy(update={"amount": remaining})
            return line(GapStatus.PARTIAL, missing=short)

    # The pantry only has the generic thing ("onion") but we need a specific one.
    ancestors = set(lineage(need.ingredient_id, ontology)[1:])
    if any(s.item.ingredient_id in ancestors for s in stock):
        return line(GapStatus.CHECK, note="check it's the right kind")

    return line(GapStatus.MISSING, missing=need.quantity)
