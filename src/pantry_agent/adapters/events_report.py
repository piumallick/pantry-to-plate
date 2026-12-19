"""What customers did: the funnel, popular recipes and items people couldn't find.

    python -m pantry_agent.adapters.events_report [--days 30]

Uses the database when PANTRY_DB_CONNINFO is set, otherwise the local events file
(run from the project folder). Shows totals only, never a single customer.
"""

from __future__ import annotations

import argparse
import os
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from pantry_agent.adapters.memory.events import FileEventLog
from pantry_agent.core.events import NOT_FOUND, Event, EventLog

FUNNEL = ("recipes_shown", "recipe_picked", "plan_shown", "plan_chosen", "cart_shown",
          "order_placed")  # fmt: skip


def events_file(env: Mapping[str, str]) -> Path:
    return Path(env.get("PANTRY_EVENTS_FILE") or ".events.jsonl")


def report(events: list[Event]) -> str:
    counts = Counter(e.name for e in events)
    lines = ["Funnel (times each step happened)"]
    lines += [f"  {name:<16}{counts[name]:>6}" for name in FUNNEL]
    others = sorted(set(counts) - set(FUNNEL))
    lines += ["Other"] + [f"  {name:<16}{counts[name]:>6}" for name in others]

    picked = Counter(e.data["recipe"] for e in events if e.name == "recipe_picked")
    lines += ["Most picked recipes"] + [f"  {n}x {r}" for r, n in picked.most_common(5)]
    how = Counter(e.data["fulfillment"] for e in events if e.name == "plan_chosen")
    lines += ["How people chose to shop"] + [f"  {n}x {f}" for f, n in how.most_common()]
    totals = [Decimal(e.data["total"]) for e in events if e.name == "order_placed"]
    lines.append(f"Order value: ${sum(totals, Decimal(0)):.2f} from {len(totals)} orders")
    missing = Counter((e.data["store_id"], e.data["sku"]) for e in events if e.name == NOT_FOUND)
    lines += ["Reported not on the shelf"]
    lines += [f"  {n}x {sku} at {store}" for (store, sku), n in missing.most_common(10)]
    return "\n".join(lines)


def _log(env: Mapping[str, str]) -> EventLog:
    if not env.get("PANTRY_DB_CONNINFO"):
        return FileEventLog(events_file(env))
    from pantry_agent.adapters.databricks import lakebase

    password = None
    if endpoint := env.get("PANTRY_LAKEBASE_ENDPOINT"):
        from pantry_agent.adapters.databricks.credentials import lakebase_password

        password = lakebase_password(endpoint)
    return lakebase.LakebaseEventLog(lakebase.make_pool(env["PANTRY_DB_CONNINFO"], password))


def main() -> None:
    parser = argparse.ArgumentParser(prog="events_report")
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args()
    since = datetime.now(UTC) - timedelta(days=args.days)
    print(report(_log(os.environ).events(since=since)))


if __name__ == "__main__":
    main()
