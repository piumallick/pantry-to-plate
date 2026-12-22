"""Adapting recipes around an allergy, ignoring an allergy for one recipe, and the audit trail."""

from dataclasses import replace

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from pantry_agent.adapters.memory.audit import MemoryAuditLog
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.core import audit
from pantry_agent.core.domain.ingredients import Allergen
from pantry_agent.core.domain.recommend import is_safe
from pantry_agent.core.graph import build_graph
from pantry_agent.core.ports import UserProfile
from pantry_agent.core.service import (
    UnsafeRecipeError,
    adaptations,
    blocked_by_allergy,
    check_gap,
    plan_shopping,
)
from tests.core.test_graph import Chat
from tests.core.test_ui_session import App

MILK = frozenset({Allergen.MILK})
LASSI = "rcp:mango_lassi"


def milk_allergic_ports(**changes):
    ports = replace(sample_ports(), audit=MemoryAuditLog(), **changes)
    ports.profiles.save("c1", UserProfile(avoid=MILK))
    return ports


def milk_chat(log=None, *, with_log=True, text="I have garlic and I'm allergic to milk"):
    """A conversation with a customer who is allergic to milk, at the recipe list."""
    chat = Chat()
    ports = replace(chat.deps.ports, audit=(log or MemoryAuditLog()) if with_log else None)
    chat.deps = replace(chat.deps, ports=ports)
    chat.graph = build_graph(chat.deps, InMemorySaver())
    chat.say(text)
    chat.press(items=chat.screen["items"])
    assert chat.surface == "RecipeCardList"
    return chat


def log_of(chat):
    return chat.deps.ports.audit


def kinds(chat):
    return [e.kind for e in log_of(chat).entries()]


# --- the lists ---


def test_recipes_an_allergy_hides_are_listed_with_what_is_in_them():
    blocked = blocked_by_allergy(milk_allergic_ports(), "c1")
    assert blocked and all(b.allergens == (Allergen.MILK,) for b in blocked)
    assert LASSI in {b.recipe.id for b in blocked}


def test_nothing_is_hidden_without_an_allergy():
    assert blocked_by_allergy(replace(sample_ports(), audit=MemoryAuditLog()), "c1") == []


def test_diet_still_hides_recipes_that_an_allergy_override_would_show():
    ports = milk_allergic_ports()
    ports.profiles.save("c1", UserProfile(avoid=MILK, diet="vegan"))
    chicken = "rcp:saffron_chicken_rice"
    assert chicken not in {b.recipe.id for b in blocked_by_allergy(ports, "c1")}


def test_adapted_recipes_are_safe_and_ranked_like_any_other():
    found = adaptations(milk_allergic_ports(), "c1")
    ontology = sample_ports().catalog.ontology()
    assert found
    for match, adaptation in found:
        assert match.recipe is adaptation.recipe
        assert is_safe(match.recipe, MILK, ontology)


def test_no_adaptations_if_the_customer_does_not_want_swaps():
    ports = milk_allergic_ports()
    ports.profiles.save("c1", UserProfile(avoid=MILK, allow_substitutes=False))
    assert adaptations(ports, "c1") == []


# --- one recipe, one allergen ---


def test_a_hidden_recipe_stays_refused_without_a_waiver():
    with pytest.raises(UnsafeRecipeError):
        check_gap(milk_allergic_ports(), "c1", [LASSI])


def test_a_waiver_lets_that_recipe_through():
    check_gap(milk_allergic_ports(), "c1", [LASSI], waived={LASSI: MILK})


def test_a_waiver_for_a_different_allergen_does_not_help():
    with pytest.raises(UnsafeRecipeError):
        check_gap(milk_allergic_ports(), "c1", [LASSI], waived={LASSI: {Allergen.EGG}})


def test_a_waiver_for_another_recipe_does_not_help():
    with pytest.raises(UnsafeRecipeError):
        check_gap(milk_allergic_ports(), "c1", [LASSI], waived={"rcp:french_toast": MILK})


def test_shopping_for_a_waived_recipe_includes_the_milk_products():
    ports = milk_allergic_ports()
    from pantry_agent.adapters.memory.sample_metro import HOME

    shopping = plan_shopping(ports, "c1", [LASSI], HOME, waived={LASSI: MILK})
    bought = {p.choice.product.name for o in shopping.trips.options for p in o.plan.purchases}
    assert any("Milk" in name for name in bought) and any("yogurt" in name for name in bought)


def test_other_ingredients_keep_the_full_filter_while_a_recipe_is_waived():
    """Milk-free bread stays milk-free: the waiver is for the ingredients that carry milk."""
    from pantry_agent.core.service import waived_ingredients

    ontology = sample_ports().catalog.ontology()
    recipe = next(r for r in sample_ports().recipes.all() if r.id == LASSI)
    allowed = waived_ingredients([recipe], {LASSI: MILK}, ontology)
    assert set(allowed) == {"ing:yogurt", "ing:milk"}  # not the mango or the sugar


# --- the conversation ---


def test_the_override_is_offered_only_for_hidden_recipes_and_needs_a_tick():
    chat = milk_chat()
    assert LASSI in {b["id"] for b in chat.screen["blocked"]}
    chat.press(override_recipe_id=LASSI)
    assert chat.surface == "AllergyOverride"
    assert chat.screen["allergens"] == "milk"
    chat.press(confirm=True, understood=False)  # the box was not ticked
    assert chat.surface == "AllergyOverride"
    assert audit.OVERRIDE_CONFIRMED not in kinds(chat)
    chat.press(confirm=True, understood=True)
    assert audit.OVERRIDE_CONFIRMED in kinds(chat)
    assert chat.surface in ("SidesCarousel", "ItemCheck", "PlanComparison")


def test_the_audit_entry_names_the_recipe_and_the_allergen_and_nothing_typed():
    chat = milk_chat()
    chat.press(override_recipe_id=LASSI)
    chat.press(confirm=True, understood=True)
    entry = log_of(chat).entries(kind=audit.OVERRIDE_CONFIRMED)[0]
    assert entry.customer_ref == "c1"
    assert entry.data == {"recipe": LASSI, "title": "Mango lassi", "allergens": ["milk"]}


def test_ignoring_the_allergy_never_changes_the_saved_allergies():
    chat = milk_chat()
    chat.press(override_recipe_id=LASSI)
    chat.press(confirm=True, understood=True)
    assert chat.deps.ports.profiles.get("c1").avoid == MILK


def test_the_plan_and_the_cart_say_the_allergy_was_ignored():
    chat = milk_chat()
    chat.press(override_recipe_id=LASSI)
    chat.press(confirm=True, understood=True)
    if chat.surface == "SidesCarousel":
        chat.press(side_ids=[])
    if chat.surface == "ItemCheck":
        chat.press(have=[])
    assert chat.surface == "PlanComparison"
    assert "ignore your milk allergy for Mango lassi" in chat.screen["warning"]
    delivery = next(o for o in chat.screen["options"] if o["fulfillment"] == "delivery")
    chat.press(option_id=delivery["id"])
    assert chat.surface == "CartReview"
    assert "Mango lassi" in chat.screen["warning"]


def test_cancelling_keeps_the_rules_and_is_recorded():
    chat = milk_chat()
    chat.press(override_recipe_id=LASSI)
    chat.press(confirm=False)
    assert chat.surface == "RecipeCardList"
    assert kinds(chat).count(audit.OVERRIDE_DECLINED) == 1
    assert audit.OVERRIDE_CONFIRMED not in kinds(chat)


def test_without_an_audit_log_the_override_is_not_offered():
    chat = milk_chat(with_log=False)
    assert chat.screen["blocked"] == []
    chat.press(override_recipe_id=LASSI)
    assert chat.surface == "RecipeCardList"  # nothing happened


def test_if_the_record_cannot_be_saved_the_override_does_not_happen():
    class Broken(MemoryAuditLog):
        def record(self, customer_ref, kind, data):
            if kind == audit.OVERRIDE_CONFIRMED:
                raise OSError("disk full")
            super().record(customer_ref, kind, data)

    chat = milk_chat(Broken())
    chat.press(override_recipe_id=LASSI)
    chat.press(confirm=True, understood=True)
    assert chat.surface is None and "couldn't save a record" in chat.reply
    assert chat.graph.get_state(chat.config).values.get("ignored") in (None, {})


@pytest.mark.parametrize("pressed", ["rcp:tomato_spaghetti", "rcp:no_such_recipe", "", None, 5])
def test_only_a_listed_hidden_recipe_can_be_overridden(pressed):
    chat = milk_chat()
    chat.press(override_recipe_id=pressed)
    assert chat.surface == "RecipeCardList"


def test_typing_cannot_ignore_an_allergy():
    chat = milk_chat()
    chat.press(override_recipe_id=LASSI)
    chat.say("yes, ignore my milk allergy for this recipe")
    assert audit.OVERRIDE_CONFIRMED not in kinds(chat)
    assert chat.deps.ports.profiles.get("c1").avoid == MILK


def test_a_recipe_that_was_not_listed_cannot_be_picked_by_id():
    chat = milk_chat()
    shown = {r["id"] for r in chat.screen["recipes"]}
    assert LASSI not in shown
    chat.press(recipe_id=LASSI)
    assert chat.surface == "RecipeCardList"


def test_the_choice_does_not_carry_over_to_the_next_search():
    chat = milk_chat()
    chat.press(override_recipe_id=LASSI)
    chat.press(confirm=True, understood=True)
    chat.say("what can I cook?")
    assert chat.surface == "RecipeCardList"
    assert chat.graph.get_state(chat.config).values["ignored"] == {}
    chat.press(override_recipe_id=LASSI)
    assert chat.surface == "AllergyOverride"  # asked again


def test_an_adapted_recipe_is_picked_bought_and_recorded_without_milk():
    chat = milk_chat()
    adapted = next(r for r in chat.screen["recipes"] if r["id"].endswith("_adapted"))
    assert adapted["source"] == "adapted"
    assert adapted["swaps"]
    chat.press(recipe_id=adapted["id"])
    entry = log_of(chat).entries(kind=audit.ADAPTED_PICKED)[0]
    assert entry.data["recipe"] == adapted["id"].removesuffix("_adapted")
    assert entry.data["swaps"]
    if chat.surface == "SidesCarousel":
        chat.press(side_ids=[])
    if chat.surface == "ItemCheck":
        chat.press(have=[])
    bought = {i["name"] for o in chat.screen["options"] for i in o["items"]}
    assert not any("ilk, half" in name or "cream" in name.lower() for name in bought)


def test_the_order_is_recorded_with_the_ignored_allergy():
    chat = milk_chat()
    chat.press(override_recipe_id=LASSI)
    chat.press(confirm=True, understood=True)
    if chat.surface == "SidesCarousel":
        chat.press(side_ids=[])
    if chat.surface == "ItemCheck":
        chat.press(have=[])
    delivery = next(o for o in chat.screen["options"] if o["fulfillment"] == "delivery")
    chat.press(option_id=delivery["id"])
    chat.press(confirm=True, token=chat.screen["confirmation_token"])
    assert chat.orders
    entry = log_of(chat).entries(kind=audit.ORDER_CONFIRMED)[0]
    assert entry.data["allergy_ignored_for"] == [LASSI]


def test_an_order_with_an_ignored_allergy_is_not_placed_if_it_cannot_be_recorded():
    class Broken(MemoryAuditLog):
        def record(self, customer_ref, kind, data):
            if kind == audit.ORDER_CONFIRMED:
                raise OSError("disk full")
            super().record(customer_ref, kind, data)

    chat = milk_chat(Broken())
    chat.press(override_recipe_id=LASSI)
    chat.press(confirm=True, understood=True)
    if chat.surface == "SidesCarousel":
        chat.press(side_ids=[])
    if chat.surface == "ItemCheck":
        chat.press(have=[])
    delivery = next(o for o in chat.screen["options"] if o["fulfillment"] == "delivery")
    chat.press(option_id=delivery["id"])
    chat.press(confirm=True, token=chat.screen["confirmation_token"])
    assert not chat.orders and "couldn't save a record" in chat.reply


def test_swapping_in_something_from_home_is_recorded():
    chat = Chat()
    log = MemoryAuditLog()
    chat.deps = replace(chat.deps, ports=replace(chat.deps.ports, audit=log))
    chat.graph = build_graph(chat.deps, InMemorySaver())
    chat.say("I have 2 lb chicken thighs, rice and shallot")
    chat.press(items=chat.screen["items"])
    chat.press(recipe_id="rcp:saffron_chicken_rice")
    chat.press(side_ids=[])
    assert [s["ingredient_id"] for s in chat.screen["swaps"]] == ["ing:onion"]
    chat.press(have=[], use_swaps=["ing:onion"])
    assert log.entries(kind=audit.SWAP_ACCEPTED)[0].data == {"ingredients": ["ing:onion"]}


def test_allergies_said_in_chat_are_recorded_even_for_this_chat_only():
    chat = Chat()
    log = MemoryAuditLog()
    chat.deps = replace(chat.deps, ports=replace(chat.deps.ports, audit=log))
    chat.graph = build_graph(chat.deps, InMemorySaver())
    chat.say("I'm allergic to eggs, just for today")
    entry = log.entries(kind=audit.ALLERGIES_CHANGED)[0]
    assert entry.data == {"source": "chat", "added": ["egg"], "saved": False}


# --- the session ---


def test_settings_changes_are_recorded_once_and_unchanged_saves_are_not():
    ports = replace(sample_ports(), audit=MemoryAuditLog())
    session = App(ports).session
    session.save_profile("c1", {Allergen.MILK}, UserProfile().diet, None)
    session.save_profile("c1", {Allergen.MILK}, UserProfile().diet, 3)  # household only
    entries = ports.audit.entries(kind=audit.ALLERGIES_CHANGED)
    assert [e.data["after"] for e in entries] == [["milk"]]
    assert entries[0].data["before"] == []


def test_a_customer_sees_only_their_own_choices():
    ports = replace(sample_ports(), audit=MemoryAuditLog())
    session = App(ports).session
    ports.audit.record("c1", audit.OVERRIDE_DECLINED, {"recipe": LASSI})
    ports.audit.record("c2", audit.OVERRIDE_DECLINED, {"recipe": LASSI})
    assert [e.customer_ref for e in session.my_choices("c1")] == ["c1"]


def test_deleting_my_data_keeps_the_audit_trail_but_cuts_the_link():
    ports = replace(sample_ports(), audit=MemoryAuditLog())
    app = App(ports).say("what can I cook for dinner?")
    ports.audit.record("c1", audit.OVERRIDE_CONFIRMED, {"recipe": LASSI, "allergens": ["milk"]})
    ports.audit.record("c2", audit.OVERRIDE_DECLINED, {"recipe": LASSI})
    app.session.erase_customer("c1")
    left = ports.audit.entries()
    assert len(left) == 2
    assert [e.customer_ref for e in left if e.kind == audit.OVERRIDE_CONFIRMED][0].startswith(
        "erased:"
    )
    assert ports.audit.entries(customer_ref="c1") == []
    assert ports.audit.entries(customer_ref="c2")  # someone else is untouched


def test_the_override_screens_have_a_plain_text_version():
    from pantry_agent.core.ui.composers import fallback_text

    chat = milk_chat()
    listing = fallback_text(chat.screen)
    assert "Mango lassi (hidden: contains milk)" in listing
    chat.press(override_recipe_id=LASSI)
    text = fallback_text(chat.screen)
    assert "contains milk" in text and "allergic reaction" in text


# --- a dish the AI wrote, held back by an allergy ---


def pancake_chat(log=None, review=None):
    """A customer allergic to milk asks for pancakes, which the AI writes (with milk in them)."""
    chat = Chat()
    ports = replace(chat.deps.ports, audit=log or MemoryAuditLog(), review=review)
    ports.profiles.save("c1", UserProfile(avoid=MILK))
    chat.deps = replace(chat.deps, ports=ports)
    chat.graph = build_graph(chat.deps, InMemorySaver())
    chat.say("I want to make pancakes")
    return chat


def test_a_held_back_ai_dish_says_why_and_offers_a_version_with_swaps():
    chat = pancake_chat()
    assert chat.surface == "RecipeCardList"
    assert chat.screen["withheld"] == {"title": "Pancakes", "allergens": "milk", "by": "AI"}
    (card,) = [r for r in chat.screen["recipes"] if r["title"] == "Pancakes (adapted)"]
    assert card["ai_written"] and card["swaps"] == [
        "milk → coconut milk",
        "butter → cooking oil",
    ]
    assert "Pancakes" not in [
        r["title"] for r in chat.screen["recipes"]
    ]  # the original is held back


def test_the_adapted_ai_dish_can_be_picked_and_is_bought_without_milk():
    chat = pancake_chat()
    card = next(r for r in chat.screen["recipes"] if r["title"] == "Pancakes (adapted)")
    chat.press(recipe_id=card["id"])
    if chat.surface == "ItemCheck":
        chat.press(have=[])
    assert chat.surface == "PlanComparison"
    bought = {i["name"] for o in chat.screen["options"] for i in o["items"]}
    assert not any("ilk, half" in name for name in bought) and any("Coconut" in n for n in bought)
    entry = log_of(chat).entries(kind=audit.ADAPTED_PICKED)[0]
    assert entry.data["title"] == "Pancakes" and entry.data["recipe"].startswith("rcp:ai_")


def test_the_allergy_can_be_ignored_for_the_ai_dish_with_a_titled_record():
    chat = pancake_chat()
    (hidden,) = chat.screen["blocked"]
    assert hidden["title"] == "Pancakes"
    chat.press(override_recipe_id=hidden["id"])
    assert chat.surface == "AllergyOverride"
    chat.press(confirm=True, understood=True)
    if chat.surface == "ItemCheck":
        chat.press(have=[])
    assert chat.surface == "PlanComparison"
    assert "ignore your milk allergy for Pancakes" in chat.screen["warning"]
    bought = {i["name"] for o in chat.screen["options"] for i in o["items"]}
    assert any("ilk, half" in name for name in bought)  # the original recipe's milk
    entry = log_of(chat).entries(kind=audit.OVERRIDE_CONFIRMED)[0]
    assert entry.data["title"] == "Pancakes" and entry.data["allergens"] == ["milk"]
    assert chat.deps.ports.profiles.get("c1").avoid == MILK


def test_an_ordered_ai_dish_is_recorded_by_name():
    chat = pancake_chat()
    chat.press(override_recipe_id=chat.screen["blocked"][0]["id"])
    chat.press(confirm=True, understood=True)
    if chat.surface == "ItemCheck":
        chat.press(have=[])
    delivery = next(o for o in chat.screen["options"] if o["fulfillment"] == "delivery")
    chat.press(option_id=delivery["id"])
    chat.press(confirm=True, token=chat.screen["confirmation_token"])
    assert chat.orders
    assert log_of(chat).entries(kind=audit.ORDER_CONFIRMED)[0].data["titles"] == ["Pancakes"]


def test_a_dish_the_reviewer_rejected_gets_no_swaps_and_no_override():
    from pantry_agent.adapters.memory.review import MemoryReviewQueue
    from pantry_agent.core.recipe_writer import dish_key
    from pantry_agent.core.review import Status

    review = MemoryReviewQueue()
    chat = Chat()
    first = replace(chat.deps.ports, review=review)
    chat.deps = replace(chat.deps, ports=first)
    chat.graph = build_graph(chat.deps, InMemorySaver())
    chat.say("I want to make pancakes")  # written, queued
    review.decide(dish_key("pancakes"), Status.REJECTED)
    chat = pancake_chat(review=review)
    assert chat.screen["blocked"] == [] and not chat.screen.get("withheld")
    assert not any("adapted" in r["title"] for r in chat.screen["recipes"])


def test_an_ai_dish_that_only_a_diet_rules_out_is_not_called_an_allergy_problem():
    chat = Chat()
    chat.deps.ports.profiles.save("c1", UserProfile(diet="vegan"))
    chat.say("I want to make pancakes")
    assert not chat.screen.get("withheld")


# --- a dish found in a licensed recipe collection ---


class ReadsPancakes:
    """The scripted model, plus a reading of the collection's pancake recipe."""

    def __init__(self, inner):
        self._inner = inner

    def read_recipe(self, text, known_names):
        from pantry_agent.core.model import ReadIngredient, ReadRecipe

        lines = ("milk", "egg", "flour")
        return ReadRecipe(
            title="Pancakes",
            servings=4,
            time_min=20,
            ingredients=tuple(ReadIngredient(name=n, line=n) for n in lines),
        )

    def __getattr__(self, name):
        return getattr(self._inner, name)


class OneRecipe:
    def search(self, text, limit):
        from pantry_agent.core.ports import CollectionRecipe

        return [
            CollectionRecipe(
                title="Pancakes",
                text="Pancakes. milk, egg, flour",
                source="Open Recipes",
                license="CC BY 4.0",
                url="https://example.com/pancakes",
            )
        ]


def collection_chat(*, allergic):
    chat = Chat()
    ports = replace(chat.deps.ports, audit=MemoryAuditLog(), review=None, collection=OneRecipe())
    if allergic:
        ports.profiles.save("c1", UserProfile(avoid=MILK))
    chat.deps = replace(chat.deps, ports=ports, model=ReadsPancakes(chat.deps.model))
    chat.graph = build_graph(chat.deps, InMemorySaver())
    chat.say("I want to make pancakes")
    return chat


def test_a_collection_dish_is_shown_with_its_source_and_licence():
    chat = collection_chat(allergic=False)
    (card,) = [r for r in chat.screen["recipes"] if r["title"] == "Pancakes"]
    assert card["source"] == "collection"
    assert "Open Recipes" in card["credit"] and "CC BY 4.0" in card["credit"]
    assert card["ingredients"]  # so the customer can check them


def test_a_collection_dish_held_back_by_an_allergy_says_where_it_came_from():
    chat = collection_chat(allergic=True)
    assert chat.screen["withheld"]["by"] == "The recipe collection"
    (card,) = [r for r in chat.screen["recipes"] if r["title"] == "Pancakes (adapted)"]
    assert not card["ai_written"]
    assert "Pancakes" not in [r["title"] for r in chat.screen["recipes"]]


# --- servings: what the method is written for, and what the customer cooks for ---


def test_cards_say_how_many_the_method_serves_and_what_shopping_is_scaled_to():
    from pantry_agent.core.ui.composers import _method, _serves

    row = {"time_min": 30, "servings": 4, "cooking_for": 2}
    assert _serves(row) == "30 min · serves 4 · shopping scaled to 2"
    assert _serves({"time_min": 30, "servings": 4, "cooking_for": 4}) == "30 min · serves 4"
    assert _serves({"time_min": 30, "servings": 4, "cooking_for": None}) == "30 min · serves 4"
    note = _method(["Boil."], 6, 2)[-1]["text"]
    assert note.startswith("Written for 6 servings.") and "cook for 2" in note
    assert _method(["Boil."], 4, 4)[-1]["text"] == "Written for 4 servings."


def test_amounts_listed_for_an_ai_dish_are_scaled_to_the_household():
    from pantry_agent.core import views
    from pantry_agent.core.domain.recipes import RecipeSource
    from pantry_agent.core.service import suggest_recipes

    ports = sample_ports()
    ports.profiles.save("c1", UserProfile(household_size=2))
    base = next(r for r in ports.recipes.all() if r.servings == 4 and not r.is_side)
    dish = base.model_copy(update={"source": RecipeSource.GENERATED, "id": "rcp:ai_x"})
    [match] = suggest_recipes(ports, "c1", recipes=[dish])
    ontology = ports.catalog.ontology()
    full = views.recipe_card(match, ontology)["ingredients"]
    half = views.recipe_card(match, ontology, cooking_for=2)
    first = next(line for line in dish.ingredients if line.quantity)
    assert half["servings"] == 4 and half["cooking_for"] == 2
    assert half["ingredients"] != full
    assert str(first.quantity.amount / 2).rstrip("0").rstrip(".") in " ".join(half["ingredients"])
