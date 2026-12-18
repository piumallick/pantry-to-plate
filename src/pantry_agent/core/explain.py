"""Explain the shopping options, and don't trust the explanation until it's checked."""

from __future__ import annotations

import json
import re
from collections.abc import Collection
from decimal import Decimal

from pantry_agent.core.model import ModelClient, ModelError

MAX_CHARS = 400


def facts_for(options: list[dict]) -> dict:
    """What the model may talk about. Differences are computed here, not by the model."""
    base = next((o for o in options if "recommended" in o["labels"]), options[0])
    rows = []
    for o in options:
        rows.append(
            {
                "labels": o["labels"],
                "fulfillment": o["fulfillment"],
                "stores": o["store_names"],
                "travel_min": o["travel_min"],
                "price": o["price"],
                "fee": o["fee"],
                "wait_hours": o["wait_hours"],
                "percent_chance_of_essentials": round(o["p_essentials"] * 100),
                "extra_travel_min_vs_recommended": o["travel_min"] - base["travel_min"],
                "extra_cost_vs_recommended": str(Decimal(o["price"]) - Decimal(base["price"])),
                "swaps_instead_of": [i["instead_of"] for i in o["items"] if i["instead_of"]],
                "not_included": o["skipped"],
            }
        )
    return {"options": rows}


def template(facts: dict) -> str:
    """Always correct, if dull. Used when the model's text fails the check."""
    rows = facts["options"]
    best = next((o for o in rows if "recommended" in o["labels"]), rows[0])
    where = " then ".join(best["stores"])
    how = {"in_store": "Go to", "pickup": "Pick up at", "delivery": "Delivery from"}
    return (
        f"{how[best['fulfillment']]} {where}: ${best['price']}, "
        f"about {best['travel_min']} min of travel."
    )


def _numbers(text: str) -> set[float]:
    return {float(n) for n in re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))}


def is_faithful(text: str, facts: dict, other_stores: Collection[str]) -> bool:
    """Every digit-written number is in the facts, and no other store is named.

    This catches invented figures and stores. It cannot catch a true number used
    wrongly, numbers spelled as words, or a store we've never heard of.
    """
    if not text or len(text) > MAX_CHARS:
        return False
    if not _numbers(text) <= _numbers(json.dumps(facts)):
        return False
    mentioned = {n for o in facts["options"] for n in o["stores"]}
    return not any(
        re.search(rf"\b{re.escape(name.split()[0])}\b", text, re.IGNORECASE)
        for name in other_stores
        if name not in mentioned
    )


def explain_options(model: ModelClient, options: list[dict], all_stores: Collection[str]) -> str:
    facts = facts_for(options)
    try:
        text = model.explain(facts)
    except ModelError:
        text = ""
    if not is_faithful(text, facts, all_stores):
        text = template(facts)
    # Added by code, so it can't be left out by a model.
    if any(o.get("travel_estimated") for o in options):
        text += " Travel times are estimated."
    return text
