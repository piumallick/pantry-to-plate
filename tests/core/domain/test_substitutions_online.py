from decimal import Decimal

from pantry_agent.core.domain.gap import GapLine, GapReport, GapStatus
from pantry_agent.core.domain.ingredients import Ingredient
from pantry_agent.core.domain.optimizer import (
    Fulfillment,
    OnlineOption,
    plan_trips,
)
from pantry_agent.core.domain.pantry import PantryItem, PantrySource
from pantry_agent.core.domain.quantities import Quantity, Unit
from pantry_agent.core.domain.sourcing import Offer, Product, source_needs
from pantry_agent.core.domain.substitutions import Substitution, pantry_substitutes
from tests.core.domain.test_optimizer import SURE, TRAVEL, need

ONTOLOGY = {
    i.id: i
    for i in (
        Ingredient(id="ing:onion", name="onion", grams_per_each=150),
        Ingredient(id="ing:shallot", name="shallot", grams_per_each=40),
    )
}
SWAP = Substitution(ingredient_id="ing:onion", substitute_id="ing:shallot", quality=0.8, ratio=3)
ONE = Quantity(amount=1, unit=Unit.EACH)
REPORT = GapReport((GapLine("ing:onion", GapStatus.MISSING, True, ONE, ONE),))


def product(sku, ingredient_id, pack):
    return Product(sku=sku, ingredient_id=ingredient_id, name=sku, pack=pack)


ONIONS = product("onion", "ing:onion", ONE)
SHALLOTS = product("shallots", "ing:shallot", Quantity(amount=2, unit=Unit.EACH))


def offer(sku, store, p=1.0):
    return Offer(store_id=store, sku=sku, price=Decimal("1.00"), p_available=p)


def sourced(offers, substitutions=(SWAP,)):
    (result,) = source_needs(
        REPORT, [ONIONS, SHALLOTS], offers, ONTOLOGY, substitutions=substitutions
    )
    return result.by_store


def test_exact_item_beats_substitute_in_the_same_store():
    choice = sourced([offer("onion", "s1"), offer("shallots", "s1")])["s1"]
    assert choice.product.sku == "onion"
    assert choice.substitution is None


def test_substitute_used_where_the_exact_item_is_not_sold():
    choice = sourced([offer("shallots", "s1")])["s1"]
    assert choice.substitution == SWAP
    assert choice.packs == 2  # 1 onion = 3 shallots, sold in twos


def test_substitute_used_when_exact_item_is_unlikely():
    choice = sourced([offer("onion", "s1", p=0.2), offer("shallots", "s1")])["s1"]
    assert choice.product.sku == "shallots"


def test_substitutes_can_be_turned_off():
    assert sourced([offer("shallots", "s1")], substitutions=()) == {}


def test_substitute_nearby_beats_extra_distance():
    needs = source_needs(
        REPORT,
        [ONIONS, SHALLOTS],
        [offer("shallots", "near"), offer("onion", "far")],
        ONTOLOGY,
        substitutions=[SWAP],
    )
    result = plan_trips(needs, TRAVEL)
    plan = next(o.plan for o in result.options if "recommended" in o.labels)
    assert plan.stores == ("near",)


def test_substitute_already_at_home_is_suggested():
    pantry = [PantryItem(ingredient_id="ing:shallot", source=PantrySource.CHAT)]
    assert pantry_substitutes(REPORT, pantry, [SWAP], ONTOLOGY) == {"ing:onion": SWAP}


def online(method, fee="4.00", hours=2.0, store="far"):
    return OnlineOption(fulfillment=method, store_id=store, fee=Decimal(fee), wait_hours=hours)


def options_by_label(needs, orders):
    result = plan_trips(needs, TRAVEL, online=orders)
    return {label: o.plan for o in result.options for label in o.labels}


def test_delivery_has_no_travel_and_includes_the_fee():
    plans = options_by_label([need("rice", near=SURE, far=SURE)], [online(Fulfillment.DELIVERY)])
    assert plans["delivery"].travel_min == 0
    assert plans["delivery"].price == Decimal("6.00")
    assert plans["fastest"].stores == ("near",)  # "fastest" means going yourself


def test_pickup_includes_the_round_trip():
    plans = options_by_label([need("rice", far=SURE)], [online(Fulfillment.PICKUP, fee="0")])
    assert plans["pickup"].travel_min == 50


def test_cheap_delivery_wins_when_the_store_is_far():
    plans = options_by_label(
        [need("rice", far=SURE)], [online(Fulfillment.DELIVERY, fee="3.00", hours=1)]
    )
    assert plans["recommended"].fulfillment is Fulfillment.DELIVERY


def test_short_trip_beats_slow_expensive_delivery():
    plans = options_by_label(
        [need("rice", near=SURE, far=SURE)], [online(Fulfillment.DELIVERY, fee="8", hours=5)]
    )
    assert plans["recommended"].fulfillment is Fulfillment.IN_STORE
