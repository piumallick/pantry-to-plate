import json

import pytest

from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.core.domain.ingredients import Allergen
from pantry_agent.core.llm_model import LLMModel
from pantry_agent.core.model import DraftIngredient, DraftRecipe, ModelError
from pantry_agent.core.ports import UserProfile
from pantry_agent.core.recipe_writer import checked, title_fits
from tests.core.test_ui_session import App

IDS = {"eggs": "ing:egg", "flour": "ing:flour"}


def draft(*ingredients):
    lines = tuple(DraftIngredient(name=n, amount=a, unit=u) for n, a, u in ingredients)
    return DraftRecipe(title="X", servings=4, time_min=10, ingredients=lines)


def test_a_good_draft_is_marked_as_generated():
    recipe = checked(draft(("Eggs", 2, ""), ("flour", 1, "cup")), IDS)
    assert recipe.source == "generated" and recipe.id.startswith("rcp:ai_")


@pytest.mark.parametrize(
    "lines",
    [
        [("eggs", 2, ""), ("cocoa", 1, "cup")],  # unknown: might hide an allergen
        [("eggs", 2, "handful")],
        [("eggs", 2, ""), ("eggs", 1, "")],
    ],
)
def test_a_doubtful_draft_is_dropped_whole(lines):
    assert checked(draft(*lines), IDS) is None


def test_only_the_named_dish_counts_as_found():
    assert title_fits("pineapple upside down cake", "Pineapple upside-down cake")
    assert not title_fits("chocolate cake", "Pineapple upside-down cake")
    assert title_fits("noodles with peanut sauce", "Peanut noodles")
    assert title_fits("peanut noodle", "Peanut noodles")
    assert not title_fits("chicken peanut noodles", "Peanut noodles")


class Chat:
    def __init__(self, reply):
        self.reply = reply

    def complete(self, tier, system, user, image=None):
        return self.reply


def test_model_replies_are_parsed_or_refused():
    good = {"title": "X", "servings": 2, "time_min": 5, "ingredients": [{"name": "eggs"}]}
    assert LLMModel(Chat(json.dumps(good))).write_recipe("x", ["eggs"]).title == "X"
    assert LLMModel(Chat('{"title": null}')).write_recipe("x", ["eggs"]) is None
    for bad in ("sorry", '{"title": "X", "servings": 999}'):
        with pytest.raises(ModelError):
            LLMModel(Chat(bad)).write_recipe("x", ["eggs"])


def test_a_missing_dish_is_written_labelled_and_shopped_for():
    app = App().say("I want to make pancakes")
    (card,) = app.data["recipes"]
    assert card["source"] == "generated" and card["ingredients"]
    assert "AI wrote it" in json.dumps(app.surface)
    app.press("pick_recipe")
    while app.surface and "options" not in app.data:
        app.press("check_items")
    assert app.data["options"]


def test_an_allergy_keeps_an_unsafe_ai_recipe_away():
    ports = sample_ports()
    ports.profiles.profiles["c1"] = UserProfile(avoid=frozenset({Allergen.EGG}))
    app = App(ports).say("I want to make pancakes")
    assert "Pancakes" not in [r["title"] for r in app.data["recipes"]]
    assert "couldn't find" in json.dumps(app.surface)


def test_a_curated_dish_is_not_rewritten():
    app = App().say("I want to cook pineapple upside down cake")
    assert app.data["recipes"][0]["source"] == "curated"


def test_our_recipe_under_another_name_is_not_rewritten():
    app = App().say("I want to make noodles with peanut sauce")
    assert [(r["title"], r["source"]) for r in app.data["recipes"]] == [
        ("Peanut noodles", "curated")
    ]
    assert "couldn't find" not in json.dumps(app.surface)


@pytest.mark.parametrize(("dish", "offered"), [("tomato omelette", True), ("pancakes", False)])
def test_sides_are_offered_only_with_a_savory_ai_dish(dish, offered):
    app = App().say(f"I want to make {dish}")
    app.press("pick_recipe")
    assert ("sides" in app.data) is offered
