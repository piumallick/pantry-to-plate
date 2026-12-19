"""What customers do, so the business can see what helps and where people give up.

Events carry the pseudonymous customer id and ids from our catalog. Never put
typed text, names or locations in one.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

NOT_FOUND = "item_not_found"


class Event(BaseModel):
    model_config = ConfigDict(frozen=True)

    at: datetime
    customer_ref: str
    name: str
    data: dict[str, Any] = Field(default_factory=dict)


class EventLog(Protocol):
    def record(self, customer_ref: str, name: str, data: dict[str, Any]) -> None: ...
    def events(self, name: str | None = None, since: datetime | None = None) -> list[Event]: ...
    def forget(self, customer_ref: str) -> None: ...
