"""Pretend order system: remembers orders, and ignores repeats of the same key."""

from __future__ import annotations

from decimal import Decimal

from pantry_agent.core.orders import OrderDraft, Slot

_SLOTS = {
    "pickup": [("p1", "Today, in about 1 hour", "0"), ("p2", "Tomorrow morning", "0")],
    "delivery": [("d1", "Today, in about 3 hours", "5.99"), ("d2", "Tomorrow morning", "3.99")],
}


class MemoryOrderGateway:
    def __init__(self) -> None:
        self.orders: dict[str, OrderDraft] = {}
        self._ids: dict[str, str] = {}

    def slots(self, fulfillment: str, store_id: str) -> list[Slot]:
        return [Slot(id=i, label=text, fee=Decimal(fee)) for i, text, fee in _SLOTS[fulfillment]]

    def place(self, draft: OrderDraft, idempotency_key: str) -> str:
        if idempotency_key not in self._ids:
            order_id = f"ORD-{len(self._ids) + 1:04d}"
            self._ids[idempotency_key] = order_id
            self.orders[order_id] = draft
        return self._ids[idempotency_key]
