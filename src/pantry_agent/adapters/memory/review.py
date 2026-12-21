"""Review queues for tests and local development."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from pantry_agent.core.domain.recipes import Recipe
from pantry_agent.core.review import Imported, ReviewItem, Status


class MemoryReviewQueue:
    def __init__(self) -> None:
        self._items: dict[str, ReviewItem] = {}
        self._mutex = threading.RLock()

    def _load(self) -> dict[str, ReviewItem]:
        return self._items

    def _save(self, items: dict[str, ReviewItem]) -> None:
        self._items = items

    def submit(
        self, key: str, recipe: Recipe, takes_sides: bool, imported: Imported | None = None
    ) -> Status:
        with self._mutex:
            items = self._load()
            if held := items.get(key):
                items[key] = held.model_copy(update={"times_asked": held.times_asked + 1})
            else:
                items[key] = ReviewItem(
                    key=key, recipe=recipe, takes_sides=takes_sides, imported=imported
                )
            self._save(items)
            return items[key].status

    def items(self, status: Status) -> list[ReviewItem]:
        with self._mutex:
            found = [i for i in self._load().values() if i.status is status]
        return sorted(found, key=lambda i: -i.times_asked)

    def decide(self, key: str, status: Status) -> bool:
        with self._mutex:
            items = self._load()
            if key not in items:
                return False
            items[key] = items[key].model_copy(update={"status": status})
            self._save(items)
            return True


class FileReviewQueue(MemoryReviewQueue):
    """A JSON file, so the local server and the review command see the same queue.

    For one developer: two processes writing at the same instant could lose one change.
    """

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = path

    def _load(self) -> dict[str, ReviewItem]:
        if not self._path.exists():
            return {}
        rows = json.loads(self._path.read_text())
        return {row["key"]: ReviewItem.model_validate(row) for row in rows}

    def _save(self, items: dict[str, ReviewItem]) -> None:
        temp = self._path.with_name(self._path.name + ".tmp")
        temp.write_text(json.dumps([i.model_dump(mode="json") for i in items.values()], indent=1))
        os.replace(temp, self._path)
