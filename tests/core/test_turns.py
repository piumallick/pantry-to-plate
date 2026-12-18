import pytest

from pantry_agent.adapters.memory import sample_metro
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
