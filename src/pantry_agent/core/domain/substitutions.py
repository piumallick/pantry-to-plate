"""Substitutions: "no onions here, but shallots will do"."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from pydantic import BaseModel, ConfigDict, Field

from pantry_agent.core.domain.gap import MIN_CONFIDENCE, GapReport
from pantry_agent.core.domain.ontology import Ontology, lineage
from pantry_agent.core.domain.pantry import PantryItem


class Substitution(BaseModel):
    """One direction only: A replacing B says nothing about B replacing A."""

    model_config = ConfigDict(frozen=True)

    ingredient_id: str  # what the recipe asks for
    substitute_id: str  # what to use instead
    quality: float = Field(gt=0, le=1)  # 1.0 = nobody would notice
    ratio: float = Field(default=1.0, gt=0)  # substitute amount per original amount
    # True: only for rewriting a recipe around an allergy. Shopping and "use what you
    # have" don't use it, so it never changes what a non-allergic shopper is offered.
    allergy_only: bool = False


def pantry_substitutes(
    report: GapReport,
    pantry: Sequence[PantryItem],
    substitutions: Iterable[Substitution],
    ontology: Ontology,
) -> dict[str, Substitution]:
    """Things already at home that could stand in for something on the shopping list.

    Suggestions only: the user decides, and we don't check the amount.
    """
    at_home = [i.ingredient_id for i in pantry if i.confidence >= MIN_CONFIDENCE]
    found: dict[str, Substitution] = {}
    ordered = sorted(substitutions, key=lambda s: -s.quality)
    for line in report.to_buy:
        for sub in ordered:
            if sub.ingredient_id == line.ingredient_id and any(
                sub.substitute_id in lineage(item, ontology) for item in at_home
            ):
                found[line.ingredient_id] = sub
                break
    return found
