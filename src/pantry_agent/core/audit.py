"""A record of choices the customer made that matter if someone later asks "who decided?".

Different from the event log, which counts what people do for the business and is erased
with the customer. This one is kept for a year after "Delete my data", with the link to the
person cut (see `unlink`), so a deleted account can't erase the proof of a risky choice.

Entries hold ids from our catalog, allergen names and dish titles (an AI-written dish has
no catalog id that means anything later), never typed text, names or locations.
Nothing edits or removes an entry except `unlink` and the one-year purge.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

RETENTION = timedelta(days=365)

# The kinds of entry. Anything else is refused, so a typo can't make a silent gap.
OVERRIDE_CONFIRMED = "allergy_ignored_for_recipe"
OVERRIDE_DECLINED = "allergy_override_declined"
ADAPTED_PICKED = "adapted_recipe_picked"
SWAP_ACCEPTED = "pantry_swap_accepted"
ALLERGIES_CHANGED = "allergies_changed"
ORDER_CONFIRMED = "order_confirmed"
KINDS = frozenset(
    {
        OVERRIDE_CONFIRMED,
        OVERRIDE_DECLINED,
        ADAPTED_PICKED,
        SWAP_ACCEPTED,
        ALLERGIES_CHANGED,
        ORDER_CONFIRMED,
    }
)


class AuditEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    at: datetime
    customer_ref: str
    kind: str
    data: dict[str, Any] = Field(default_factory=dict)


class AuditLog(Protocol):
    def record(self, customer_ref: str, kind: str, data: dict[str, Any]) -> None:
        """Raises if the entry could not be saved."""
        ...

    def entries(
        self,
        customer_ref: str | None = None,
        kind: str | None = None,
        since: datetime | None = None,
    ) -> list[AuditEntry]: ...

    def unlink(self, customer_ref: str) -> None:
        """Cut the link to this person: their entries stay, under an anonymous id."""
        ...

    def purge(self) -> int:
        """Remove entries older than RETENTION. Returns how many."""
        ...
