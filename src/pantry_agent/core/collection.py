"""Dishes from an outside, licensed recipe collection, searched when we don't hold the dish.

Off unless a collection is set up. A match goes through the same checks as a pasted-in
recipe: the model only reads the ingredients out, every one must be on our list, and a
person approves the recipe before it is suggested to anyone else. The same allergy and
time rules then apply. The collection's name, licence and link stay with the recipe.
"""

from __future__ import annotations

from dataclasses import dataclass

from pantry_agent.core.domain.recipes import Recipe, RecipeSource
from pantry_agent.core.model import ModelClient
from pantry_agent.core.ports import CollectionRecipe, Ports
from pantry_agent.core.recipe_import import _warnings, read_known
from pantry_agent.core.recipe_writer import extra_words, title_fits
from pantry_agent.core.review import Imported

SEARCHED = 6  # results asked for
LOOK_AT = 3  # candidates read, closest title first; each costs a model call


@dataclass(frozen=True)
class FromCollection:
    recipe: Recipe
    takes_sides: bool
    imported: Imported


def credit(found: CollectionRecipe) -> str:
    parts = [found.source or "Recipe collection"]
    if found.license:
        parts.append(f"licence: {found.license}")
    if found.url:
        parts.append(found.url)
    return ", ".join(parts)


def find_in_collection(model: ModelClient, ports: Ports, dish: str) -> FromCollection | None:
    """The first collection recipe that is the named dish and that we can fully read."""
    if ports.collection is None:
        return None
    ontology = ports.catalog.ontology()
    results = ports.collection.search(dish, SEARCHED) or ()
    # The search's nearest guess isn't the dish. Of those that are, the closest title first
    # ("Hummus I" before "Hummus with Sprouted Chickpea"); search order breaks ties.
    fits = [r for r in results if title_fits(dish, r.title)]
    for found in sorted(fits, key=lambda r: extra_words(dish, r.title))[:LOOK_AT]:
        got = read_known(model, ontology, found.text)
        if not isinstance(got, tuple):
            continue
        read, recipe, _ = got
        recipe = recipe.model_copy(
            update={"source": RecipeSource.COLLECTION, "credit": credit(found)}
        )
        imported = Imported(
            source_url=found.url,
            from_collection=found.source or "collection",
            lines=tuple(i.line[:200] for i in read.ingredients),
            warnings=tuple(
                _warnings(found.text, [i.ingredient_id for i in recipe.ingredients], ontology)
            ),
        )
        return FromCollection(recipe, read.takes_sides, imported)
    return None
