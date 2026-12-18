"""What the user says (or we infer) they already have."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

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
