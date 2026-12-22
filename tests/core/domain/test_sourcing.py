from decimal import Decimal

from pantry_agent.core.domain.gap import GapLine, GapReport, GapStatus
from pantry_agent.core.domain.ingredients import Allergen, Ingredient
from pantry_agent.core.domain.quantities import Quantity, Unit
from pantry_agent.core.domain.sourcing import Offer, PackPreference, Product, source_needs

ONTOLOGY = {
    i.id: i
    for i in (
        Ingredient(id="ing:rice", name="rice", density_g_per_ml=0.85),
        Ingredient(id="ing:rice_basmati", name="basmati rice", parent_id="ing:rice"),
    )
}


def q(amount, unit):
    return Quantity(amount=amount, unit=unit)


def product(sku, pack, ingredient_id="ing:rice", allergens=()):
    return Product(
        sku=sku, ingredient_id=ingredient_id, name=sku, pack=pack, allergens=frozenset(allergens)
    )


def offer(sku, price, p=0.95, store="s1"):
    return Offer(store_id=store, sku=sku, price=Decimal(price), p_available=p)


def report(missing, ingredient_id="ing:rice", status=GapStatus.MISSING):
    return GapReport((GapLine(ingredient_id, status, True, missing, missing),))


SMALL = product("small", q(1, Unit.LB))  # about 2.3 cups
BIG = product("big", q(5, Unit.LB))
OFFERS = [offer("small", "2.00"), offer("big", "6.00")]


def choose(missing, products=(SMALL, BIG), offers=OFFERS, **kwargs):
    (need,) = source_needs(report(missing), products, offers, ONTOLOGY, **kwargs)
    return need.by_store.get("s1")


def test_least_leftover_picks_small_pack():
    choice = choose(q(1, Unit.CUP))
    assert (choice.product.sku, choice.packs, choice.cost) == ("small", 1, Decimal("2.00"))


def test_multiple_packs_are_counted_and_costed():
    choice = choose(q(4, Unit.CUP))
    assert (choice.product.sku, choice.packs, choice.cost) == ("small", 2, Decimal("4.00"))


def test_too_many_small_packs_switches_to_big():
    assert choose(q(10, Unit.CUP)).product.sku == "big"


def test_best_unit_price():
    choice = choose(q(1, Unit.CUP), preference=PackPreference.BEST_UNIT_PRICE)
    assert choice.product.sku == "big"


def test_likely_available_beats_better_fit():
    offers = [offer("small", "2.00", p=0.2), offer("big", "6.00", p=0.9)]
    assert choose(q(1, Unit.CUP), offers=offers).product.sku == "big"


def test_if_nothing_is_likely_take_the_most_likely():
    offers = [offer("small", "2.00", p=0.2), offer("big", "6.00", p=0.4)]
    assert choose(q(1, Unit.CUP), offers=offers).product.sku == "big"


def test_store_without_stock_is_absent():
    assert choose(q(1, Unit.CUP), offers=[offer("small", "2.00", p=0)]) is None


def test_allergen_products_are_never_offered():
    nutty = product("nutty", q(1, Unit.LB), allergens={Allergen.PEANUT})
    choice = choose(
        q(1, Unit.CUP), products=[nutty], offers=[offer("nutty", "1.00")], avoid={Allergen.PEANUT}
    )
    assert choice is None


def test_specific_product_satisfies_generic_need_only():
    basmati = product("basmati", q(1, Unit.LB), ingredient_id="ing:rice_basmati")
    offers = [offer("basmati", "3.00")]
    assert choose(q(1, Unit.CUP), products=[basmati], offers=offers).product.sku == "basmati"

    (need,) = source_needs(report(q(1, Unit.CUP), "ing:rice_basmati"), [SMALL], OFFERS, ONTOLOGY)
    assert need.by_store == {}


def test_incomparable_pack_is_flagged():
    choice = choose(q(2, Unit.EACH))
    assert choice.packs == 1
    assert not choice.amount_verified


def test_need_without_amount_buys_one_pack():
    choice = choose(None)
    assert (choice.product.sku, choice.packs) == ("small", 1)


def test_lines_that_need_a_check_are_not_sourced():
    unsure = report(q(1, Unit.CUP), status=GapStatus.CHECK)
    assert source_needs(unsure, [SMALL], OFFERS, ONTOLOGY) == ()


def test_a_waiver_lets_an_allergen_product_through_for_that_ingredient_only():
    # Basmati rice is a kind of rice, so this product could serve either line.
    nutty = product(
        "nutty", q(1, Unit.LB), ingredient_id="ing:rice_basmati", allergens={Allergen.PEANUT}
    )
    both = GapReport(
        (
            GapLine("ing:rice", GapStatus.MISSING, True, q(1, Unit.CUP), q(1, Unit.CUP)),
            GapLine("ing:rice_basmati", GapStatus.MISSING, True, q(1, Unit.CUP), q(1, Unit.CUP)),
        )
    )
    peanut = {Allergen.PEANUT}
    first, second = source_needs(
        both,
        [nutty],
        [offer("nutty", "3.00")],
        ONTOLOGY,
        avoid=peanut,
        waived={"ing:rice": peanut},
    )
    assert first.by_store["s1"].product.sku == "nutty"  # waived for this ingredient
    assert second.by_store == {}  # the same product stays refused for every other line


def test_a_waiver_for_one_allergen_does_not_let_another_through():
    nutty = product("nutty", q(1, Unit.LB), allergens={Allergen.PEANUT, Allergen.EGG})
    (need,) = source_needs(
        report(q(1, Unit.CUP)),
        [nutty],
        [offer("nutty", "3.00")],
        ONTOLOGY,
        avoid={Allergen.PEANUT, Allergen.EGG},
        waived={"ing:rice": {Allergen.PEANUT}},
    )
    assert need.by_store == {}
