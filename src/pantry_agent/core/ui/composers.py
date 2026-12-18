"""Build A2UI 1.0 messages for each pause in the conversation.

The model never writes UI: each screen is a fixed template filled with data.
Components say what to draw and point into the data model with {"@path": ...};
the renderer writes the user's ticks and choices back into that data model, and
a button sends the relevant part to us.

Headings and buttons come from the standard "basic" catalog; the six domain
components are ours (catalog.json).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

VERSION = "1.0"
CATALOG_PATH = Path(__file__).with_name("catalog.json")
CATALOG_ID = json.loads(CATALOG_PATH.read_text())["catalogId"]
BASIC_CATALOG_ID = "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json"


def _bind(path: str) -> dict:
    return {"@path": path}


def _text(component_id: str, text: str | dict) -> dict:
    return {"id": component_id, "component": "Text", "text": text, "@catalogId": BASIC_CATALOG_ID}


def _button(component_id: str, label: str, event: str, context: dict) -> list[dict]:
    button = {
        "id": component_id,
        "component": "Button",
        "child": f"{component_id}_label",
        "action": {"event": {"name": event, "context": context}},
        "@catalogId": BASIC_CATALOG_ID,
    }
    return [button, _text(f"{component_id}_label", label)]


def _message(surface_id: str, title: str, main: dict, buttons: list, data: dict) -> dict:
    note = [_text("why", _bind("/explanation"))] if data.get("explanation") else []
    body = [_text("title", title), *note, {"id": "main", **main}]
    button_ids = [group[0]["id"] for group in buttons]
    root = {
        "id": "root",
        "component": "Column",
        "children": [c["id"] for c in body] + button_ids,
        "@catalogId": BASIC_CATALOG_ID,
    }
    return {
        "version": VERSION,
        "createSurface": {
            "surfaceId": surface_id,
            "catalogId": CATALOG_ID,
            "components": [root, *body, *(c for group in buttons for c in group)],
            "dataModel": data,
        },
    }


def _pantry_confirm(screen: dict):
    data = {
        "items": [{"include": True, **row} for row in screen["items"]],
        "unknown": screen["unknown"],
        "mode": screen.get("mode", "add"),
    }
    main = {"component": "PantryConfirm", "items": _bind("/items"), "unknown": _bind("/unknown")}
    buttons = [_button("ok", "Looks right", "confirm_pantry", {"items": _bind("/items")})]
    titles = {
        "add": "Here's what I understood you have",
        "saved": "Your saved pantry. Untick anything that's gone.",
        "history": "Bought recently. Tick what you still have.",
    }
    return titles[data["mode"]], main, buttons, data


def _recipes(screen: dict):
    data = {"recipes": screen["recipes"], "selected": screen["recipes"][0]["id"]}
    main = {
        "component": "RecipeCardList",
        "recipes": _bind("/recipes"),
        "selected": _bind("/selected"),
    }
    buttons = [_button("ok", "Cook this", "pick_recipe", {"recipe_id": _bind("/selected")})]
    title, craving = "What would you like to cook?", screen.get("craving", "")
    if screen.get("missed"):
        title = f"I couldn't find “{craving}”. How about one of these?"
    elif any(r.get("source") == "generated" for r in screen["recipes"]):
        title = "That one isn't in our recipes, so AI wrote it. Check the ingredients."
    elif craving:
        title = f"Here's what fits “{craving}”"
    return title, main, buttons, data


def _sides(screen: dict):
    data = {"sides": screen["sides"], "selected": []}
    main = {"component": "SidesCarousel", "sides": _bind("/sides"), "selected": _bind("/selected")}
    buttons = [
        _button("ok", "Add to my plan", "choose_sides", {"side_ids": _bind("/selected")}),
        _button("skip", "No thanks", "skip_sides", {}),
    ]
    return "Something on the side?", main, buttons, data


def _item_check(screen: dict):
    data = {
        "items": [{**row, "have": False} for row in screen["items"]],
        "swaps": [{**row, "use": False} for row in screen["swaps"]],
    }
    main = {"component": "ItemCheck", "items": _bind("/items"), "swaps": _bind("/swaps")}
    context = {"items": _bind("/items"), "swaps": _bind("/swaps")}
    return "Quick check", main, [_button("ok", "Continue", "check_items", context)], data


def _plans(screen: dict):
    data = {
        "options": screen["options"],
        "selected": screen["options"][0]["id"],
        "explanation": screen.get("explanation", ""),
    }
    main = {
        "component": "PlanComparison",
        "options": _bind("/options"),
        "selected": _bind("/selected"),
    }
    buttons = [_button("ok", "Choose", "choose_plan", {"option_id": _bind("/selected")})]
    return "How do you want to get the rest?", main, buttons, data


def _cart(screen: dict):
    draft = screen["draft"]
    data = {
        "lines": draft["lines"],
        "total": screen["total"],
        "slots": screen["slots"],
        "slot_id": draft["slot_id"],
        "notice": screen["notice"],
    }
    main = {
        "component": "CartReview",
        "lines": _bind("/lines"),
        "total": _bind("/total"),
        "slots": _bind("/slots"),
        "selectedSlot": _bind("/slot_id"),
        "notice": _bind("/notice"),
    }
    # The token is written straight into the button, outside the data model.
    # The time on screen goes along, so a different pick can't order the old one.
    confirm = {"token": screen["confirmation_token"], "slot_id": _bind("/slot_id")}
    buttons = [
        _button("confirm", f"Place order, ${screen['total']}", "confirm_order", confirm),
        _button("slot", "Change time", "change_slot", {"slot_id": _bind("/slot_id")}),
        _button("cancel", "Cancel", "cancel_order", {}),
    ]
    return "Review your order", main, buttons, data


_SCREENS: dict[str, Callable] = {
    "PantryConfirm": _pantry_confirm,
    "RecipeCardList": _recipes,
    "SidesCarousel": _sides,
    "ItemCheck": _item_check,
    "PlanComparison": _plans,
    "CartReview": _cart,
}


def compose(screen: dict, surface_id: str) -> list[dict]:
    return [_message(surface_id, *_SCREENS[screen["surface"]](screen))]


def fallback_text(screen: dict) -> str:
    """For clients that can't draw A2UI, and for reading transcripts."""
    title, _, _, data = _SCREENS[screen["surface"]](screen)
    rows = []
    for key in ("items", "swaps", "recipes", "sides", "options", "lines"):
        for row in data.get(key, []):
            name = row.get("title") or row.get("name") or ", ".join(row.get("labels", []))
            if key == "options":
                name = f"{name}: {row['fulfillment']}, ${row['price']}"
            if key == "swaps":
                name = f"use your {row['use']} instead of {name}"
            rows.append(f"- {name}")
    if "total" in data:
        rows.append(f"Total ${data['total']}. {data['notice']}".strip())
    note = [data["explanation"]] if data.get("explanation") else []
    return "\n".join([title, *note, *rows])
