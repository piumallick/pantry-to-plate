from decimal import Decimal

import pytest

from pantry_agent.core.domain.gap import GapLine, GapStatus
from pantry_agent.core.domain.optimizer import HOME, TripPreferences, plan_trips
from pantry_agent.core.domain.quantities import Quantity, Unit
from pantry_agent.core.domain.sourcing import Choice, Offer, Product, SourcedNeed


def need(item, essential=True, **stores):
    """need("rice", near=("2.00", 0.95)) -> rice is sold at store "near"."""
    pack = Quantity(amount=1, unit=Unit.LB)
    product = Product(sku=item, ingredient_id=f"ing:{item}", name=item, pack=pack)
    by_store = {
        store: Choice(
            product,
            Offer(store_id=store, sku=item, price=Decimal(price), p_available=p),
            packs=1,
            amount_verified=True,
        )
        for store, (price, p) in stores.items()
    }
    line = GapLine(f"ing:{item}", GapStatus.MISSING, essential, pack, pack)
    return SourcedNeed(line, by_store)


TRAVEL = {
    (HOME, "near"): 5,
    (HOME, "other"): 6,
    (HOME, "far"): 25,
    ("near", "other"): 4,
    ("near", "far"): 22,
    ("other", "far"): 22,
}

SURE = ("2.00", 1.0)


def recommended(needs, **prefs):
    result = plan_trips(needs, TRAVEL, TripPreferences(**prefs))
    plan = next(o.plan for o in result.options if "recommended" in o.labels)
    return result, plan


def test_two_close_stores_beat_one_far_store():
    needs = [need("rice", near=SURE, far=SURE), need("leek", other=SURE, far=SURE)]
    _, plan = recommended(needs)
    assert set(plan.stores) == {"near", "other"}
    assert plan.travel_min == 15


def test_one_far_store_wins_if_extra_stops_are_disliked():
    needs = [need("rice", near=SURE, far=SURE), need("leek", other=SURE, far=SURE)]
    _, plan = recommended(needs, stop_penalty_min=60)
    assert plan.stores == ("far",)


def test_optional_item_is_not_worth_a_long_detour():
    needs = [need("rice", near=SURE), need("saffron", essential=False, far=SURE)]
    result, plan = recommended(needs)
    assert plan.stores == ("near",)
    assert plan.skipped == ("ing:saffron",)
    assert result.detours["ing:saffron"] == pytest.approx(42)  # 52 min instead of 10


def test_optional_item_is_worth_a_short_detour():
    needs = [need("rice", near=SURE), need("parsley", essential=False, other=SURE)]
    _, plan = recommended(needs, stop_penalty_min=2)
    assert set(plan.stores) == {"near", "other"}


def test_essential_item_is_worth_the_long_detour():
    needs = [need("rice", near=SURE), need("saffron", far=SURE)]
    _, plan = recommended(needs)
    assert "far" in plan.stores
    assert plan.skipped == ()


def test_backup_stop_raises_certainty():
    shaky = ("2.00", 0.6)
    _, plan = recommended([need("rice", near=shaky, other=shaky)])
    assert len(plan.stores) == 2
    assert plan.p_all_essentials == pytest.approx(1 - 0.4 * 0.4)


def test_price_difference_can_justify_a_slightly_longer_trip():
    needs = [need("steak", near=("20.00", 1.0), other=("8.00", 1.0))]
    _, plan = recommended(needs)
    assert plan.stores == ("other",)  # $12 saved = 36 min, detour = 2 min


def test_cheapest_and_fastest_are_labelled_separately():
    needs = [need("steak", near=("11.00", 1.0), far=("8.00", 1.0))]
    result, _ = recommended(needs)
    labels = {label: o.plan.stores for o in result.options for label in o.labels}
    assert labels["fastest"] == ("near",)
    assert labels["cheapest"] == ("far",)
    assert labels["recommended"] == ("near",)


def test_cheapest_never_costs_more_because_it_buys_extra():
    needs = [
        need("rice", near=("3.00", 1.0), far=("2.80", 1.0)),
        need("saffron", essential=False, far=("8.00", 1.0)),
    ]
    result, plan = recommended(needs)
    cheapest = next(o.plan for o in result.options if "cheapest" in o.labels)
    assert cheapest.price <= plan.price


@pytest.mark.parametrize(("near_price", "shown"), [("9.99", False), ("10.00", True)])
def test_cheapest_is_shown_only_when_the_saving_matters(near_price, shown):
    needs = [need("steak", near=(near_price, 1.0), far=("8.00", 1.0))]
    result, _ = recommended(needs, value_of_time_per_hour=5)
    labels = [label for o in result.options for label in o.labels]
    assert ("cheapest" in labels) is shown


def test_only_optional_and_far_means_stay_home():
    _, plan = recommended([need("saffron", essential=False, far=SURE)])
    assert plan.stores == ()
    assert plan.travel_min == 0


def test_item_nobody_sells_is_reported():
    result, plan = recommended([need("rice", near=SURE), need("truffle")])
    assert result.unavailable == ("ing:truffle",)
    assert plan.stores == ("near",)


def test_nothing_to_buy():
    assert plan_trips([], TRAVEL).options == ()


def test_missing_travel_time_is_a_clear_error():
    with pytest.raises(KeyError, match="nowhere"):
        plan_trips([need("rice", nowhere=SURE)], TRAVEL)
