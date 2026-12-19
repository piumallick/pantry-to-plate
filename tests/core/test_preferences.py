"""Preferences said in chat are kept, unless the customer says not to."""

import pytest

from pantry_agent.adapters.memory.repos import FileProfiles, sample_ports
from pantry_agent.adapters.memory.scripted_model import ScriptedModel
from pantry_agent.core.domain.ingredients import Allergen, Diet
from pantry_agent.core.ports import UserProfile
from tests.core.test_ui_session import App


def parse(text):
    return ScriptedModel().parse_message(text, ["rice", "milk", "peanut butter"])


@pytest.mark.parametrize(
    "text",
    [
        "I'm allergic to peanuts",
        "I have a peanut allergy",
        "My son is allergic to peanuts.",
        "I'm allergic to peanuts too",
    ],
)
def test_an_allergy_is_saved_and_confirmed(text):
    ports = sample_ports()
    app = App(ports).say(text)
    assert ports.profiles.get("c1").avoid == {Allergen.PEANUT}
    assert "Saved to your preferences: allergy to peanut" in app.turn.text


def test_it_is_saved_alongside_another_request_and_applied_at_once():
    ports = sample_ports()
    app = App(ports).say("I'm vegan and cooking for 2, what can I cook for dinner?")
    saved = ports.profiles.get("c1")
    assert saved.diet is Diet.VEGAN and saved.household_size == 2
    assert "Saved to your preferences" in app.turn.text
    assert "French toast" not in [r["title"] for r in app.data["recipes"]]


@pytest.mark.parametrize("ending", ["just for today", "but don't save that", "this time only"])
def test_nothing_is_saved_when_asked_not_to_but_it_still_applies(ending):
    ports = sample_ports()
    app = App(ports).say(f"I'm allergic to milk, {ending}")
    assert ports.profiles.get("c1") == UserProfile()
    assert "For this chat only" in app.turn.text
    assert "can't filter" not in app.turn.text
    app.say("cook something with paneer")
    assert "Spinach paneer curry" not in [r["title"] for r in app.data["recipes"]]


def test_chat_adds_allergies_but_never_removes_them():
    ports = sample_ports()
    app = App(ports).say("I'm allergic to eggs and sesame")
    app.say("I'm allergic to soy")
    app.say("I'm not allergic to eggs any more")
    assert ports.profiles.get("c1").avoid == {Allergen.EGG, Allergen.SESAME, Allergen.SOY}
    assert "don't remove" in app.turn.text


def test_an_allergy_we_cannot_filter_is_admitted():
    app = App().say("I'm allergic to kiwi")
    assert "can't filter for “kiwi”" in app.turn.text


def test_wanting_a_dish_is_not_a_diet_and_an_allergy_is_not_a_pantry_item():
    assert parse("cook something vegetarian").diet is None
    both = parse("I'm allergic to milk and I have rice")
    assert both.avoid == (Allergen.MILK,) and [i.name for i in both.items] == ["rice"]


def test_the_local_server_keeps_preferences_across_restarts(tmp_path):
    path = tmp_path / "profiles.json"
    FileProfiles(path).save("c1", UserProfile(avoid={Allergen.FISH}))
    assert FileProfiles(path).get("c1").avoid == {Allergen.FISH}
    FileProfiles(path).delete("c1")
    assert FileProfiles(path).get("c1") == UserProfile()
