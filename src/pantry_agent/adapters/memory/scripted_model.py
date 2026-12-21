"""A rule-based stand-in for the language model. It understands very little on purpose.

Handles messages like "I have 2 lb chicken thighs, some rice and garlic" and
"what can I cook in 30 minutes?". Replaced by a real model in step 8.
"""

from __future__ import annotations

import re

from pantry_agent.core.domain.ingredients import Allergen, Diet
from pantry_agent.core.explain import template
from pantry_agent.core.model import (
    DraftIngredient,
    DraftRecipe,
    ModelError,
    ParsedItem,
    ParsedMessage,
)


def _named_dish(text: str) -> str:
    """The dish in "I want to cook X" or "a recipe for X"; empty if none is named."""
    found = re.search(
        r"\b(?:cook|make|bake|recipe for)\b\s+(?:(?:a|an|some|the)\s+)?"
        r"(.+?)(?: in \d+| for \w+| tonight| today|[.?!,]|$)",
        text,
    )
    dish = found[1].strip() if found else ""
    vague = r"(in|with|for|tonight|today|dinner|lunch|me|it|now|under|something)\b"
    return "" if re.match(vague, dish) else dish


# It can't write recipes; these few are fixed answers so the flow can be tried.
_CANNED = {
    "pancakes": (
        30,
        "flour 1.5 cup,milk 1.25 cup,eggs 1 each,butter 3 tbsp,sugar 1 tbsp,"
        "baking powder 2 tsp,salt",
    ),
    "tomato omelette": (15, "eggs 6 each,tomato 2 each,onion 1 each,butter 1 tbsp,salt"),
    "garlic butter rice": (25, "rice 1.5 cup,garlic 4 each,butter 2 tbsp,salt"),
}


_ALLERGENS = {
    "milk": "milk", "dairy": "milk", "lactose": "milk", "egg": "egg", "eggs": "egg",
    "fish": "fish", "shellfish": "shellfish", "shrimp": "shellfish", "prawns": "shellfish",
    "tree nut": "tree_nut", "tree nuts": "tree_nut", "nut": "tree_nut peanut",
    "nuts": "tree_nut peanut", "peanut": "peanut", "peanuts": "peanut", "wheat": "wheat",
    "gluten": "wheat", "soy": "soy", "soya": "soy", "sesame": "sesame",
}  # fmt: skip
_WORD = "|".join(sorted(_ALLERGENS, key=len, reverse=True))
_WHO = r"(?:\b(?:and )?(?:i'm|i am|we're|we are|i have|we have|my \w+ is|my \w+ has)\s+)?"
_NOT = rf"{_WHO}(?:not|no longer)\s+(?:allergic to|intolerant to|vegan|vegetarian)[^,.;!?]*"
_ALLERGY = (
    rf"{_WHO}(?:allergic|intolerant) to\s+([^.;!?]+?)"
    r"(?=$|[.;!?]|,? (?:and )?(?:i|we|so|what|can|but|just|don't|only)\b)",
    rf"{_WHO}(?:an? )?\b({_WORD})[ -](?:allergy|intolerance|intolerant)\b",
)
_DIET = r"\b(?:i'm|i am|we're|we are)\s+(?:a )?(vegan|vegetarian)\b"
_PEOPLE = (
    r"\b(?:(?:i'm |we're )?cooking for|family of|there are)\s+(\d{1,2})\b(?!\s*min)"
    r"(?: people| of us)?"
)
_DONT_SAVE = (
    r"\b(?:(?:please )?(?:don't|do not) (?:save|remember)(?: (?:that|this|it))?"
    r"|(?:just|only)(?: for)? (?:today|tonight|now|once|this time)"
    r"|(?:for )?(?:today|tonight|this time) only)\b"
)


def _preferences(text: str) -> tuple[dict, str]:
    """What they said about themselves, and the message with that part taken out."""
    found: dict = {}
    avoid, unknown = set(), []

    def take(pattern: str, use) -> None:
        nonlocal text
        for match in re.finditer(pattern, text):
            use(match)
        text = re.sub(pattern, " ", text)

    def allergy(match) -> None:
        for part in re.split(r",|\band\b|\bor\b|&", match[1]):
            name = re.sub(r"^\s*(?:to |all |any )?", "", part).strip()
            name = re.sub(r"(?:\s+(?:too|also|as well|now|please|but))+$", "", name)
            if name in _ALLERGENS:
                avoid.update(Allergen(a) for a in _ALLERGENS[name].split())
            elif name:
                unknown.append(name[:40])

    take(_DONT_SAVE, lambda m: found.update(dont_save=True))
    take(_NOT, lambda m: found.update(removes_preference=True))
    for pattern in _ALLERGY:
        take(pattern, allergy)
    take(_DIET, lambda m: found.update(diet=Diet(m[1])))
    take(_PEOPLE, lambda m: found.update(household_size=int(m[1])) if 0 < int(m[1]) <= 12 else None)
    if avoid:
        found["avoid"] = tuple(sorted(avoid))
    if unknown:
        found["unknown_allergies"] = tuple(unknown[:10])
    return found, text


class ScriptedModel:
    def read_recipe(self, text, known_names):
        raise ModelError("importing needs a real model")

    def write_recipe(self, dish: str, known_names: list[str]) -> DraftRecipe | None:
        if dish not in _CANNED:
            return None
        minutes, listing = _CANNED[dish]
        lines = []
        for part in listing.split(","):
            found = re.fullmatch(r"(.+?)(?: ([\d.]+) (\w+))?", part)
            amount = float(found[2]) if found[2] else None
            lines.append(DraftIngredient(name=found[1], amount=amount, unit=found[3] or ""))
        return DraftRecipe(
            title=dish.capitalize(),
            servings=4,
            time_min=minutes,
            takes_sides=dish == "tomato omelette",
            ingredients=tuple(lines),
        )

    def identify(self, image: bytes, known_names: list[str]) -> list[str]:
        return ["chicken thighs", "garlic"]  # it can't see; fixed answer for local work

    def explain(self, facts: dict) -> str:
        return template(facts)

    def parse_message(self, text: str, known_names: list[str]) -> ParsedMessage:
        found, rest = _preferences(text.lower().replace("\u2019", "'"))
        return self._parse(rest, known_names).model_copy(update=found)

    def _parse(self, lowered: str, known_names: list[str]) -> ParsedMessage:
        time = re.search(r"(\d+)\s*min", lowered)
        max_time = int(time.group(1)) if time else None

        if re.search(r"\b(my pantry|saved (pantry|list))\b", lowered):
            return ParsedMessage(intent="saved")
        if re.search(r"\b(purchases|i bought|did i buy)\b", lowered):
            return ParsedMessage(intent="history")
        week = re.search(r"\bmeal plan\b|\bplan\b.*\b(week|dinners|meals)\b", lowered)
        if week:
            count = re.search(r"\b([1-7]) (?:dinners|meals|days)\b", lowered)
            meals = int(count[1]) if count else None
            return ParsedMessage(intent="week", meals=meals, max_time_min=max_time)
        listing = re.search(r"\b(?:i have|i've got|i got)\b(.*)", lowered)
        if listing:
            parts = re.split(r",|\band\b|[.;?!]", listing.group(1))
            items = tuple(i for p in parts if (i := self._item(p, known_names)))
            return ParsedMessage(intent="pantry", items=items, max_time_min=max_time)
        if re.search(r"\b(cook|recipe|recipes|dinner|make|bake)\b", lowered):
            wanted = re.search(r"something (.+?)(?: in \d+| for \w+|[.?!,]|$)", lowered)
            dish = "" if wanted else _named_dish(lowered)
            craving = wanted[1] if wanted else dish
            return ParsedMessage(
                intent="recipes", max_time_min=max_time, craving=craving, dish=dish[:80]
            )
        return ParsedMessage(intent="other")

    def _item(self, part: str, known_names: list[str]) -> ParsedItem | None:
        part = re.sub(r"^\s*(some|a|an|also|already)\b", "", part.strip()).strip()
        if not part:
            return None
        amount, unit = None, ""
        number = re.match(r"(\d+(?:\.\d+)?)\s*(lbs?|oz|cups?|kg|g)?\b\s*(?:of\s+)?(.*)", part)
        if number:
            amount, unit, part = float(number[1]), number[2] or "", number[3]
        # Longest known name first, so "garlic clove" wins over "garlic".
        for name in sorted(known_names, key=len, reverse=True):
            if re.search(rf"\b{re.escape(name)}(?:e?s)?\b", part):
                part = name
                break
        return ParsedItem(name=part.strip(), amount=amount, unit=unit) if part else None
