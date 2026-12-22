"""AI-written recipes wait here until a person approves or rejects them.

Approved ones join the catalog; a rejected dish is not written for anyone again.
Nothing about the customer who asked is stored.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from pantry_agent.core.domain.recipes import Recipe, RecipeSource


class Status(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Imported(BaseModel):
    """What a reviewer needs to check a pasted-in recipe."""

    model_config = ConfigDict(frozen=True)

    source_url: str = ""
    from_collection: str = ""  # the collection it was found in, when no one pasted it
    lines: tuple[str, ...] = ()  # the recipe's own ingredient wording
    warnings: tuple[str, ...] = ()


class ReviewItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str  # the dish asked for, normalized
    recipe: Recipe  # the first draft written for it
    takes_sides: bool = False
    status: Status = Status.PENDING
    times_asked: int = 1
    imported: Imported | None = None  # None: written by the model


class ReviewQueue(Protocol):
    def submit(
        self, key: str, recipe: Recipe, takes_sides: bool, imported: Imported | None = None
    ) -> Status:
        """Queue a draft, or count another request for one already there."""
        ...

    def items(self, status: Status) -> Sequence[ReviewItem]:
        """Most asked for first."""
        ...

    def decide(self, key: str, status: Status) -> bool:
        """False if nothing is queued under that key."""
        ...


class ReviewedRecipes:
    """The catalog plus whatever reviewers have approved."""

    def __init__(self, catalog, queue: ReviewQueue) -> None:
        self._catalog, self._queue = catalog, queue

    def _approved(self) -> dict[str, ReviewItem]:
        return {i.recipe.id: i for i in self._queue.items(Status.APPROVED)}

    def all(self) -> list[Recipe]:
        reviewed = [
            i.recipe.model_copy(update={"source": RecipeSource.CURATED})
            for i in self._approved().values()
        ]
        return [*self._catalog.all(), *reviewed]

    def get(self, recipe_id: str) -> Recipe:
        return next(r for r in self.all() if r.id == recipe_id)

    def sides(self, recipe_id: str) -> Sequence[Recipe]:
        if item := self._approved().get(recipe_id):  # no pairings of its own
            return [r for r in self._catalog.all() if r.is_side] if item.takes_sides else []
        return self._catalog.sides(recipe_id)
