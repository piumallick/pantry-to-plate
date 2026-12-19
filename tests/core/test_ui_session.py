import json
from dataclasses import replace

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from pantry_agent.adapters.memory import sample_metro
from pantry_agent.adapters.memory.orders import MemoryOrderGateway
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.adapters.memory.scripted_model import ScriptedModel
from pantry_agent.core.domain.ingredients import Allergen
from pantry_agent.core.graph import Deps, build_graph
from pantry_agent.core.orders import Confirmations
from pantry_agent.core.ports import UserProfile
from pantry_agent.core.session import AgentSession
from pantry_agent.core.ui.composers import ALL_CATALOGS, BASIC_CATALOG_ID, CATALOG_ID
from tests.a2ui_check import apply


def resolve(value, data, scope=""):
    if isinstance(value, dict) and "@path" in value:
        path = value["@path"]
        path = path if path.startswith("/") else f"{scope}/{path}"
        for part in path.strip("/").split("/"):
            data = data[int(part)] if isinstance(data, list) else data[part]
        return data
    if isinstance(value, dict):
        return {k: resolve(v, data, scope) for k, v in value.items()}
    return value


class App:
    """Plays the part of the renderer: keeps the screen, edits data, presses buttons."""

    def __init__(self, ports=None):
        self.orders = MemoryOrderGateway()
        deps = Deps(ports or sample_ports(), ScriptedModel(), self.orders, Confirmations(b"k"))
        self.session = AgentSession(build_graph(deps, InMemorySaver()), ports=deps.ports)
        self.surfaces = {}
        self.surface = None
        self.turn = None

    def _show(self, turn):
        self.turn = turn
        for message in turn.a2ui:
            apply(self.surfaces, message)
        for message in turn.a2ui:
            if "createSurface" in message:
                self.surface = self.surfaces[message["createSurface"]["surfaceId"]]
        if self.surface and self.surface["surfaceId"] not in self.surfaces:
            self.surface = None
        return self

    def say(self, text, customer="c1"):
        return self._show(self.session.send_text("t", customer, sample_metro.HOME, text))

    @property
    def data(self):
        return self.surface["dataModel"]

    @property
    def kind(self):
        ids = {c["id"] for c in self.surface["components"]}
        lists = {
            "pantry": "PantryConfirm",
            "recipes": "RecipeCardList",
            "meals": "MealPlan",
            "sides": "SidesCarousel",
            "items": "ItemCheck",
            "options": "PlanComparison",
            "lines": "CartReview",
        }
        return next(kind for name, kind in lists.items() if name in ids)

    def message(self, event):
        """Press the button. For one repeated down a list, data["selected"] says which."""
        for c in self.surface["components"]:
            if c.get("action", {}).get("event", {}).get("name") == event:
                scope = ""
                for key, template in (("recipes", "cook"), ("options", "choose")):
                    if c["id"] == template:
                        rows = [r["id"] for r in self.data[key]]
                        scope = f"/{key}/{rows.index(self.data.get('selected', rows[0]))}"
                return {
                    "version": "1.0",
                    "action": {
                        "name": event,
                        "surfaceId": self.surface["surfaceId"],
                        "sourceComponentId": c["id"],
                        "timestamp": "2026-12-18T12:00:00Z",
                        "context": resolve(c["action"]["event"]["context"], self.data, scope),
                    },
                }
        raise AssertionError(f"no {event} button on {self.kind}")

    def press(self, event, message=None, customer="c1"):
        message = message or self.message(event)
        return self._show(self.session.send_action("t", customer, message))


def to_cart(app):
    app.say("I have garlic").press("confirm_pantry")
    app.data["selected"] = "rcp:tomato_spaghetti"
    app.press("pick_recipe").press("skip_sides")
    for row in app.data["items"]:
        row["have"] = bool(row["why"])
    app.press("check_items")
    app.data["selected"] = next(
        o["id"] for o in app.data["options"] if o["fulfillment"] == "delivery"
    )
    app.press("choose_plan")
    assert app.kind == "CartReview"
    return app


def test_whole_conversation_through_screens():
    app = to_cart(App())
    app.press("confirm_order")
    assert "ORD-0001" in app.turn.text


def test_old_buttons_do_nothing():
    app = to_cart(App())
    old = app.message("confirm_order")
    app.press("cancel_order")
    app.press("confirm_order", message=old)
    assert "out of date" in app.turn.text
    assert app.orders.orders == {}


def test_another_customer_cannot_use_the_conversation():
    app = to_cart(App())
    with pytest.raises(PermissionError):
        app.press("confirm_order", customer="intruder")


@pytest.mark.parametrize("junk", [{}, {"version": "1.0", "action": {"name": "confirm_order"}}])
def test_malformed_messages_are_rejected(junk):
    app = to_cart(App())
    turn = app.session.send_action("t", "c1", junk)
    assert "couldn't read" in turn.text


def test_price_change_needs_a_new_confirmation(monkeypatch):
    app = to_cart(App())
    old_total = app.data["total"]
    monkeypatch.setitem(sample_metro.BASE_PRICES, "tomato", sample_metro.BASE_PRICES["tomato"] * 2)
    app.press("confirm_order")
    assert app.orders.orders == {}
    assert app.data["notice"] == "Prices changed since you reviewed your cart."
    assert app.data["total"] != old_total
    app.press("confirm_order")
    assert "ORD-0001" in app.turn.text


def test_changing_slot_updates_fee_and_token():
    app = to_cart(App())
    first = app.message("confirm_order")["action"]["context"]["token"]
    old_total = app.data["total"]
    app.data["slot"] = ["d2"]
    app.press("change_slot")
    assert app.data["total"] != old_total
    assert app.message("confirm_order")["action"]["context"]["token"] != first


def test_chosen_side_is_shopped_for():
    app = App()
    app.say("I have spaghetti").press("confirm_pantry")
    app.data["selected"] = "rcp:tomato_spaghetti"
    app.press("pick_recipe")
    for side in app.data["sides"]:
        side["chosen"] = side["id"] == "rcp:tomato_cucumber_salad"
    app.press("choose_sides")
    assert app.kind == "ItemCheck"  # "spaghetti" came with no amount
    for row in app.data["items"]:
        row["have"] = bool(row["why"])
    app.press("check_items")
    names = [i["name"] for o in app.data["options"] for i in o["items"]]
    assert "Cucumber" in names


def test_swap_from_home_is_offered_and_used():
    app = App()
    app.say("I have 2 lb chicken thighs, rice and shallot").press("confirm_pantry")
    app.data["selected"] = "rcp:saffron_chicken_rice"
    app.press("pick_recipe").press("skip_sides")
    assert [s["use"] for s in app.data["swaps"]] == [False]
    app.data["swaps"][0]["use"] = True
    for row in app.data["items"]:
        row["have"] = bool(row["why"])
    app.press("check_items")
    names = [i["name"] for o in app.data.get("options", []) for i in o["items"]]
    assert "Yellow onion" not in names and "Shallots 8 oz" not in names


def test_allergen_side_and_swap_are_never_offered():
    ports = sample_ports()
    ports.profiles.profiles["c1"] = UserProfile(avoid={Allergen.MILK})
    app = App(replace(ports))
    app.say("I have 2 lb chicken thighs").press("confirm_pantry")
    app.data["selected"] = "rcp:saffron_chicken_rice"
    app.press("pick_recipe")
    assert app.kind != "SidesCarousel"  # the only side is yogurt-based


def test_a_craving_narrows_the_recipe_list():
    everything = {r["title"] for r in App().say("what can I cook for dinner?").data["recipes"]}
    narrowed = {r["title"] for r in App().say("cook something with rice").data["recipes"]}
    assert narrowed and narrowed != everything
    assert all("rice" in title.lower() for title in narrowed)


def test_a_craving_nothing_fits_is_admitted():
    app = App().say("cook something purple")
    assert "couldn't find" in json.dumps(app.surface)
    assert app.data["recipes"]


def confirm(app, keep=None):
    """Press "Looks right", first ticking only the named rows if asked."""
    if keep is not None:
        for row in app.data["items"]:
            row["include"] = row["name"] in keep
    return app.press("confirm_pantry")


def saved_ids(ports):
    return [i.ingredient_id for i in ports.pantry.get("c1")]


def test_purchases_start_unticked_and_only_ticked_ones_are_saved():
    ports = sample_ports()
    app = App(ports).say("add from my recent purchases")
    assert [r["include"] for r in app.data["items"]] == [False] * 4
    confirm(app, keep={"rice"})
    assert saved_ids(ports) == ["ing:rice"]
    assert ports.pantry.get("c1")[0].source == "loyalty"


def test_the_saved_list_can_be_edited_and_emptied():
    ports = sample_ports()
    app = App(ports).say("I have 2 lb chicken thighs and some rice")
    confirm(app)
    confirm(app.say("show my pantry"), keep={"rice"})
    assert saved_ids(ports) == ["ing:rice"]
    confirm(app.say("show my pantry"), keep=set())
    assert saved_ids(ports) == []


def test_a_message_without_a_list_does_not_empty_the_pantry():
    ports = sample_ports()
    app = App(ports).say("I have some rice")
    confirm(app)
    message = app.say("show my pantry").message("confirm_pantry")
    message["action"]["context"] = {}
    app.press("confirm_pantry", message)
    assert saved_ids(ports) == ["ing:rice"]


def test_saying_you_have_something_keeps_the_known_amount():
    ports = sample_ports()
    confirm(App(ports).say("I have 2 lb chicken thighs"))
    confirm(App(ports).say("I have chicken thighs"))
    assert ports.pantry.get("c1")[0].quantity.amount == 2


def test_an_empty_pantry_says_so():
    assert "empty" in App().say("show my pantry").turn.text


def test_a_named_dish_is_the_one_shown():
    app = App().say("I want to cook pineapple upside down cake")
    assert [r["title"] for r in app.data["recipes"]] == ["Pineapple upside-down cake"]
    app.press("pick_recipe")
    assert app.surface  # carries on to the shopping steps


@pytest.mark.parametrize("dish", ["chocolate lava cake", "chicken tikka masala"])
def test_a_dish_we_lack_is_admitted_not_swapped(dish):
    app = App().say(f"I want to make {dish}")
    assert f"couldn't find “{dish}”" in json.dumps(app.surface, ensure_ascii=False)


def test_a_finished_order_does_not_carry_its_recipe_forward():
    app = to_cart(App())
    app.press("confirm_order")
    app.say("I have rice").press("confirm_pantry")
    assert app.kind == "RecipeCardList"


def test_placing_after_picking_another_time_orders_nothing_yet():
    # Not every renderer greys out "Place order" when the time changes.
    app = to_cart(App())
    first = app.data["quoted_slot"]
    other = next(s for s in app.data["slot_options"] if s != first)
    app.data["slot"] = [other]
    app.press("confirm_order")
    assert app.orders.orders == {}
    assert app.data["quoted_slot"] == other and "nothing is ordered yet" in app.data["notice"]
    app.press("confirm_order")
    assert "ORD-0001" in app.turn.text


def kinds(turn):
    return [next(k for k in message if k != "version") for message in turn.a2ui]


def test_a_new_time_updates_the_cart_in_place():
    app = to_cart(App())
    cart = app.surface["surfaceId"]
    app.data["slot"] = ["d2"]
    app.press("change_slot")
    assert app.surface["surfaceId"] == cart
    assert set(kinds(app.turn)) == {"updateDataModel", "updateComponents"}


def test_moving_on_removes_the_old_screen():
    app = App().say("I have garlic")
    old = app.surface["surfaceId"]
    app.press("confirm_pantry")
    assert kinds(app.turn) == ["deleteSurface", "createSurface"]
    assert list(app.surfaces) != [old] and len(app.surfaces) == 1
    app = to_cart(App())
    app.press("confirm_order")
    assert kinds(app.turn) == ["deleteSurface"] and app.surfaces == {}


@pytest.mark.parametrize("typed, stored", [("1.5", 1.5), ("", None), ("lots", None), ("-2", None)])
def test_a_typed_amount_is_only_kept_if_it_is_a_number(typed, stored):
    ports = sample_ports()
    app = App(ports).say("I have some rice")
    app.data["items"][0] |= {"amount": typed, "unit": ["lb"]}
    app.press("confirm_pantry")
    (item,) = ports.pantry.get("c1")
    assert (item.quantity and item.quantity.amount) == stored


@pytest.mark.parametrize("catalogs, custom", [((BASIC_CATALOG_ID,), False), (ALL_CATALOGS, True)])
def test_screens_use_only_catalogs_the_renderer_has(catalogs, custom):
    app = to_cart(App())
    app.data["slot"] = ["d2"]
    changed = app.session.send_action("t", "c1", app.message("change_slot"), catalogs)
    assert (CATALOG_ID in json.dumps(changed.a2ui)) is custom
