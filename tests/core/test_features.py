"""Diet, cooking methods, event tracking, use-it-up, meal plans, offers and shelf reports."""

import json
from dataclasses import replace
from datetime import date, timedelta

from pantry_agent.adapters.events_report import report
from pantry_agent.adapters.memory import sample_metro
from pantry_agent.adapters.memory.events import FileEventLog
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.core.domain.ingredients import Diet
from pantry_agent.core.domain.pantry import PantryItem, PantrySource
from pantry_agent.core.ports import Channel, UserProfile
from pantry_agent.core.service import safe_substitutions, suggest_recipes
from tests.core.test_ui_session import App, to_cart

MEAT = {"ing:chicken_thigh", "ing:shrimp", "ing:ground_beef"}


def with_profile(**settings):
    ports = sample_ports()
    ports.profiles.save("c1", UserProfile(**settings))
    return ports


def test_a_diet_hides_recipes_and_swaps_that_break_it():
    ports = with_profile(diet=Diet.VEGAN)
    matches = suggest_recipes(ports, "c1", limit=50)
    used = {i.ingredient_id for m in matches for i in m.recipe.ingredients}
    assert matches and not used & (MEAT | {"ing:egg", "ing:milk", "ing:paneer", "ing:honey"})
    assert "ing:paneer" not in {s.substitute_id for s in safe_substitutions(ports, "c1")}


def test_changing_diet_mid_conversation_stops_politely():
    ports = sample_ports()
    app = App(ports).say("what can I cook with something chicken?")
    app.data["selected"] = "rcp:saffron_chicken_rice"
    ports.profiles.save("c1", UserProfile(diet=Diet.VEGETARIAN))
    app.press("pick_recipe")
    if app.surface and "sides" in app.data:
        app.press("skip_sides")
    assert "no longer allow" in app.turn.text


def test_every_recipe_has_a_method_and_the_card_shows_it():
    assert all(r.steps for r in sample_metro.RECIPES)
    app = App().say("what can I cook for dinner?")
    assert app.data["recipes"][0]["method"][0]["text"].startswith("1. ")


def test_the_funnel_is_recorded_once_per_step():
    ports = sample_ports()
    to_cart(App(ports)).press("confirm_order")
    names = [e.name for e in ports.events.events()]
    for step in ("recipes_shown", "recipe_picked", "plan_chosen", "cart_shown", "order_placed"):
        assert names.count(step) == 1, step
    assert "1 orders" in report(ports.events.events())


def test_a_broken_event_log_does_not_break_the_conversation():
    class Broken:
        def record(self, *args):
            raise OSError("disk full")

        def events(self, *args, **kwargs):
            return []

    app = App(replace(sample_ports(), events=Broken())).say("what can I cook for dinner?")
    assert app.data["recipes"]


def test_events_are_written_to_a_file_and_forgotten_on_request(tmp_path):
    log = FileEventLog(tmp_path / "events.jsonl")
    log.record("a", "recipe_picked", {"recipe": "rcp:x"})
    log.record("b", "recipe_picked", {"recipe": "rcp:y"})
    log.forget("a")
    assert [e.customer_ref for e in FileEventLog(tmp_path / "events.jsonl").events()] == ["b"]


def test_deleting_my_data_deletes_my_events():
    ports = sample_ports()
    app = App(ports).say("what can I cook for dinner?")
    app.session.erase_customer("c1")
    assert ports.events.events() == []


def test_food_about_to_spoil_is_used_first():
    ports = sample_ports()
    ports.pantry.save(
        "c1",
        [
            PantryItem(
                ingredient_id="ing:spinach",
                source=PantrySource.CHAT,
                added_on=date.today() - timedelta(days=4),
            )
        ],
    )
    first = suggest_recipes(ports, "c1")[0]
    assert first.recipe.id == "rcp:palak_paneer" and first.use_first == ("ing:spinach",)


def test_purchase_dates_are_kept():
    ports = sample_ports()
    app = App(ports).say("add from my recent purchases")
    for row in app.data["items"]:
        row["include"] = row["name"] == "spinach"
    app.press("confirm_pantry")
    assert ports.pantry.get("c1")[0].added_on == date.today() - timedelta(days=3)


def test_a_meal_plan_shops_for_all_the_dinners_together():
    ports = sample_ports()
    app = App(ports).say("plan 3 dinners for me")
    assert app.kind == "MealPlan"
    assert sum(m["chosen"] for m in app.data["meals"]) == 3
    assert "French toast" not in [m["title"] for m in app.data["meals"]]
    app.press("plan_meals")
    assert app.kind == "ItemCheck"
    app.press("check_items")
    assert app.data["options"] and len(ports.events.events("meals_planned")) == 1


def test_offers_and_store_brands_are_labelled():
    app = App().say("what can I cook for dinner?")
    app.data["selected"] = "rcp:tomato_spaghetti"
    app.press("pick_recipe").press("skip_sides").press("check_items")
    lines = " ".join(x["text"] for o in app.data["options"] for x in o["item_lines"])
    assert "store brand" in lines
    ports = sample_ports()
    usual = ports.deals.regular_prices(["elm"], ["butter-1lb"])[("elm", "butter-1lb")]
    assert ports.prices.prices(["elm"], ["butter-1lb"], Channel.ONLINE)[("elm", "butter-1lb")] < (
        usual
    )
    assert "options" in json.dumps(app.data)


def test_shelf_reports_lower_the_chance_once_per_shopper():
    ports = sample_ports()
    app = App(ports)

    def chance():
        return ports.availability.availability(["elm"], ["tomato"], Channel.IN_STORE)[0]

    before = chance().p_available
    assert app.session.report_not_found("c1", "elm", "tomato")
    assert app.session.report_not_found("c1", "elm", "tomato")
    assert chance().p_available == before * 0.7 and chance().basis == "reported"
    assert app.session.report_not_found("c2", "elm", "tomato")
    assert chance().p_available < before * 0.7
    assert not app.session.report_not_found("c1", "elm", "no-such-thing")
