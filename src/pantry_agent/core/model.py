"""The language model's jobs: read chat messages, and explain shopping options.

Everything it returns is treated as untrusted: names are resolved against the
ingredient list by code, explanations are checked, and nothing it says can place
an order.
"""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class ParsedItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    amount: float | None = Field(default=None, gt=0)
    unit: str = ""


class ParsedMessage(BaseModel):
    model_config = ConfigDict(frozen=True)

    intent: Literal["pantry", "saved", "history", "recipes", "other"]
    items: tuple[ParsedItem, ...] = ()
    max_time_min: int | None = None
    # What they fancy, e.g. "something creamy"; empty if they didn't say.
    craving: str = Field(default="", max_length=200)


class ModelError(RuntimeError):
    """The model couldn't be reached or gave something unusable."""


class ChatClient(Protocol):
    def complete(self, tier: str, system: str, user: str, image: bytes | None = None) -> str:
        """tier: "fast", "reasoning" or "vision". image: a JPEG."""
        ...


class ModelClient(Protocol):
    def parse_message(self, text: str, known_names: list[str]) -> ParsedMessage: ...
    def explain(self, facts: dict) -> str: ...
    def identify(self, image: bytes, known_names: list[str]) -> list[str]:
        """Names of the food seen in a JPEG photo."""
        ...
