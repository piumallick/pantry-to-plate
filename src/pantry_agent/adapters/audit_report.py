"""List the audit trail: choices customers made, such as ignoring an allergy for a recipe.

    python -m pantry_agent.adapters.audit_report [--days 30] [--kind KIND] [--customer REF]

Uses the database when PANTRY_DB_CONNINFO is set, otherwise the local audit file (run
from the project folder). Customers are shown by the first characters of their
pseudonymous id. An id starting "erased:" belongs to someone who deleted their data.
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pantry_agent.adapters.memory.audit import FileAuditLog
from pantry_agent.core.audit import AuditEntry, AuditLog


def audit_file(env: Mapping[str, str]) -> Path:
    return Path(env.get("PANTRY_AUDIT_FILE") or ".audit.jsonl")


def report(entries: list[AuditEntry]) -> str:
    if not entries:
        return "No entries."
    lines = []
    for e in entries:
        who = e.customer_ref if e.customer_ref.startswith("erased:") else e.customer_ref[:10]
        when = e.at.astimezone(UTC).strftime("%Y-%m-%d %H:%M")
        lines.append(f"{when}  {who:<10}  {e.kind:<28} {json.dumps(e.data, sort_keys=True)}")
    return "\n".join(lines)


def _log(env: Mapping[str, str]) -> AuditLog:
    if not env.get("PANTRY_DB_CONNINFO"):
        return FileAuditLog(audit_file(env))
    from pantry_agent.adapters.databricks import lakebase

    password = None
    if endpoint := env.get("PANTRY_LAKEBASE_ENDPOINT"):
        from pantry_agent.adapters.databricks.credentials import lakebase_password

        password = lakebase_password(endpoint)
    return lakebase.LakebaseAuditLog(lakebase.make_pool(env["PANTRY_DB_CONNINFO"], password))


def main() -> None:
    parser = argparse.ArgumentParser(prog="audit_report")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--kind")
    parser.add_argument("--customer")
    args = parser.parse_args()
    since = datetime.now(UTC) - timedelta(days=args.days)
    found = _log(os.environ).entries(customer_ref=args.customer, kind=args.kind, since=since)
    print(report(found))


if __name__ == "__main__":
    main()
