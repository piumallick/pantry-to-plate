"""Rewrite a recipe around an allergy or diet by swapping or leaving out ingredients.

Pure code, no model: swaps come only from the catalog's substitution list, and the
result is checked with the same `is_safe` rule as every other recipe. If any essential
ingredient has no safe swap the recipe can't be adapted, and we say so.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass

from pantry_agent.core.domain.ingredients import Allergen, Diet
from pantry_agent.core.domain.ontology import Ontology, lineage
from pantry_agent.core.domain.recipes import Recipe, RecipeIngredient, RecipeSource
from pantry_agent.core.domain.recommend import is_safe, is_safe_ingredient
from pantry_agent.core.domain.substitutions import Substitution

ADAPTED_SUFFIX = "_adapted"


@dataclass(frozen=True)
class Swap:
    ingredient_id: str  # what the recipe asked for
    substitute_id: str | None  # what to use instead; None: leave it out


@dataclass(frozen=True)
class Adaptation:
    recipe: Recipe  # the new version, with its own id
    original_id: str
    swaps: tuple[Swap, ...]


def swap_texts(swaps: Iterable[Swap], ontology: Ontology) -> list[str]:
    """Plain words for each change, e.g. "milk → coconut milk" or "leave out cheese"."""
    return [
        f"leave out {ontology[s.ingredient_id].name}"
        if s.substitute_id is None
        else f"{ontology[s.ingredient_id].name} → {ontology[s.substitute_id].name}"
        for s in swaps
    ]


def adapt_recipe(
    recipe: Recipe,
    avoid: Collection[Allergen],
    ontology: Ontology,
    substitutions: Iterable[Substitution],
    diet: Diet = Diet.ANY,
) -> Adaptation | None:
    """The recipe made safe, or None if it is already safe or can't be made safe."""
    if is_safe(recipe, avoid, ontology, diet):
        return None
    options = sorted(substitutions, key=lambda s: -s.quality)
    lines: list[RecipeIngredient] = []
    swaps: list[Swap] = []
    for line in recipe.ingredients:
        if is_safe_ingredient(line.ingredient_id, avoid, ontology, diet):
            lines.append(line)
            continue
        kinds = lineage(line.ingredient_id, ontology)
        chosen = next(
            (
                s
                for s in options
                if s.ingredient_id in kinds
                and s.substitute_id in ontology
                and is_safe_ingredient(s.substitute_id, avoid, ontology, diet)
            ),
            None,
        )
        if chosen is not None:
            quantity = line.quantity
            if quantity is not None:
                quantity = quantity.model_copy(update={"amount": quantity.amount * chosen.ratio})
            lines.append(
                line.model_copy(
                    update={"ingredient_id": chosen.substitute_id, "quantity": quantity}
                )
            )
            swaps.append(Swap(line.ingredient_id, chosen.substitute_id))
        elif not line.essential and line.ingredient_id in ontology:
            swaps.append(Swap(line.ingredient_id, None))  # a garnish: the dish works without it
        else:
            return None
    lines = _merged(lines)
    if not lines:
        return None
    adapted = recipe.model_copy(
        update={
            "id": recipe.id + ADAPTED_SUFFIX,
            "title": f"{recipe.title} (adapted)",
            "ingredients": tuple(lines),
            "source": RecipeSource.ADAPTED,
            "steps": _steps(recipe, swaps, ontology),
        }
    )
    # The same rule as every recipe: never trust the swap logic alone.
    if not is_safe(adapted, avoid, ontology, diet):
        return None
    return Adaptation(adapted, recipe.id, tuple(swaps))


def _merged(lines: list[RecipeIngredient]) -> list[RecipeIngredient]:
    """Two swaps can land on the same ingredient (yogurt and cream both become coconut milk):
    one line, with the amounts added. Amounts in different units stay as separate lines."""
    merged: list[RecipeIngredient] = []
    for line in lines:
        for i, before in enumerate(merged):
            a, b = before.quantity, line.quantity
            if (
                before.ingredient_id == line.ingredient_id
                and a is not None
                and b is not None
                and a.unit == b.unit
            ):
                merged[i] = before.model_copy(
                    update={
                        "quantity": a.model_copy(update={"amount": a.amount + b.amount}),
                        "essential": before.essential or line.essential,
                    }
                )
                break
        else:
            merged.append(line)
    return merged


def _steps(recipe: Recipe, swaps: list[Swap], ontology: Ontology) -> tuple[str, ...]:
    if not recipe.steps:
        return ()
    changes = "; ".join(swap_texts(swaps, ontology))
    return (f"Before you start, make these changes to the method: {changes}.", *recipe.steps)
