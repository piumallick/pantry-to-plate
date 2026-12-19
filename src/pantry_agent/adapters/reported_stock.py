"""Lower the chance an item is on the shelf when shoppers say they couldn't find it."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from pantry_agent.core.events import NOT_FOUND, EventLog
from pantry_agent.core.ports import AvailabilityEstimate, AvailabilityProvider, Channel

# How long a report counts, how much each shopper's report cuts the chance, and the floor.
FRESH_FOR = timedelta(hours=24)
PER_REPORT = 0.7
FLOOR = 0.2


class ReportedAvailability:
    def __init__(self, inner: AvailabilityProvider, events: EventLog) -> None:
        self._inner, self._events = inner, events

    def availability(
        self, store_ids: Collection[str], skus: Collection[str], channel: Channel
    ) -> list[AvailabilityEstimate]:
        reporters = defaultdict(set)  # one shopper counts once however often they press
        for event in self._events.events(NOT_FOUND, since=datetime.now(UTC) - FRESH_FOR):
            reporters[event.data.get("store_id"), event.data.get("sku")].add(event.customer_ref)
        estimates = []
        for found in self._inner.availability(store_ids, skus, channel):
            if count := len(reporters.get((found.store_id, found.sku), ())):
                lowered = max(found.p_available * PER_REPORT**count, FLOOR)
                found = replace(
                    found, p_available=min(found.p_available, lowered), basis="reported"
                )
            estimates.append(found)
        return estimates
