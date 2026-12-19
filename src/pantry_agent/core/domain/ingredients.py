"""Canonical ingredients: the hub every other mapping connects to.

    free text / recipe line  ->  Ingredient (canonical)  ->  store SKUs (many)

An Ingredient is a kitchen concept ("yellow onion"), not a product ("Brand X
3 lb bag of yellow onions"). Recipes and pantries reference ingredients by id;
SKU mapping happens later, per store.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from pantry_agent.core.domain.quantities import (
    MeasurementSystem,
    Quantity,
    Unit,
    convert,
)


class Allergen(StrEnum):
    """The nine major US food allergens (FDA). Used for hard, non-LLM filtering."""

    MILK = "milk"
    EGG = "egg"
    FISH = "fish"
    SHELLFISH = "shellfish"
    TREE_NUT = "tree_nut"
    PEANUT = "peanut"
    WHEAT = "wheat"
    SOY = "soy"
    SESAME = "sesame"


class Diet(StrEnum):
    ANY = "any"
    VEGETARIAN = "vegetarian"
    VEGAN = "vegan"


class Ingredient(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(pattern=r"^ing:[a-z0-9_]+$", examples=["ing:onion_yellow"])
    name: str
    synonyms: tuple[str, ...] = ()
    # Hierarchy: "ing:onion_yellow" -> parent "ing:onion". Lets a recipe that
    # asks for "onion" be satisfied by a yellow onion in the pantry.
    parent_id: str | None = None
    allergens: frozenset[Allergen] = frozenset()
    # Staples (salt, pepper, oil, water) are assumed to be on hand unless the
    # user says otherwise, so they never trigger a shopping trip by themselves.
    is_staple: bool = False
    # "meat" (including fish), "animal" (dairy, eggs, honey) or "" for plants.
    origin: str = ""
    # How long it usually keeps once home; None for things that keep for ages.
    shelf_life_days: int | None = Field(default=None, gt=0)
    # Facts needed for cross-dimension conversion (see quantities.convert).
    density_g_per_ml: float | None = Field(default=None, gt=0)
    grams_per_each: float | None = Field(default=None, gt=0)

    def fits(self, diet: Diet) -> bool:
        banned = {Diet.VEGETARIAN: {"meat"}, Diet.VEGAN: {"meat", "animal"}}.get(diet, set())
        return self.origin not in banned

    def convert(
        self, quantity: Quantity, to: Unit, to_system: MeasurementSystem | None = None
    ) -> Quantity:
        """Convert using this ingredient's density and piece weight."""
        return convert(
            quantity,
            to,
            density_g_per_ml=self.density_g_per_ml,
            grams_per_each=self.grams_per_each,
            to_system=to_system,
        )
