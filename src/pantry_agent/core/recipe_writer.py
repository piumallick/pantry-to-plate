"""Recipes written by the model, for dishes the catalog doesn't have.

Everything is checked here. A draft is used only if every ingredient is one the
store's list knows, because that is where allergens and products come from:
dropping or guessing an ingredient could hide an allergen. Allergy, time and
pantry rules are then applied by the same code as for curated recipes.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping

from pantry_agent.core.domain.quantities import Quantity, Unit, UnknownUnitError
from pantry_agent.core.domain.recipes import Recipe, RecipeIngredient, RecipeSource
from pantry_agent.core.model import DraftRecipe, ModelClient, ModelError

_FILLER = {"a", "an", "and", "some", "the", "with"}
# Words that don't turn a dish into a different one.
_LOOSE = {"classic", "dish", "easy", "homemade", "quick", "recipe", "sauce", "simple"}


# Other ways of spelling the same dish word. Kept short and exact on purpose: matching words
# loosely would accept "chicken marsala" for "chicken masala", a different dish.
_SPELLINGS = {
    "biriyani": "biryani", "briyani": "biryani", "hummous": "hummus", "humus": "hummus",
    "hommus": "hummus", "houmous": "hummus", "lasagne": "lasagna", "guacamoli": "guacamole",
    "omelet": "omelette", "yoghurt": "yogurt", "chilli": "chili", "chile": "chili",
    "courgette": "zucchini", "aubergine": "eggplant", "doughnut": "donut", "kabob": "kebab",
    "kebap": "kebab", "spaghettis": "spaghetti", "tumeric": "turmeric",
}  # fmt: skip


def _singular(word: str) -> str:
    if word.endswith("oes"):
        return word[:-2]
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def _words(text: str) -> set[str]:
    found = {spelling(_singular(spelling(w))) for w in re.findall(r"\w+", text.lower())}
    return found - _FILLER


def dish_key(dish: str) -> str:
    """One key for the ways of naming the same dish: word order, plurals, filler."""
    return " ".join(sorted(_words(dish)))


def suits(craving: str, recipe: Recipe, ids_by_name: Mapping[str, str]) -> bool:
    """Whether most of what they fancy is in the title or the ingredient names."""
    used = {line.ingredient_id for line in recipe.ingredients}
    text = " ".join([recipe.title, *(n for n, i in ids_by_name.items() if i in used)])
    asked = _words(craving)
    return len(asked & _words(text)) * 2 > len(asked)


def title_fits(dish: str, title: str) -> bool:
    """Whether a catalog title is the dish that was named.

    Either the title says all of it, or it says more only in loose words:
    "noodles with peanut sauce" is "Peanut noodles"; "chicken peanut noodles" is not.
    """
    asked, held = _words(dish), _words(title)
    return asked <= held or (held <= asked and asked - held <= _LOOSE)


def spelling(word: str) -> str:
    """The word as we spell it: "biriyani" is "biryani"."""
    return _SPELLINGS.get(word, word)


def extra_words(dish: str, title: str) -> int:
    """How many words the title adds to the dish named: fewer means a closer match."""
    return len(_words(title) - _words(dish))


def checked(draft: DraftRecipe, ids_by_name: Mapping[str, str]) -> Recipe | None:
    lines: dict[str, RecipeIngredient] = {}
    for item in draft.ingredients:
        ingredient_id = ids_by_name.get(item.name.strip().lower())
        if ingredient_id is None or ingredient_id in lines:
            return None
        quantity = None
        if item.amount is not None:
            try:
                unit = Unit.parse(item.unit or "each")
            except UnknownUnitError:
                return None
            quantity = Quantity(amount=item.amount, unit=unit)
        lines[ingredient_id] = RecipeIngredient(
            ingredient_id=ingredient_id, quantity=quantity, essential=item.essential
        )
    return Recipe(
        id=f"rcp:ai_{uuid.uuid4().hex[:12]}",
        title=draft.title.strip(),
        servings=draft.servings,
        time_min=draft.time_min,
        ingredients=tuple(lines.values()),
        source=RecipeSource.GENERATED,
    )


def write_recipe(
    model: ModelClient, dish: str, ids_by_name: Mapping[str, str]
) -> tuple[Recipe, bool] | None:
    """The checked recipe and whether side dishes suit it."""
    try:
        draft = model.write_recipe(dish, sorted(ids_by_name))
    except ModelError:
        return None
    recipe = checked(draft, ids_by_name) if draft else None
    return (recipe, draft.takes_sides) if recipe else None
