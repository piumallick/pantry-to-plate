from pathlib import Path

import pytest

from pantry_agent.adapters.memory import sample_metro
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.core.domain.ingredients import Allergen
from pantry_agent.core.ports import UserProfile
from pantry_agent.core.session import BusyError
from tests.core.test_ui_session import App, to_cart


def test_a_second_message_waits_its_turn():
    app = App()
    start = lambda text: app.session.stream_text("t", "c1", sample_metro.HOME, text)  # noqa: E731
    first = start("I have rice")
    next(first)  # under way
    with pytest.raises(BusyError):
        next(start("I have garlic"))
    list(first)
    assert list(start("I have garlic"))


def test_an_abandoned_or_refused_turn_frees_the_conversation():
    app = App()
    app.say("I have rice")
    start = lambda who: app.session.stream_text("t", who, sample_metro.HOME, "hello")  # noqa: E731
    with pytest.raises(PermissionError):
        next(start("intruder"))
    dropped = start("c1")
    next(dropped)
    dropped.close()
    assert list(start("c1"))


def test_estimated_travel_times_are_labelled():
    app = to_cart(App())
    state = app.session._graph.get_state({"configurable": {"thread_id": "t"}})
    for option in state.values["options"]:
        assert option["travel_estimated"] == (option["fulfillment"] != "delivery")


def test_deleting_my_data_removes_chats_pantry_and_allergies_only_for_me():
    ports = sample_ports()
    app = App(ports)
    app.say("I have rice").press("confirm_pantry")
    ports.profiles.profiles["c1"] = UserProfile(avoid=frozenset({Allergen.PEANUT}))
    ports.pantry.save("c2", ports.pantry.get("c1"))
    app.session.erase_customer("c1")
    assert ports.pantry.get("c1") == [] and ports.profiles.get("c1") == UserProfile()
    assert ports.pantry.get("c2")
    assert not app.session._graph.get_state({"configurable": {"thread_id": "t"}}).values


def test_nothing_is_deleted_while_a_turn_is_running():
    ports = sample_ports()
    app = App(ports)
    app.say("I have rice").press("confirm_pantry")
    running = app.session.stream_text("t", "c1", sample_metro.HOME, "hello")
    next(running)
    with pytest.raises(BusyError):
        app.session.erase_customer("c1")
    assert ports.pantry.get("c1")


def test_the_recommendation_says_when_times_are_estimated():
    app = to_cart(App())
    state = app.session._graph.get_state({"configurable": {"thread_id": "t"}})
    assert state.values["explanation"].endswith("Travel times are estimated.")


def test_every_sample_recipe_picture_exists():
    web = Path(__file__).parents[2] / "web"
    pictured = [r for r in sample_metro.RECIPES if r.image]
    assert all((web / r.image).is_file() for r in pictured)
    # Licences require naming the photographer.
    credits = (web / "credits.html").read_text()
    assert all(f'src="{r.image}"' in credits for r in pictured)
