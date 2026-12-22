"""Audit logs for tests and local development."""

from __future__ import annotations

import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from pantry_agent.core.audit import KINDS, RETENTION, AuditEntry


class MemoryAuditLog:
    def __init__(self) -> None:
        self._entries: list[AuditEntry] = []
        self._mutex = threading.RLock()

    def _load(self) -> list[AuditEntry]:
        return list(self._entries)

    def _replace(self, entries: list[AuditEntry]) -> None:
        self._entries = entries

    def _append(self, entry: AuditEntry) -> None:
        self._entries.append(entry)

    def record(self, customer_ref: str, kind: str, data: dict[str, Any]) -> None:
        if kind not in KINDS:
            raise ValueError(f"unknown audit entry: {kind}")
        entry = AuditEntry(at=datetime.now(UTC), customer_ref=customer_ref, kind=kind, data=data)
        with self._mutex:
            self._append(entry)

    def entries(
        self,
        customer_ref: str | None = None,
        kind: str | None = None,
        since: datetime | None = None,
    ) -> list[AuditEntry]:
        with self._mutex:
            found = self._load()
        return [
            e
            for e in found
            if (customer_ref is None or e.customer_ref == customer_ref)
            and (kind is None or e.kind == kind)
            and (since is None or e.at >= since)
        ]

    def unlink(self, customer_ref: str) -> None:
        anonymous = f"erased:{uuid4().hex}"  # one id per erasure, never the real one again
        with self._mutex:
            self._replace(
                [
                    e.model_copy(update={"customer_ref": anonymous})
                    if e.customer_ref == customer_ref
                    else e
                    for e in self._load()
                ]
            )

    def purge(self) -> int:
        cutoff = datetime.now(UTC) - RETENTION
        with self._mutex:
            before = self._load()
            kept = [e for e in before if e.at >= cutoff]
            if len(kept) != len(before):
                self._replace(kept)
        return len(before) - len(kept)


class FileAuditLog(MemoryAuditLog):
    """One JSON object per line, so the report command can read a running server's log."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = path

    def _load(self) -> list[AuditEntry]:
        if not self._path.exists():
            return []
        return [
            AuditEntry.model_validate_json(line) for line in self._path.read_text().splitlines()
        ]

    def _replace(self, entries: list[AuditEntry]) -> None:
        temp = self._path.with_name(self._path.name + ".tmp")
        temp.write_text("".join(e.model_dump_json() + "\n" for e in entries))
        os.replace(temp, self._path)

    def _append(self, entry: AuditEntry) -> None:
        with self._path.open("a") as file:
            file.write(entry.model_dump_json() + "\n")
