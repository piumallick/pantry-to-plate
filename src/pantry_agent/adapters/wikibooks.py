"""Turns the Wikibooks Cookbook dump into rows for the recipe collection table.

    python -m pantry_agent.adapters.wikibooks recipes_parsed.mini.json collection.jsonl

The dump is gossminn/wikibooks-cookbook on Hugging Face; its card says CC BY-SA 4.0, as is
Wikibooks itself. Load the output as the table that deploy/databricks/collection_index.py
reads. Only the title, servings, time and ingredient lines are kept, not the method. The licence is
share-alike, so check what it asks of you before showing these recipes to customers.
"""

from __future__ import annotations

import json
import sys

SOURCE = "Wikibooks Cookbook"
LICENSE = "CC BY-SA 4.0"


def ingredient_lines(recipe: dict) -> list[str]:
    return [
        row["text"].strip()
        for row in recipe.get("text_lines") or ()
        if (row.get("section") or "").lower().startswith("ingredient")
        and row.get("line_type") in ("ul", "li")
        and row.get("text", "").strip()
    ]


def _facts(recipe: dict) -> list[str]:
    """Servings and time from the page's infobox, so the model needn't guess them."""
    box = recipe.get("infobox") or {}
    return [
        f"{label}: {box[key]}"
        for key, label in (("servings", "Servings"), ("time", "Time"))
        if box.get(key)
    ]


def collection_rows(recipes: list[dict]) -> list[dict]:
    """One row per recipe that has a title, a link and at least one ingredient line."""
    rows = []
    for number, item in enumerate(recipes):
        recipe = item["recipe_data"]
        lines = ingredient_lines(recipe)
        title, url = (recipe.get("title") or "").strip(), recipe.get("url") or ""
        if not (lines and title and url):
            continue
        rows.append(
            {
                "recipe_id": f"wikibooks:{number}",
                "title": title,
                "text": "\n".join([title, *_facts(recipe), "Ingredients:", *lines]),
                "source": SOURCE,
                "license": LICENSE,
                "url": url,
            }
        )
    return rows


def main(argv: list[str]) -> None:
    if len(argv) != 2:
        sys.exit("usage: python -m pantry_agent.adapters.wikibooks recipes.json out.jsonl")
    with open(argv[0], encoding="utf-8") as handle:
        rows = collection_rows(json.load(handle))
    with open(argv[1], "w", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"wrote {len(rows)} recipes to {argv[1]}")


if __name__ == "__main__":
    main(sys.argv[1:])
