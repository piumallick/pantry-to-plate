"""Placing an order: the one action with real-world consequences.

The rule: an order goes through only with a confirmation token that our back end
issued for exactly that draft and that customer. The token travels to the screen
and comes back when the user presses Confirm. The model never sees it, so neither
a confused model nor injected text can place an order.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

DRAFT_LIFETIME = timedelta(minutes=10)


class Slot(BaseModel):
    """A pickup or delivery time window from the order system."""

    model_config = ConfigDict(frozen=True)

    id: str
    label: str
    fee: Decimal = Field(ge=0)


class OrderLine(BaseModel):
    model_config = ConfigDict(frozen=True)

    sku: str
    name: str
    packs: int = Field(gt=0)
    unit_price: Decimal


class OrderDraft(BaseModel):
    model_config = ConfigDict(frozen=True)

    customer_ref: str
    fulfillment: str
    store_id: str
    lines: tuple[OrderLine, ...]
    slot_id: str
    slot_label: str
    fee: Decimal
    draft_id: str = Field(default_factory=lambda: uuid4().hex)
    expires_at: datetime = Field(default_factory=lambda: datetime.now(UTC) + DRAFT_LIFETIME)

    @property
    def total(self) -> Decimal:
        return self.fee + sum((x.unit_price * x.packs for x in self.lines), Decimal("0"))

    def digest(self) -> str:
        """Changes if anything in the draft changes."""
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


class OrderGateway(Protocol):
    def slots(self, fulfillment: str, store_id: str) -> Sequence[Slot]:
        """Open slots, earliest first."""
        ...

    def place(self, draft: OrderDraft, idempotency_key: str) -> str:
        """Returns an order id. Repeating a key must not create a second order."""
        ...


class ConfirmationError(ValueError):
    pass


class UsedTokens(Protocol):
    def claim(self, token_hash: str) -> bool:
        """Record the token as used. False if it already was. Must be atomic."""
        ...


class _InMemoryUsedTokens:
    """Enough for one process (tests, demos). Use a database with more servers."""

    def __init__(self) -> None:
        self._seen: set[str] = set()

    def claim(self, token_hash: str) -> bool:
        if token_hash in self._seen:
            return False
        self._seen.add(token_hash)
        return True


class Confirmations:
    """Issues and checks tokens. The secret comes from a vault in production."""

    def __init__(self, secret: bytes, used: UsedTokens | None = None) -> None:
        self._secret = secret  # must be the same on every server
        self._used = used or _InMemoryUsedTokens()

    def token_for(self, draft: OrderDraft) -> str:
        message = f"{draft.customer_ref}|{draft.digest()}".encode()
        return hmac.new(self._secret, message, hashlib.sha256).hexdigest()

    def redeem(self, draft: OrderDraft, token: str) -> None:
        """Raise unless `token` is valid for this draft and unused."""
        if not hmac.compare_digest(self.token_for(draft).encode(), str(token).encode()):
            raise ConfirmationError("confirmation does not match this order")
        if datetime.now(UTC) > draft.expires_at:
            raise ConfirmationError("this order draft has expired")
        if not self._used.claim(hashlib.sha256(token.encode()).hexdigest()):
            raise ConfirmationError("this confirmation was already used")
