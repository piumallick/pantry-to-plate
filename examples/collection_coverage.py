"""How much of a recipe collection could we serve with the ingredients we know?

    python examples/collection_coverage.py wikibooks.json [--top 60]

Reads the Wikibooks Cookbook JSON (gossminn/wikibooks-cookbook on Hugging Face, CC BY-SA 4.0)
and counts, per recipe, how many ingredient lines name an ingredient on our list. This is a
word-matching estimate, no model is called, so the real importer (which has a model read each
line) can only do about as well or a little better. It prints what to add to the list first:
the unknown ingredients that appear in the most recipes.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter

from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.adapters.wikibooks import ingredient_lines

_QUANTITY = re.compile(r"[\d¼½¾⅓⅔⅛⅜⅝⅞/.\-–]+")
_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]")
_UNITS = set(
    "cup cups tablespoon tablespoons tbsp teaspoon teaspoons tsp ounce ounces oz pound pounds lb "
    "lbs gram grams g kg ml l liter litre litres liters pinch pinches dash clove cloves can cans "
    "slice slices piece pieces bunch stick sticks package packages large medium small whole "
    "fresh dried ground chopped minced sliced diced grated optional to taste of a an the some "
    "or and for as needed more about cut into finely roughly thinly peeled".split()
)
_FREE = {"water", "ice", "ice cubes", "boiling water", "cold water", "warm water", "hot water"}


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def known_names() -> dict[str, str]:
    ontology = sample_ports().catalog.ontology()
    return {n.lower(): i.id for i in ontology.values() for n in (i.name, *i.synonyms)}


def matches(line: str, names: dict[str, str]) -> str | None:
    """The ingredient id the line names, if any: its longest known name, as whole words."""
    text = " " + " ".join(words(_BRACKETS.sub(" ", line))) + " "
    best = None
    for name, ident in names.items():
        for form in (
            name,
            name + "s",
            name + "es",
            name[:-1] + "ies" if name.endswith("y") else name,
        ):
            if f" {form} " in text and (best is None or len(name) > len(best[0])):
                best = (name, ident)
    return best[1] if best else None


def head(line: str) -> str:
    """What the line is about, with amounts and units stripped, for counting what we lack."""
    first = re.split(r",|;| or | – | - ", _BRACKETS.sub(" ", line), maxsplit=1)[0]
    kept = [w for w in words(_QUANTITY.sub(" ", first)) if w not in _UNITS]
    return " ".join(
        kept[-2:]
    )  # "granulated sugar" -> itself; "2 cups all purpose flour" -> "purpose flour"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument("--top", type=int, default=60)
    args = parser.parse_args()
    names = known_names()
    with open(args.path, encoding="utf-8") as handle:
        recipes = [r["recipe_data"] for r in json.load(handle)]

    usable = fully = 0
    missing_per_recipe = Counter()
    lacking: Counter[str] = Counter()
    gaps: list[set[str]] = []  # per recipe: the unknown ingredients it needs
    for recipe in recipes:
        lines = [x for x in ingredient_lines(recipe) if " ".join(words(x)) not in _FREE]
        if not lines:
            continue
        usable += 1
        unknown = [x for x in lines if matches(x, names) is None and head(x) not in _FREE]
        missing_per_recipe[min(len(unknown), 5)] += 1
        fully += not unknown
        needed = {head(x) or x for x in unknown}
        lacking.update(needed)
        gaps.append(needed)

    print(f"{len(recipes)} recipes, {usable} with an ingredient list")
    print(f"all ingredients known: {fully} ({fully / usable:.1%})\n")
    print("recipes by number of unknown ingredient lines (5 = five or more):")
    for count in range(6):
        print(f"  {count}: {missing_per_recipe[count]}")
    print("\nrecipes fully covered if we add the N most common unknown ingredients:")
    ranked = [name for name, _ in lacking.most_common()]
    for added in (0, 25, 50, 100, 200, 400, 800):
        have = set(ranked[:added])
        covered = sum(1 for needed in gaps if needed <= have)
        print(f"  add {added:4d}: {covered:5d} of {usable} ({covered / usable:.1%})")
    print(f"\nunknown ingredients in the most recipes (top {args.top}):")
    for name, count in lacking.most_common(args.top):
        print(f"  {count:5d}  {name}")


if __name__ == "__main__":
    main()
