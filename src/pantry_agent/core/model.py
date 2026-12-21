"""The language model's jobs: read chat messages, and explain shopping options.

Everything it returns is treated as untrusted: names are resolved against the
ingredient list by code, explanations are checked, and nothing it says can place
an order.
"""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from pantry_agent.core.domain.ingredients import Allergen, Diet


class ParsedItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    amount: float | None = Field(default=None, gt=0)
    unit: str = ""


class ParsedMessage(BaseModel):
    model_config = ConfigDict(frozen=True)

    intent: Literal["pantry", "saved", "history", "recipes", "week", "other"]
    items: tuple[ParsedItem, ...] = ()
    max_time_min: int | None = None
    # How many dinners they want planned, for intent "week".
    meals: int | None = Field(default=None, ge=1, le=7)
    # Lasting things about them, only if they stated them about themselves.
    avoid: tuple[Allergen, ...] = ()
    diet: Diet | None = None
    household_size: int | None = Field(default=None, ge=1, le=12)
    unknown_allergies: tuple[str, ...] = Field(default=(), max_length=10)
    removes_preference: bool = False  # "I'm not allergic to eggs any more"
    dont_save: bool = False  # "just for today"
    # What they fancy, e.g. "something creamy"; empty if they didn't say.
    craving: str = Field(default="", max_length=200)
    # A particular dish they named ("pancakes"); empty for vague wishes.
    dish: str = Field(default="", max_length=80)


class DraftIngredient(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=40)
    amount: float | None = Field(default=None, gt=0, le=10000)
    unit: str = ""
    essential: bool = True


class DraftRecipe(BaseModel):
    """A recipe as the model wrote it. Not trusted until recipe_writer has checked it."""

    model_config = ConfigDict(frozen=True)

    title: str = Field(min_length=1, max_length=80)
    servings: int = Field(ge=1, le=12)
    time_min: int = Field(ge=1, le=600)
    takes_sides: bool = False  # a savory main, not a dessert, breakfast or drink
    ingredients: tuple[DraftIngredient, ...] = Field(min_length=1, max_length=25)


class ReadIngredient(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=80)
    amount: float | None = None
    unit: str = ""
    essential: bool = True
    line: str = ""  # the recipe's own words, for the reviewer


class ReadRecipe(BaseModel):
    """A recipe as the model read it from pasted text. Not trusted either."""

    model_config = ConfigDict(frozen=True)

    title: str = Field(min_length=1, max_length=200)
    servings: int = Field(ge=1, le=12)
    time_min: int = Field(ge=1, le=600)
    takes_sides: bool = False
    ingredients: tuple[ReadIngredient, ...] = Field(min_length=1, max_length=25)


class ModelError(RuntimeError):
    """The model couldn't be reached or gave something unusable."""


class ChatClient(Protocol):
    def complete(self, tier: str, system: str, user: str, image: bytes | None = None) -> str:
        """tier: "fast", "reasoning" or "vision". image: a JPEG."""
        ...


class ModelClient(Protocol):
    def parse_message(self, text: str, known_names: list[str]) -> ParsedMessage: ...
    def explain(self, facts: dict) -> str: ...
    def write_recipe(self, dish: str, known_names: list[str]) -> DraftRecipe | None:
        """A recipe for the dish, or None if it can't be made from the known ingredients."""
        ...

    def read_recipe(self, text: str, known_names: list[str]) -> ReadRecipe | None:
        """The recipe in pasted text, or None if there isn't one."""
        ...

    def identify(self, image: bytes, known_names: list[str]) -> list[str]:
        """Names of the food seen in a JPEG photo."""
        ...
