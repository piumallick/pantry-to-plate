"""A2UI 1.0 conformance. conftest.py also checks every screen in every other test."""

import copy

import pytest
from jsonschema import ValidationError

from tests.a2ui_check import check_catalog, check_client_message, check_server_message
from tests.core.test_ui_session import App, to_cart


def test_our_catalog_is_a_valid_a2ui_catalog():
    check_catalog()


def test_a_whole_order_conforms_in_both_directions(a2ui_messages):
    pressed = []

    def recording() -> App:
        app = App()
        message = app.message

        def record(event):
            pressed.append(message(event))
            return pressed[-1]

        app.message = record
        return app

    to_cart(recording()).press("confirm_order")
    # A second conversation for the screen the first one skipped past: chosen sides.
    again = recording().say("I have chicken thighs and rice").press("confirm_pantry")
    again.press("pick_recipe").press("choose_sides")

    surfaces = [m["createSurface"] for m in a2ui_messages if "createSurface" in m]
    drawn = {c["component"] for s in surfaces for c in s["components"]}
    assert drawn >= {
        "Column", "Row", "List", "Card", "Text", "Image", "Divider", "Button",
        "TextField", "CheckBox", "ChoicePicker", "Modal",
    }  # fmt: skip
    # Creating a surface that already exists is an error within one conversation.
    first = [s["surfaceId"] for s in surfaces[:6]]
    assert len(first) == len(set(first))
    for action in pressed:
        check_client_message(action)


def _text(message):
    components = message["createSurface"]["components"]
    return next(c for c in components if c["component"] == "Text")


BREAKS = {
    "old version": lambda m: m.update(version="0.9"),
    "extra field": lambda m: m["createSurface"].update(theme="blue"),
    "bad component id": lambda m: _text(m).update(id="has space"),
    "number as text": lambda m: _text(m).update(text=5),
    "unknown property": lambda m: _text(m).update(colour="red"),
    "unknown component": lambda m: _text(m).update(component="Marquee"),
    "dangling path": lambda m: _text(m).update(text={"@path": "/nowhere"}),
    "missing child": lambda m: m["createSurface"]["components"][0]["children"].append("ghost"),
}


@pytest.mark.parametrize("name", BREAKS)
def test_the_check_catches_mistakes(a2ui_messages, name):
    App().say("I have garlic")
    message = copy.deepcopy(a2ui_messages[0])
    BREAKS[name](message)
    with pytest.raises((ValidationError, AssertionError, KeyError)):
        check_server_message(message)


def test_a_malformed_action_is_caught():
    with pytest.raises(ValidationError):
        check_client_message({"version": "1.0", "action": {"name": "x", "surfaceId": "s"}})


@pytest.mark.parametrize(
    "error",
    [
        {"code": "VALIDATION_FAILED", "path": "/components/0", "message": "bad"},
        {"code": "CATALOG_NOT_FOUND", "message": "no such catalog"},
    ],
)
def test_a_renderer_error_gets_the_text_version_and_keeps_the_screen(error, caplog):
    app = App().say("I have garlic")
    screen = app.surface
    report = {"version": "1.0", "error": error | {"surfaceId": screen["surfaceId"]}}
    check_client_message(report)
    turn = app.session.send_action("t", "c1", report)
    assert "Here it is as text" in turn.text and "garlic" in turn.text
    assert error["code"] in caplog.text
    app.press("confirm_pantry")  # still answerable
    assert app.kind == "RecipeCardList"


@pytest.mark.parametrize(
    "error",
    [
        {"code": "VALIDATION_FAILED", "surfaceId": "s", "message": "no path"},
        {"code": "X", "message": "no target"},
    ],
)
def test_a_malformed_error_report_is_refused_by_us_and_by_the_schema(error):
    with pytest.raises(ValidationError):
        check_client_message({"version": "1.0", "error": error})
    turn = App().session.send_action("t", "c1", {"version": "1.0", "error": error})
    assert "couldn't read" in turn.text
