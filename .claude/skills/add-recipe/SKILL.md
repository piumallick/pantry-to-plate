---
name: add-recipe
description: Add a sample recipe, side dish or ingredient to Pantry to Plate, with its allergen data, cooking steps, photo and photo credit. Use when asked to add recipes, dishes, pantry items or ingredients.
---

# Add a recipe

Data lives in `src/pantry_agent/adapters/memory/`.

## 1. Ingredients (`sample_metro.py`), only for ones that don't exist yet

- `INGREDIENTS`: `_ing(key, name, ...)` with synonyms. Add `grams_per_each` and
  `density_g_per_ml` where needed to convert between the units used by recipes and products.
- **Allergens**: check each of milk, egg, fish, shellfish, tree nut, peanut, wheat, soy and
  sesame, including hidden ones (soy sauce has wheat). Missing one shows unsafe food as
  safe. If unsure, ask the user; don't guess.
- **Diet**: meat, poultry, fish and seafood go in `_MEAT`; dairy, eggs, honey and other
  animal products in `_ANIMAL`.
- `_SHELF_LIFE`: days, for perishables.
- `_PRODUCTS`: at least one product, so it can be bought. Prices are made up.
- Optional: `_OWN_BRAND`, `DEALS`, `SUBSTITUTIONS`, `NOT_CARRIED`, `AVAILABILITY`.

## 2. Recipe (`sample_metro.py`)

- `RECIPES`: `_recipe(key, title, minutes, (ingredient, quantity, essential), ...)`,
  written for 4 servings. `side=True` for sides; `dinner=False` for breakfasts and desserts.
- `PAIRINGS`: give a main dish its sides where some fit.

## 3. Steps (`sample_steps.py`)

Add `STEPS["rcp:<key>"]`, written for 4 servings, using only the listed ingredients and
water. For meat and seafood, say how to tell it's cooked through.

## 4. Photo

- `web/images/<key>.jpg`, 800x500.
- Use only public domain, CC0, CC BY or CC BY-SA photos (for example from Wikimedia
  Commons). No "NC" or "ND" licences. Space out requests; Wikimedia rate-limits.
- Look at the image before using it. If it differs from the recipe, say so in the credit,
  and never show an allergen or meat the recipe doesn't have without saying so.
- Add an entry to `web/credits.html`: image, title, photographer, licence and source link.
- No suitable photo: pass `photo=False`.

## 5. Check

    .venv/bin/python -m pytest
    .venv/bin/ruff check .

Tell the user which allergens you assigned, so they can check them.
