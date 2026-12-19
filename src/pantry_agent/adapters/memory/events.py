"""Event logs for tests and local development."""

from __future__ import annotations

import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pantry_agent.core.events import Event


class MemoryEventLog:
    def __init__(self) -> None:
        self._events: list[Event] = []
        self._mutex = threading.RLock()

    def _load(self) -> list[Event]:
        return list(self._events)

    def _replace(self, events: list[Event]) -> None:
        self._events = events

    def _append(self, event: Event) -> None:
        self._events.append(event)

    def record(self, customer_ref: str, name: str, data: dict[str, Any]) -> None:
        event = Event(at=datetime.now(UTC), customer_ref=customer_ref, name=name, data=data)
        with self._mutex:
            self._append(event)

    def events(self, name: str | None = None, since: datetime | None = None) -> list[Event]:
        with self._mutex:
            found = self._load()
        return [
            e
            for e in found
            if (name is None or e.name == name) and (since is None or e.at >= since)
        ]

    def forget(self, customer_ref: str) -> None:
        with self._mutex:
            self._replace([e for e in self._load() if e.customer_ref != customer_ref])


class FileEventLog(MemoryEventLog):
    """One JSON object per line, so the report command can read a running server's events."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = path

    def _load(self) -> list[Event]:
        if not self._path.exists():
            return []
        return [Event.model_validate_json(line) for line in self._path.read_text().splitlines()]

    def _replace(self, events: list[Event]) -> None:
        temp = self._path.with_name(self._path.name + ".tmp")
        temp.write_text("".join(e.model_dump_json() + "\n" for e in events))
        os.replace(temp, self._path)

    def _append(self, event: Event) -> None:
        with self._path.open("a") as file:
            file.write(event.model_dump_json() + "\n")
