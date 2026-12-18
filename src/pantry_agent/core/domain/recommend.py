"""Rank recipes by how little shopping they need. Allergens are a hard filter."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from pantry_agent.core.domain.gap import GapReport, analyze_gap
from pantry_agent.core.domain.ingredients import Allergen
from pantry_agent.core.domain.ontology import Ontology, lineage
from pantry_agent.core.domain.pantry import PantryItem
from pantry_agent.core.domain.recipes import Recipe


@dataclass(frozen=True)
class RecipeMatch:
    recipe: Recipe
    gap: GapReport


def is_safe(recipe: Recipe, avoid: Collection[Allergen], ontology: Ontology) -> bool:
    """False if any ingredient, optional ones included, might contain an allergen."""
    if not avoid:
        return True
    for line in recipe.ingredients:
        if line.ingredient_id not in ontology:
            return False  # unknown ingredient: we can't vouch for it
        for ingredient_id in lineage(line.ingredient_id, ontology):
            known = ontology.get(ingredient_id)
            if known and not known.allergens.isdisjoint(avoid):
                return False
    return True


def is_safe_ingredient(ingredient_id: str, avoid: Collection[Allergen], ontology: Ontology) -> bool:
    if not avoid:
        return True
    if ingredient_id not in ontology:
        return False
    return all(
        ontology[i].allergens.isdisjoint(avoid)
        for i in lineage(ingredient_id, ontology)
        if i in ontology
    )


def recommend_recipes(
    recipes: Sequence[Recipe],
    pantry: Sequence[PantryItem],
    ontology: Ontology,
    *,
    avoid: Collection[Allergen] = (),
    max_time_min: int | None = None,
    servings: int | None = None,
    out_of: Collection[str] = (),
    limit: int = 5,
) -> list[RecipeMatch]:
    matches = [
        RecipeMatch(r, analyze_gap([r], pantry, ontology, servings=servings, out_of=out_of))
        for r in recipes
        if not r.is_side
        and is_safe(r, avoid, ontology)
        and (max_time_min is None or r.time_min <= max_time_min)
    ]
    matches.sort(key=lambda m: (-m.gap.coverage, len(m.gap.to_buy), m.recipe.time_min, m.recipe.id))
    return matches[:limit]
