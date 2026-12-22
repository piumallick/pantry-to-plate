"""Recipes, expressed in canonical ingredient ids."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from pantry_agent.core.domain.quantities import Quantity


class RecipeSource(StrEnum):
    CURATED = "curated"
    ADAPTED = "adapted"  # curated recipe changed by the model
    GENERATED = "generated"  # written by the model
    COLLECTION = "collection"  # from a licensed recipe collection, ingredients checked


class RecipeIngredient(BaseModel):
    model_config = ConfigDict(frozen=True)

    ingredient_id: str
    # None for "salt to taste" / "a few basil leaves".
    quantity: Quantity | None = None
    # False for garnishes and nice-to-haves: the dish works without them.
    essential: bool = True


class Recipe(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(pattern=r"^rcp:[a-z0-9_]+$")
    title: str
    servings: int = Field(gt=0)
    time_min: int = Field(gt=0)
    ingredients: tuple[RecipeIngredient, ...] = Field(min_length=1)
    source: RecipeSource = RecipeSource.CURATED
    # Who the recipe came from, when it is someone else's: name, licence and link.
    credit: str = ""
    # Sides are offered alongside a main dish, not suggested as dinner.
    is_side: bool = False
    # Where to fetch a picture: a path the web app serves, or the retailer's own URL.
    image: str | None = None
    # How to cook it. Empty when we only know the ingredients.
    steps: tuple[str, ...] = ()
    # False for breakfasts and desserts, which a dinner plan leaves out.
    dinner: bool = True
