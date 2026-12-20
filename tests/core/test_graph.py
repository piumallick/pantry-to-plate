import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from pantry_agent.adapters.memory.orders import MemoryOrderGateway
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.adapters.memory.sample_metro import HOME
from pantry_agent.adapters.memory.scripted_model import ScriptedModel
from pantry_agent.core.graph import Deps, build_graph
from pantry_agent.core.orders import Confirmations


class Chat:
    """One conversation: say() starts a turn, press() answers a screen."""

    def __init__(self):
        self.deps = Deps(
            sample_ports(), ScriptedModel(), MemoryOrderGateway(), Confirmations(b"test-secret")
        )
        self.graph = build_graph(self.deps, InMemorySaver())
        self.config = {"configurable": {"thread_id": "t1"}}
        self.screen = None
        self.reply = ""

    def _run(self, value):
        result = self.graph.invoke(value, self.config)
        interrupts = result.get("__interrupt__")
        self.screen = interrupts[0].value if interrupts else None
        self.reply = "" if interrupts else result.get("reply", "")
        return self

    def say(self, text):
        if self.screen:
            return self._run(Command(resume={"text": text}))
        return self._run({"customer_ref": "c1", "location": HOME.model_dump(), "message": text})

    def press(self, **answer):
        return self._run(Command(resume=answer))

    @property
    def surface(self):
        return self.screen and self.screen["surface"]

    @property
    def orders(self):
        return self.deps.orders.orders


def held_but_unsure(chat):
    """Tick only what the pantry already holds, so there is still something to buy."""
    return [i["ingredient_id"] for i in chat.screen["items"] if i["why"]]


def at_plan_choice(recipe="rcp:tomato_spaghetti"):
    chat = Chat().say("I have garlic")
    chat.press(items=chat.screen["items"])
    chat.press(recipe_id=recipe)
    chat.press(side_ids=[])
    if chat.surface == "ItemCheck":
        chat.press(have=held_but_unsure(chat))
    assert chat.surface == "PlanComparison"
    return chat


def at_cart_review():
    chat = at_plan_choice()
    delivery = next(o for o in chat.screen["options"] if o["fulfillment"] == "delivery")
    chat.press(option_id=delivery["id"])
    assert chat.surface == "CartReview"
    return chat


def test_pantry_is_confirmed_before_it_is_saved():
    chat = Chat().say("I have 2 lb chicken thighs, rice and unicorn tears")
    assert chat.surface == "PantryConfirm"
    assert [i["name"] for i in chat.screen["items"]] == ["chicken thighs", "rice"]
    assert chat.screen["unknown"] == ["unicorn tears"]
    assert chat.deps.ports.pantry.get("c1") == []
    chat.press(items=chat.screen["items"])
    assert chat.surface == "RecipeCardList"
    assert len(chat.deps.ports.pantry.get("c1")) == 2


def test_unsure_items_are_asked_about():
    chat = Chat().say("I have garlic")
    chat.press(items=chat.screen["items"])
    chat.press(recipe_id="rcp:tomato_spaghetti")
    chat.press(side_ids=[])
    assert chat.surface == "ItemCheck"
    chat.press(have=[])  # no, not enough garlic
    bought = [i["name"] for o in chat.screen["options"] for i in o["items"]]
    assert "Garlic, 3 heads" in bought


def test_things_never_mentioned_are_asked_about_and_not_bought_if_ticked():
    chat = Chat().say("what can I cook?")
    chat.press(recipe_id="rcp:tomato_spaghetti")
    chat.press(side_ids=[])
    assert chat.surface == "ItemCheck"
    asked = [i["ingredient_id"] for i in chat.screen["items"]]
    assert asked == ["ing:spaghetti", "ing:tomato", "ing:garlic"]  # not the salt
    chat.press(have=["ing:spaghetti", "ing:garlic"])
    names = {i["name"] for o in chat.screen["options"] for i in o["items"]}
    assert names == {"Vine tomato"}


def test_ticking_everything_leaves_nothing_to_buy():
    chat = Chat().say("what can I cook?")
    chat.press(recipe_id="rcp:tomato_spaghetti")
    chat.press(side_ids=[])
    chat.press(have=[i["ingredient_id"] for i in chat.screen["items"]])
    assert "You have everything" in chat.reply


def test_in_store_choice_ends_with_a_shopping_list():
    chat = at_plan_choice()
    trip = next(o for o in chat.screen["options"] if o["fulfillment"] == "in_store")
    chat.press(option_id=trip["id"])
    assert chat.screen is None
    assert "Spaghetti" in chat.reply
    for store in trip["store_names"]:
        assert chat.reply.splitlines().count(store) == 1  # one heading per store
    assert " at " not in chat.reply


def test_typing_mid_flow_updates_the_plan_for_the_same_recipe():
    chat = at_plan_choice()
    chat.say("actually I have tomatoes")
    assert chat.surface == "PantryConfirm"
    chat.press(items=chat.screen["items"])
    if chat.surface == "ItemCheck":
        chat.press(have=held_but_unsure(chat))
    assert chat.surface == "PlanComparison"
    names = [i["name"] for o in chat.screen["options"] for i in o["items"]]
    assert "Vine tomato" not in names


def test_order_needs_the_token():
    chat = at_cart_review()
    chat.press(confirm=True, token=chat.screen["confirmation_token"])
    assert "ORD-0001" in chat.reply
    assert len(chat.orders) == 1


@pytest.mark.parametrize("token", ["", "made-up", "ü"])
def test_wrong_token_places_nothing(token):
    chat = at_cart_review().press(confirm=True, token=token)
    assert "not placed" in chat.reply
    assert chat.orders == {}


def test_saying_yes_in_chat_places_nothing():
    chat = at_cart_review().say("yes, confirm and place the order")
    assert chat.orders == {}


def test_cancel_returns_to_the_plans():
    chat = at_cart_review().press(confirm=False)
    assert chat.surface == "PlanComparison"
    assert chat.orders == {}


def test_answers_that_were_not_offered_are_ignored():
    chat = at_plan_choice().press(option_id="opt99")
    assert chat.surface == "PlanComparison"


def test_chit_chat_gets_help():
    assert "what you have" in Chat().say("hello there").reply
