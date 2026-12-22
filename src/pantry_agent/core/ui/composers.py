"""Build A2UI 1.0 messages for each pause in the conversation.

The model never writes UI: each screen is a fixed template filled with data.
Screens use only components from the standard "basic" catalog, so any A2UI 1.0
renderer can draw them. Lists are templates over the data model, ticks and
choices are written back into it, and a button sends the relevant part to us.

Our own catalog (catalog.json) adds one function. It is used only for renderers
that say they have it; the server enforces the same rule either way.

A screen that stays up is updated in place; see `transition`.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection
from decimal import Decimal
from pathlib import Path

from pantry_agent.core.ui.maps import MapDrawer, miles, nearest_first, schematic

VERSION = "1.0"
CATALOG_PATH = Path(__file__).with_name("catalog.json")
CATALOG_ID = json.loads(CATALOG_PATH.read_text())["catalogId"]
BASIC_CATALOG_ID = "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json"
ALL_CATALOGS = (BASIC_CATALOG_ID, CATALOG_ID)

PLACEHOLDER_IMAGE = "images/placeholder.svg"
UNITS = {
    "each": "items", "g": "g", "kg": "kg", "oz": "oz", "lb": "lb", "ml": "ml",
    "l": "litres", "tsp": "tsp", "tbsp": "tbsp", "fl_oz": "fl oz", "cup": "cups",
}  # fmt: skip
LABELS = {
    "recommended": "Recommended", "fastest": "Fastest", "cheapest": "Cheapest",
    "fewest_stops": "Fewest stops", "pickup": "Pickup", "delivery": "Delivery",
}  # fmt: skip
_AMOUNT_PATTERN = r"^([0-9]+(\.[0-9]*)?)?$"


def _bind(path: str) -> dict:
    """A leading slash reads from the top; without one, from the current list item."""
    return {"@path": path}


def _each(template: str, path: str) -> dict:
    return {"componentId": template, "path": path}


def _call(name: str, catalog: str | None = None, **args: object) -> dict:
    call = {"@call": name, "args": args}
    return call | {"catalogId": catalog} if catalog else call


def _check(condition: dict, message: str) -> dict:
    return {"condition": condition, "message": message}


def _c(component_id: str, component: str, **properties: object) -> dict:
    return {"id": component_id, "component": component, **properties}


def _text(component_id: str, text: str | dict, **properties: object) -> dict:
    return _c(component_id, "Text", text=text, **properties)


def _button(
    component_id: str,
    label: str | dict,
    event: str,
    context: dict,
    variant: str = "primary",
    checks: list[dict] | None = None,
) -> list[dict]:
    button = _c(
        component_id,
        "Button",
        child=f"{component_id}_label",
        variant=variant,
        action={"event": {"name": event, "context": context}},
    )
    if checks:
        button["@checks"] = checks
    return [button, _text(f"{component_id}_label", label)]


def _money(value: object) -> str:
    return f"${Decimal(str(value)):.2f}"


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _pantry_confirm(screen: dict, custom: bool):
    data = {
        "items": [
            {
                "ingredient_id": row["ingredient_id"],
                "name": row["name"],
                "label": row["name"][:1].upper() + row["name"][1:],
                "note": row.get("note") or "",
                "include": row.get("include", True),
                "amount": "" if row.get("amount") is None else f"{row['amount']:g}",
                "unit": [row.get("unit") or "each"],
            }
            for row in screen["items"]
        ],
        "unknown": screen["unknown"],
        "unknown_text": (
            f"I didn't recognise: {', '.join(screen['unknown'])}" if screen["unknown"] else ""
        ),
        "mode": screen.get("mode", "add"),
    }
    number = _call("regex", value=_bind("amount"), pattern=_AMOUNT_PATTERN)
    body = [
        _c("pantry", "List", children=_each("pantryRow", "/items")),
        _c("pantryRow", "Card", child="pantryFields"),
        _c("pantryFields", "Row", children=["keep", "keepNote", "amount", "unit"], align="center"),
        _c("keep", "CheckBox", label=_bind("label"), value=_bind("include")),
        _text("keepNote", _bind("note"), variant="caption"),
        _c(
            "amount",
            "TextField",
            label="Amount",
            value=_bind("amount"),
            variant="number",
            **{"@checks": [_check(number, "Use a number")]},
        ),
        _c(
            "unit",
            "ChoicePicker",
            label="Unit",
            variant="mutuallyExclusive",
            displayStyle="chips",  # compact; plain radios make a very tall row
            options=[{"label": label, "value": value} for value, label in UNITS.items()],
            value=_bind("unit"),
        ),
        _text("unknown", _bind("/unknown_text"), variant="caption"),
    ]
    buttons = [_button("ok", "Looks right", "confirm_pantry", {"items": _bind("/items")})]
    titles = {
        "add": "Here's what I understood you have",
        "saved": "Your saved pantry. Untick anything that's gone.",
        "history": "Bought recently. Tick what you still have.",
    }
    return titles[data["mode"]], body, ["pantry", "unknown"], buttons, data


def _image(component_id: str) -> dict:
    return _c(
        component_id,
        "Image",
        url=_bind("image"),
        description=_bind("title"),
        fit="cover",
        variant="mediumFeature",
    )


def _method(steps: list[str], servings: int | None = None, cooking_for: int | None = None):
    if not steps:
        return [{"text": "No method yet: only the ingredients were written."}]
    numbered = [{"text": f"{n}. {step}"} for n, step in enumerate(steps, 1)]
    note = f"Written for {servings or 4} servings."
    if cooking_for and servings and cooking_for != servings:
        note += f" You cook for {cooking_for}: the shopping list is scaled, so adjust amounts here."
    return [*numbered, {"text": note}]


def _serves(row: dict) -> str:
    text = f"{row['time_min']} min"
    if row.get("servings"):
        text += f" · serves {row['servings']}"
    if row.get("cooking_for") and row["cooking_for"] != row.get("servings"):
        text += f" · shopping scaled to {row['cooking_for']}"
    return text


def _status(row: dict) -> str:
    text = f"{row['to_buy']} to buy" if row["to_buy"] else "You have everything"
    if soon := row.get("use_first"):
        text += f" · uses your {', '.join(soon)} before it spoils"
    return text


_BADGES = {
    "generated": "AI-written",
    "adapted": "Adapted for your allergy",
    "collection": "From a recipe collection",
}


def _recipes(screen: dict, custom: bool):
    blocked = [
        row | {"detail": f"Contains {row['allergens']}, which you told us you avoid."}
        for row in screen.get("blocked", [])
    ]
    data = {
        "blocked": blocked,
        "recipes": [
            row
            | {
                "image": row.get("image") or PLACEHOLDER_IMAGE,
                "badge": "AI-written, adapted for your allergy"
                if row.get("ai_written")
                else _BADGES.get(row.get("source"), ""),
                "credit_text": f"Source: {row['credit']}" if row.get("credit") else "",
                "swaps_text": "Changes: " + "; ".join(row["swaps"]) if row.get("swaps") else "",
                "time": _serves(row),
                "status": _status(row),
                "method": _method(
                    row.get("steps", []), row.get("servings"), row.get("cooking_for")
                ),
                "ingredients_text": "\n".join(f"• {i}" for i in row.get("ingredients", [])),
            }
            for row in screen["recipes"]
        ],
    }
    body = [
        _c("recipes", "List", children=_each("recipeCard", "/recipes"), direction="horizontal"),
        _c("recipeCard", "Card", child="recipeBody"),
        _c(
            "recipeBody",
            "Column",
            children=[
                "recipeImage",
                "recipeBadge",
                "recipeTitle",
                "recipeTime",
                "recipeStatus",
                "recipeSwaps",
                "recipeCredit",
                "recipeIngredients",
                "recipeMethod",
                "cook",
            ],
        ),
        _image("recipeImage"),
        _text("recipeBadge", _bind("badge"), variant="caption"),
        _text("recipeTitle", _bind("title")),
        _text("recipeTime", _bind("time"), variant="caption"),
        _text("recipeStatus", _bind("status"), variant="caption"),
        _text("recipeSwaps", _bind("swaps_text"), variant="caption"),
        _text("recipeCredit", _bind("credit_text"), variant="caption"),
        _text("recipeIngredients", _bind("ingredients_text"), variant="caption"),
        _c("recipeMethod", "Modal", trigger="methodLabel", content="methodList"),
        _text("methodLabel", "How to make it"),
        _c("methodList", "List", children=_each("methodStep", "method")),
        _text("methodStep", _bind("text")),
        *_button("cook", "Cook this", "pick_recipe", {"recipe_id": _bind("id")}),
        _text("blockedHeading", "Hidden because of your allergies" if blocked else ""),
        _c("blocked", "List", children=_each("blockedCard", "/blocked")),
        _c("blockedCard", "Card", child="blockedBody"),
        _c("blockedBody", "Column", children=["blockedTitle", "blockedWhy", "ignore"]),
        _text("blockedTitle", _bind("title")),
        _text("blockedWhy", _bind("detail"), variant="caption"),
        *_button(
            "ignore",
            "Ignore my allergy for this recipe…",
            "override_allergy",
            {"recipe_id": _bind("id")},
            variant="borderless",
        ),
    ]
    title, craving = "What would you like to cook?", screen.get("craving", "")
    if withheld := screen.get("withheld"):
        title = (
            f"{withheld.get('by', 'AI')} wrote {withheld['title']}, but it contains "
            f"{withheld['allergens']}, which you avoid."
        )
        title += (
            " Here is a version with swaps, or other ideas."
            if any(r.get("swaps") for r in screen["recipes"])
            else " Here are other ideas."
        )
    elif screen.get("missed"):
        title = f"I couldn't find “{craving}”. How about one of these?"
    elif any(r.get("source") == "collection" for r in screen["recipes"]):
        title = "That one isn't in our recipes. A recipe collection has it; check the ingredients."
    elif any(r.get("source") == "generated" for r in screen["recipes"]):
        title = "That one isn't in our recipes, so AI wrote it. Check the ingredients."
    elif craving:
        title = f"Here's what fits “{craving}”"
    return title, body, ["recipes", "blockedHeading", "blocked"], [], data


def _override(screen: dict, custom: bool):
    """Asks, in plain words, before an allergy is ignored for one recipe."""
    kinds = screen["allergens"]
    data = {
        "understood": False,
        "summary": (
            f"{screen['title']} contains {kinds}, which you told us you avoid. "
            "Eating it could cause an allergic reaction, which can be serious."
        ),
    }
    body = [
        _text("risk", data["summary"]),
        _text(
            "where", "Ingredients with it: " + ", ".join(screen["ingredients"]), variant="caption"
        ),
        _text(
            "scope",
            "This applies to this recipe in this conversation only. Your saved allergies "
            "stay as they are, and we keep a record that you chose this.",
            variant="caption",
        ),
        _c(
            "understood",
            "CheckBox",
            label="I understand, and I choose to ignore my allergy for this recipe.",
            value=_bind("/understood"),
        ),
    ]
    buttons = [
        _button(
            "ok",
            "Ignore my allergy for this recipe",
            "confirm_override",
            {"understood": _bind("/understood")},
            checks=[_check(_bind("/understood"), "Tick the box to continue")],
        ),
        _button("keep", "Keep my allergy rules", "cancel_override", {}),
    ]
    title = f"Ignore your {kinds} allergy for {screen['title']}?"
    return title, body, ["risk", "where", "scope", "understood"], buttons, data


def _sides(screen: dict, custom: bool):
    data = {
        "sides": [
            row
            | {
                "image": row.get("image") or PLACEHOLDER_IMAGE,
                "time": f"{row['time_min']} min",
                "chosen": False,
            }
            for row in screen["sides"]
        ]
    }
    body = [
        _c("sides", "List", children=_each("sideCard", "/sides"), direction="horizontal"),
        _c("sideCard", "Card", child="sideBody"),
        _c("sideBody", "Column", children=["sideImage", "sidePick", "sideTime"]),
        _image("sideImage"),
        _c("sidePick", "CheckBox", label=_bind("title"), value=_bind("chosen")),
        _text("sideTime", _bind("time"), variant="caption"),
    ]
    ticked = [_bind(f"/sides/{i}/chosen") for i in range(len(data["sides"]))]
    any_ticked = _call("or", values=ticked) if len(ticked) > 1 else ticked[0]
    buttons = [
        _button(
            "ok",
            "Add to my plan",
            "choose_sides",
            {"sides": _bind("/sides")},
            checks=[_check(any_ticked, "Tick a side first")],
        ),
        _button("skip", "No thanks", "skip_sides", {}, variant="borderless"),
    ]
    return "Something on the side?", body, ["sides"], buttons, data


def _meal_plan(screen: dict, custom: bool):
    data = {
        "meals": [
            row
            | {
                "chosen": number < screen["count"],  # the best fits start ticked
                "detail": f"{row['time_min']} min · {_status(row)}",
            }
            for number, row in enumerate(screen["meals"])
        ]
    }
    body = [
        _c("meals", "List", children=_each("mealCard", "/meals")),
        _c("mealCard", "Card", child="mealBody"),
        _c("mealBody", "Column", children=["mealPick", "mealDetail"]),
        _c("mealPick", "CheckBox", label=_bind("title"), value=_bind("chosen")),
        _text("mealDetail", _bind("detail"), variant="caption"),
    ]
    buttons = [_button("ok", "Shop for these", "plan_meals", {"meals": _bind("/meals")})]
    return "Your dinners. Tick the ones you want.", body, ["meals"], buttons, data


_HAVE_QUESTION = "Which of these do you already have at home? Tick what you have enough of."


def _item_check(screen: dict, custom: bool):
    data = {
        "items": [
            row
            | {
                "have": False,
                "detail": " · ".join(
                    filter(None, [row.get("needed") and f"needs {row['needed']}", row.get("why")])
                ),
            }
            for row in screen["items"]
        ],
        "swaps": [
            row | {"use_it": False, "label": f"Use your {row['use']} instead of {row['name']}"}
            for row in screen["swaps"]
        ],
    }
    for row in data["swaps"]:
        row["substitute"], row["use"] = row["use"], row.pop("use_it")
    body = [
        _text("haveHeading", _HAVE_QUESTION if data["items"] else ""),
        _c("items", "List", children=_each("itemRow", "/items")),
        _c("itemRow", "Card", child="itemFields"),
        _c("itemFields", "Column", children=["have", "detail"]),
        _c("have", "CheckBox", label=_bind("name"), value=_bind("have")),
        _text("detail", _bind("detail"), variant="caption"),
        _text("swapHeading", "Swaps from your kitchen" if data["swaps"] else ""),
        _c("swaps", "List", children=_each("swapRow", "/swaps")),
        _c("swapRow", "Card", child="swap"),
        _c("swap", "CheckBox", label=_bind("label"), value=_bind("use")),
    ]
    context = {"items": _bind("/items"), "swaps": _bind("/swaps")}
    buttons = [_button("ok", "Continue", "check_items", context)]
    shown = ["haveHeading", "items", "swapHeading", "swaps"]
    return "Quick check", body, shown, buttons, data


def _plan(option: dict) -> dict:
    delivery = option["fulfillment"] == "delivery"
    stops = (
        [option["store_names"][0], "Your door"]
        if delivery
        else ["Home", *option["store_names"], "Home"]
    )
    fee = Decimal(option["fee"])
    lines = [
        {
            "text": f"{i['packs']} × {i['name']} · {_money(i['unit_price'])} · {i['store_name']}"
            + (f" (instead of {i['instead_of']})" if i["instead_of"] else "")
            + (" · store brand" if i.get("store_brand") else "")
            + (f" · on offer, was {_money(i['was_price'])}" if i.get("was_price") else "")
        }
        for i in option["items"]
    ]
    if fee:
        lines.append({"text": f"Includes {_money(fee)} fee"})
    stock = f"{round(option['p_essentials'] * 100)}% likely in stock"
    return option | {
        "badges": " · ".join(LABELS.get(label, label) for label in option["labels"]),
        "total_text": _money(Decimal(option["price"]) + fee),
        "travel_text": (
            f"in about {round(option['wait_hours'])} h"
            if delivery
            else f"{option['travel_min']} min travel"
            + (" (estimated)" if option["travel_estimated"] else "")
        ),
        "stock_text": stock if option["p_essentials"] >= 0.8 else f"⚠ {stock}",
        "route": " → ".join(stops),
        "skipped_text": (
            f"Not included: {', '.join(option['skipped'])}" if option["skipped"] else ""
        ),
        "items_label": f"See {_plural(len(option['items']), 'item')}",
        "item_lines": lines,
    }


def _plans(screen: dict, custom: bool, maps: MapDrawer = schematic):
    home, stores = screen.get("home"), screen.get("stores") or []
    options = [_plan(o) for o in screen["options"]]
    data = {
        "options": options,
        "explanation": screen.get("explanation", ""),
        "warning": screen.get("warning", ""),
    }
    overview, card_map = [], []
    if home and stores:
        best = screen["options"][0]  # the recommended one comes first
        delivery = best["fulfillment"] == "delivery"
        for row, option in zip(options, screen["options"], strict=True):
            sends = option["fulfillment"] == "delivery"
            row["map_url"] = maps(home, stores, option["stores"], sends).url
        picture = maps(home, stores, best["stores"], delivery)
        data["map_url"], data["map_note"] = picture.url, picture.note
        data["map_title"] = "Map of your location and nearby stores"
        data["nearby"] = [
            {
                "text": f"{number}. {s['name']} · {miles(home, s):.1f} mi"
                + (" · nearest" if number == 1 else "")
                + (" · recommended" if s["id"] in best["stores"] else "")
            }
            for number, s in enumerate(nearest_first(home, stores), start=1)
        ]
        overview = [
            _c(
                "map",
                "Image",
                url=_bind("/map_url"),
                description=_bind("/map_title"),
                fit="contain",
                variant="largeFeature",
            ),
            _c("nearby", "List", children=_each("nearbyStore", "/nearby")),
            _text("nearbyStore", _bind("text"), variant="caption"),
            _text("mapNote", _bind("/map_note"), variant="caption"),
        ]
        card_map = [
            _c("planMap", "Modal", trigger="mapLabel", content="routeMap"),
            _text("mapLabel", "Show on map"),
            _c(
                "routeMap",
                "Image",
                url=_bind("map_url"),
                description=_bind("route"),
                fit="contain",
                variant="largeFeature",
            ),
        ]
    body = [
        _c("options", "List", children=_each("planCard", "/options")),
        _c("planCard", "Card", child="planBody"),
        _c(
            "planBody",
            "Column",
            children=[
                "badges",
                "figures",
                "route",
                "skipped",
                "planItems",
                *(["planMap"] if card_map else []),
                "choose",
            ],
        ),
        _text("badges", _bind("badges"), variant="caption"),
        _c("figures", "Row", children=["total", "travel", "stock"], align="end"),
        _text("total", _bind("total_text")),
        _text("travel", _bind("travel_text")),
        _text("stock", _bind("stock_text")),
        _text("route", _bind("route")),
        _text("skipped", _bind("skipped_text"), variant="caption"),
        _c("planItems", "Modal", trigger="itemsLabel", content="itemList"),
        _text("itemsLabel", _bind("items_label")),
        _c("itemList", "List", children=_each("itemLine", "item_lines")),
        _text("itemLine", _bind("text")),
        *_button("choose", "Choose", "choose_plan", {"option_id": _bind("id")}),
    ]
    shown = [*(c["id"] for c in overview if c["id"] != "nearbyStore"), "options"]
    title = "How do you want to get the rest?"
    return title, [*overview, *body, *card_map], shown, [], data


def _cart(screen: dict, custom: bool):
    draft = screen["draft"]
    data = {
        "lines": [
            line
            | {
                "text": f"{line['packs']} × {line['name']}",
                "amount": _money(line["packs"] * Decimal(line["unit_price"])),
            }
            for line in draft["lines"]
        ],
        "total": screen["total"],
        "total_text": f"Total with fees: {_money(screen['total'])}",
        "place_label": f"Place order, {_money(screen['total'])}",
        "slot_options": [s["id"] for s in screen["slots"]],
        "slot": [draft["slot_id"]],
        "quoted_slot": draft["slot_id"],
        "notice": screen["notice"],
        "warning": screen.get("warning", ""),
    }
    slots = [
        {
            "label": f"{s['label']} ("
            + (f"{_money(s['fee'])} fee" if Decimal(str(s["fee"])) else "free")
            + ")",
            "value": s["id"],
        }
        for s in screen["slots"]
    ]
    body = [
        _text("notice", _bind("/notice")),
        _c("lines", "List", children=_each("line", "/lines")),
        _c("line", "Row", children=["lineName", "lineAmount"], justify="spaceBetween"),
        _text("lineName", _bind("text")),
        _text("lineAmount", _bind("amount")),
        _c("rule", "Divider"),
        _text("cartTotal", _bind("/total_text")),
        _c(
            "slot",
            "ChoicePicker",
            label="When",
            variant="mutuallyExclusive",
            displayStyle="chips",
            options=slots,
            value=_bind("/slot"),
        ),
    ]
    # Which time is ticked goes along, so a different pick can't order the old one.
    confirm = {"token": screen["confirmation_token"], "slot": _bind("/slot")}
    place_checks = change_checks = None
    if custom:
        same = _call("sameChoice", CATALOG_ID, value=_bind("/slot"), expected=_bind("/quoted_slot"))
        place_checks = [_check(same, "Press Change time to see the price for that time")]
        change_checks = [_check(_call("not", value=same), "Pick a different time first")]
    buttons = [
        _button("confirm", _bind("/place_label"), "confirm_order", confirm, checks=place_checks),
        _button(
            "change",
            "Change time",
            "change_slot",
            {"slot": _bind("/slot")},
            variant="default",
            checks=change_checks,
        ),
        _button("cancel", "Cancel", "cancel_order", {}, variant="borderless"),
    ]
    shown = ["notice", "lines", "rule", "cartTotal", "slot"]
    return "Review your order", body, shown, buttons, data


_SCREENS: dict[str, Callable] = {
    "PantryConfirm": _pantry_confirm,
    "RecipeCardList": _recipes,
    "MealPlan": _meal_plan,
    "SidesCarousel": _sides,
    "ItemCheck": _item_check,
    "PlanComparison": _plans,
    "CartReview": _cart,
    "AllergyOverride": _override,
}


def compose(
    screen: dict,
    surface_id: str,
    catalogs: Collection[str] = ALL_CATALOGS,
    maps: MapDrawer = schematic,
) -> dict:
    """The createSurface message for a screen, using only catalogs the renderer has."""
    custom = CATALOG_ID in catalogs
    build = _SCREENS[screen["surface"]]
    drawn = {"maps": maps} if build is _plans else {}
    title, body, shown, buttons, data = build(screen, custom, **drawn)
    note = [_text("why", _bind("/explanation"))] if data.get("explanation") else []
    if data.get("warning"):  # an ignored allergy stays in sight on the plan and the cart
        note = [_text("warning", _bind("/warning")), *note]
    root = _c(
        "root",
        "Column",
        children=["title", *(n["id"] for n in note), *shown, *(b[0]["id"] for b in buttons)],
    )
    return {
        "version": VERSION,
        "createSurface": {
            "surfaceId": surface_id,
            "catalogId": BASIC_CATALOG_ID,
            "components": [
                root,
                _text("title", title),
                *note,
                *body,
                *(c for group in buttons for c in group),
            ],
            "dataModel": data,
        },
    }


def _changes(old: dict, new: dict) -> list[dict]:
    """What turns one version of a surface into the next."""
    surface_id = new["surfaceId"]
    before = {c["id"]: c for c in old["components"]}
    components = [c for c in new["components"] if before.get(c["id"]) != c]
    messages = [
        # A null value removes the key.
        {"surfaceId": surface_id, "path": f"/{key}", "value": new["dataModel"].get(key)}
        for key in {**old["dataModel"], **new["dataModel"]}
        if old["dataModel"].get(key) != new["dataModel"].get(key)
    ]
    out = [{"version": VERSION, "updateDataModel": m} for m in messages]
    if components:
        update = {"surfaceId": surface_id, "components": components}
        out.append({"version": VERSION, "updateComponents": update})
    return out


def transition(
    old: tuple[dict, str] | None,
    new: tuple[dict, str] | None,
    catalogs: Collection[str] = ALL_CATALOGS,
    maps: MapDrawer = schematic,
) -> list[dict]:
    """Messages that take the renderer from one screen to the next.

    Each side is (screen, surface id), or None when there is no screen. The same
    surface id means the screen stays and is updated in place.
    """
    if old and new and old[1] == new[1]:
        return _changes(
            compose(*old, catalogs, maps)["createSurface"],
            compose(*new, catalogs, maps)["createSurface"],
        )
    messages = []
    if old:
        messages.append({"version": VERSION, "deleteSurface": {"surfaceId": old[1]}})
    if new:
        messages.append(compose(*new, catalogs, maps))
    return messages


def fallback_text(screen: dict) -> str:
    """For clients that can't draw A2UI, and for reading transcripts."""
    title, _, _, _, data = _SCREENS[screen["surface"]](screen, False)
    rows = []
    for key in ("items", "swaps", "recipes", "blocked", "meals", "sides", "options", "lines"):
        for row in data.get(key, []):
            name = row.get("title") or row.get("name") or ", ".join(row.get("labels", []))
            if key == "blocked":
                name = f"{name} (hidden: contains {row['allergens']})"
            if key == "recipes" and row.get("swaps"):
                name = f"{name} ({'; '.join(row['swaps'])})"
            if key == "options":
                name = f"{name}: {row['fulfillment']}, ${row['price']}"
            if key == "swaps":
                name = f"use your {row['substitute']} instead of {name}"
            rows.append(f"- {name}")
    if "total" in data:
        rows.append(f"Total ${data['total']}. {data['notice']}".strip())
    note = [t for t in (data.get("warning"), data.get("explanation"), data.get("summary")) if t]
    near = ["Stores near you:", *(s["text"] for s in data["nearby"])] if "nearby" in data else []
    return "\n".join([title, *note, *rows, *near])
