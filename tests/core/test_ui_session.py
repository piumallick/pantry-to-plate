import json
import re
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
from pantry_agent.core.ui.composers import BASIC_CATALOG_ID, CATALOG_PATH

CATALOG = json.loads(CATALOG_PATH.read_text())


def resolve(value, data):
    if isinstance(value, dict) and "@path" in value:
        for part in value["@path"].strip("/").split("/"):
            data = data[part]  # KeyError = a binding that points nowhere
        return data
    if isinstance(value, dict):
        return {k: resolve(v, data) for k, v in value.items()}
    return value


def check_surface(message):
    """Structural rules from the spec. Not a validation against the official schema."""
    assert message["version"] == "1.0"
    surface = message["createSurface"]
    by_id = {c["id"]: c for c in surface["components"]}
    assert len(by_id) == len(surface["components"])
    assert "root" in by_id
    for component in surface["components"]:
        assert re.fullmatch(r"[A-Za-z_]\w*", component["id"])
        for child in [*component.get("children", []), component.get("child", "root")]:
            assert child in by_id
        for value in component.values():
            resolve(value, surface["dataModel"])
        if component.get("@catalogId") == BASIC_CATALOG_ID:
            assert component["component"] in {"Column", "Text", "Button"}
        else:
            required = CATALOG["components"][component["component"]]["required"]
            assert set(required) <= set(component)


class App:
    """Plays the part of the renderer: keeps the screen, edits data, presses buttons."""

    def __init__(self, ports=None):
        self.orders = MemoryOrderGateway()
        deps = Deps(ports or sample_ports(), ScriptedModel(), self.orders, Confirmations(b"k"))
        self.session = AgentSession(build_graph(deps, InMemorySaver()), ports=deps.ports)
        self.surface = None
        self.turn = None

    def _show(self, turn):
        self.turn = turn
        for message in turn.a2ui:
            check_surface(message)
            self.surface = message["createSurface"]
        return self

    def say(self, text, customer="c1"):
        return self._show(self.session.send_text("t", customer, sample_metro.HOME, text))

    @property
    def data(self):
        return self.surface["dataModel"]

    @property
    def kind(self):
        main = next(c for c in self.surface["components"] if c["id"] == "main")
        return main["component"]

    def message(self, event):
        for c in self.surface["components"]:
            if c.get("action", {}).get("event", {}).get("name") == event:
                return {
                    "version": "1.0",
                    "action": {
                        "name": event,
                        "surfaceId": self.surface["surfaceId"],
                        "sourceComponentId": c["id"],
                        "timestamp": "2026-12-18T12:00:00Z",
                        "context": resolve(c["action"]["event"]["context"], self.data),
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
        row["have"] = True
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
    app.data["slot_id"] = "d2"
    app.press("change_slot")
    assert app.data["total"] != old_total
    assert app.message("confirm_order")["action"]["context"]["token"] != first


def test_chosen_side_is_shopped_for():
    app = App()
    app.say("I have spaghetti").press("confirm_pantry")
    app.data["selected"] = "rcp:tomato_spaghetti"
    app.press("pick_recipe")
    app.data["selected"] = ["rcp:tomato_cucumber_salad"]
    app.press("choose_sides")
    assert app.kind == "ItemCheck"  # "spaghetti" came with no amount
    for row in app.data["items"]:
        row["have"] = True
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
        row["have"] = True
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
    assert narrowed and narrowed < everything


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
    assert [r["include"] for r in app.data["items"]] == [False, False, False]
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
    first = app.data["slot_id"]
    other = next(s["id"] for s in app.data["slots"] if s["id"] != first)
    app.data["slot_id"] = other
    app.press("confirm_order")
    assert app.orders.orders == {}
    assert app.data["slot_id"] == other and "nothing is ordered yet" in app.data["notice"]
    app.press("confirm_order")
    assert "ORD-0001" in app.turn.text
