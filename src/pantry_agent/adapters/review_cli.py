"""Review AI-written and pasted-in recipes.

    python -m pantry_agent.adapters.review_cli list
    python -m pantry_agent.adapters.review_cli approve "<key>"
    python -m pantry_agent.adapters.review_cli reject "<key>"

Uses the database when PANTRY_DB_CONNINFO is set, otherwise the local queue file
(run from the project folder). Who may review is whoever may write to that table:
there is deliberately no web endpoint for approving.
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Mapping
from pathlib import Path

from pantry_agent.adapters.memory.repos import MemoryCatalog
from pantry_agent.adapters.memory.review import FileReviewQueue
from pantry_agent.core.review import ReviewQueue, Status


def queue_file(env: Mapping[str, str]) -> Path:
    return Path(env.get("PANTRY_REVIEW_FILE") or ".review-queue.json")


def _queue(env: Mapping[str, str]) -> ReviewQueue:
    if not env.get("PANTRY_DB_CONNINFO"):
        return FileReviewQueue(queue_file(env))
    from pantry_agent.adapters.databricks import lakebase

    password = None
    if endpoint := env.get("PANTRY_LAKEBASE_ENDPOINT"):
        from pantry_agent.adapters.databricks.credentials import lakebase_password

        password = lakebase_password(endpoint)
    return lakebase.LakebaseReviewQueue(lakebase.make_pool(env["PANTRY_DB_CONNINFO"], password))


def run(argv: list[str], queue: ReviewQueue) -> int:
    parser = argparse.ArgumentParser(prog="review_cli")
    parser.add_argument("command", choices=["list", "approve", "reject"])
    parser.add_argument("key", nargs="?")
    args = parser.parse_args(argv)

    if args.command != "list":
        if not args.key:
            parser.error(f"{args.command} needs a key from the list")
        status = Status.APPROVED if args.command == "approve" else Status.REJECTED
        if not queue.decide(args.key, status):
            print(f"Nothing queued under {args.key!r}")
            return 1
        print(f"{status.value.capitalize()}: {args.key}")
        return 0

    ontology = MemoryCatalog().ontology()
    pending = queue.items(Status.PENDING)
    if not pending:
        print("Nothing waiting for review.")
    for item in pending:
        recipe = item.recipe
        allergens = sorted(
            {a for i in recipe.ingredients for a in ontology[i.ingredient_id].allergens}
        )
        print(f'\nkey "{item.key}" · asked {item.times_asked}x')
        print(
            f"  {recipe.title} · {recipe.time_min} min · serves {recipe.servings}"
            f" · sides {'yes' if item.takes_sides else 'no'}"
        )
        print(f"  allergens: {', '.join(allergens) or 'none listed'}")
        if pasted := item.imported:
            print(f"  pasted in; source: {pasted.source_url or 'not given'}")
            for warning in pasted.warnings:
                print(f"  WARNING: {warning}")
            print("  the recipe's own words: " + " | ".join(pasted.lines))
        for line in recipe.ingredients:
            amount = f"{line.quantity} " if line.quantity else ""
            print(f"    {amount}{ontology[line.ingredient_id].name}".replace(" each ", " "))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(run(sys.argv[1:], _queue(os.environ)))
