"""A recipe the user pasted in: from a website, a video description, a post or a notebook.

The model only reads out the ingredients; the method is not kept, and a source
link is stored but never opened. As with AI-written recipes, every ingredient
must be one the store's list knows, and a person approves it before anyone is
offered it. The model could still misread a line, so the reviewer is shown the
recipe's own wording and any allergen the text mentions but the list lacks.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from pantry_agent.core.domain.ingredients import Allergen
from pantry_agent.core.domain.ontology import Ontology, lineage
from pantry_agent.core.domain.quantities import Unit, UnknownUnitError
from pantry_agent.core.domain.recipes import Recipe
from pantry_agent.core.model import (
    DraftIngredient,
    DraftRecipe,
    ModelClient,
    ModelError,
    ReadRecipe,
)
from pantry_agent.core.ports import Ports
from pantry_agent.core.recipe_writer import checked, dish_key
from pantry_agent.core.review import Imported, Status

MAX_CHARS = 8000
MAX_AMOUNT = 10000
# From the tap or freezer: nothing to shop for, and no allergen. Exact names only.
_WATER = {
    "water", "cold water", "warm water", "hot water", "boiling water",
    "ice water", "ice", "ice cubes",
}

_A = Allergen
_ALLERGEN_WORDS = {
    _A.MILK: "milk butter cheese cream yogurt yoghurt ghee paneer parmesan buttermilk",
    _A.EGG: "egg mayonnaise mayo",
    _A.FISH: "fish anchovy anchovies tuna salmon",
    _A.SHELLFISH: "shrimp prawn crab lobster",
    _A.TREE_NUT: "almond cashew walnut pecan pistachio hazelnut",
    _A.PEANUT: "peanut groundnut",
    _A.WHEAT: "wheat flour bread breadcrumb pasta spaghetti",
    _A.SOY: "soy soya tofu edamame miso",
    _A.SESAME: "sesame tahini",
}
# Names that contain an allergen word without containing the allergen.
_HARMLESS = {
    "peanut butter": "peanut",
    "almond milk": "almond",
    "coconut milk": "",
    "coconut cream": "",
    "cream of tartar": "",
}


@dataclass(frozen=True)
class ImportResult:
    status: str  # queued, duplicate, unknown_ingredients, not_a_recipe or unavailable
    message: str


def import_recipe(model: ModelClient, ports: Ports, text: str, source_url: str) -> ImportResult:
    ontology = ports.catalog.ontology()
    got = read_known(model, ontology, text)
    if isinstance(got, ImportResult):
        return got
    read, recipe, _ = got
    key = dish_key(recipe.title)
    queued = [i for status in Status for i in ports.review.items(status)]
    held = any(i.key == key for i in queued)
    if held or any(dish_key(r.title) == key for r in ports.recipes.all()):
        return ImportResult("duplicate", f"{recipe.title} is already in the list or was reviewed.")
    imported = Imported(
        source_url=source_url,
        lines=tuple(i.line[:200] for i in read.ingredients),
        warnings=tuple(_warnings(text, [i.ingredient_id for i in recipe.ingredients], ontology)),
    )
    ports.review.submit(key, recipe, read.takes_sides, imported)
    return ImportResult(
        "queued", f"Added {recipe.title} for review. It will be suggested once it's approved."
    )


def read_known(
    model: ModelClient, ontology: Ontology, text: str
) -> tuple[ReadRecipe, Recipe, Mapping[str, str]] | ImportResult:
    """The text read as a recipe whose every ingredient we know, or why it can't be."""
    ids_by_name = {n.lower(): i.id for i in ontology.values() for n in (i.name, *i.synonyms)}
    try:
        read = model.read_recipe(text[:MAX_CHARS], sorted(ids_by_name))
    except ModelError:
        return ImportResult("unavailable", "I couldn't read that just now. Please try again.")
    if read is None:
        return ImportResult("not_a_recipe", "I couldn't find a recipe with ingredients in that.")
    bought = tuple(i for i in read.ingredients if i.name.lower() not in _WATER)
    if not bought:
        return ImportResult("not_a_recipe", "I couldn't find a recipe with ingredients in that.")
    read = read.model_copy(update={"ingredients": bought})
    unknown = sorted({i.name for i in read.ingredients if i.name.lower() not in ids_by_name})
    if unknown:
        return ImportResult(
            "unknown_ingredients",
            f"I can't add {read.title} yet. I don't stock or know the allergens of: "
            f"{', '.join(unknown)}.",
        )
    recipe = checked(_draft(read, ids_by_name), ids_by_name)
    if recipe is None:
        return ImportResult("not_a_recipe", "I couldn't turn that into a recipe.")
    return read, recipe, ids_by_name


def _draft(read: ReadRecipe, ids_by_name: Mapping[str, str]) -> DraftRecipe:
    """One line per ingredient. An amount we can't use is left out, never guessed."""
    lines: dict[str, DraftIngredient] = {}
    for item in read.ingredients:
        amount, unit = item.amount, item.unit
        try:
            Unit.parse(unit or "each")
        except UnknownUnitError:
            amount, unit = None, ""
        if amount is not None and not 0 < amount <= MAX_AMOUNT:
            amount = None
        key = ids_by_name[item.name.lower()]
        if held := lines.get(key):  # listed twice, say for the dough and the glaze
            essential = held.essential or item.essential
            lines[key] = held.model_copy(update={"amount": None, "essential": essential})
        else:
            lines[key] = DraftIngredient(
                name=item.name, amount=amount, unit=unit, essential=item.essential
            )
    return DraftRecipe(
        title=read.title[:80],
        servings=read.servings,
        time_min=read.time_min,
        takes_sides=read.takes_sides,
        ingredients=tuple(lines.values()),
    )


def _warnings(text: str, ingredient_ids: list[str], ontology: Ontology) -> list[str]:
    held = {
        allergen
        for i in ingredient_ids
        for part in lineage(i, ontology)
        if part in ontology
        for allergen in ontology[part].allergens
    }
    text = text.lower()
    for phrase, means in _HARMLESS.items():
        text = text.replace(phrase, f" {means} ")
    return [
        f"the text mentions {allergen.value}, but no listed ingredient contains it"
        for allergen, words in _ALLERGEN_WORDS.items()
        if allergen not in held and re.search(rf"\b({'|'.join(words.split())})(e?s)?\b", text)
    ]
