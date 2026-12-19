"""What the user says (or we infer) they already have."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from pantry_agent.core.domain.ontology import Ontology
from pantry_agent.core.domain.quantities import Quantity


class PantrySource(StrEnum):
    CHAT = "chat"
    PHOTO = "photo"
    LOYALTY = "loyalty"  # inferred from past purchases, so least certain
    MANUAL = "manual"  # the saved pantry list the user edits


class PantryItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    ingredient_id: str
    # None means "I have some" with no amount ("there's rice in the cupboard").
    quantity: Quantity | None = None
    source: PantrySource
    # How sure we are the user really has this. 1.0 when the user told us.
    confidence: float = Field(default=1.0, ge=0, le=1)
    added_on: date | None = None  # when it came home, as far as we know


USE_SOON_DAYS = 3


def use_soon(pantry: Sequence[PantryItem], ontology: Ontology, today: date) -> set[str]:
    """Ids of things at home with only a few days left. Long-expired ones are left out."""
    found = set()
    for item in pantry:
        known = ontology.get(item.ingredient_id)
        if not (known and known.shelf_life_days and item.added_on):
            continue
        left = known.shelf_life_days - (today - item.added_on).days
        if 0 <= left <= USE_SOON_DAYS:
            found.add(item.ingredient_id)
    return found
