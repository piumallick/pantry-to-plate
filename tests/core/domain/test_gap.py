import pytest

from pantry_agent.core.domain.gap import GapStatus, analyze_gap
from pantry_agent.core.domain.ingredients import Ingredient
from pantry_agent.core.domain.pantry import PantryItem, PantrySource
from pantry_agent.core.domain.quantities import Quantity, Unit
from pantry_agent.core.domain.recipes import Recipe, RecipeIngredient

ONTOLOGY = {
    i.id: i
    for i in (
        Ingredient(id="ing:onion", name="onion", grams_per_each=150),
        Ingredient(id="ing:onion_yellow", name="yellow onion", parent_id="ing:onion"),
        Ingredient(id="ing:rice", name="rice", density_g_per_ml=0.85),
        Ingredient(id="ing:butter", name="butter", density_g_per_ml=0.96),
        Ingredient(id="ing:salt", name="salt", is_staple=True),
        Ingredient(id="ing:parsley", name="parsley"),
    )
}


def q(amount, unit):
    return Quantity(amount=amount, unit=unit)


def need(ingredient_id, quantity=None, essential=True):
    return RecipeIngredient(ingredient_id=ingredient_id, quantity=quantity, essential=essential)


def have(ingredient_id, quantity=None, confidence=1.0):
    return PantryItem(
        ingredient_id=ingredient_id,
        quantity=quantity,
        source=PantrySource.CHAT,
        confidence=confidence,
    )


def recipe(*lines, servings=2, id="rcp:test"):
    return Recipe(id=id, title="Test", servings=servings, time_min=20, ingredients=lines)


def only_line(recipes, pantry, **kwargs):
    (line,) = analyze_gap(recipes, pantry, ONTOLOGY, **kwargs).lines
    return line


def test_enough_in_pantry():
    line = only_line([recipe(need("ing:rice", q(1, Unit.CUP)))], [have("ing:rice", q(1, Unit.LB))])
    assert line.status is GapStatus.HAVE


def test_partial_reports_shortfall_in_recipe_units():
    line = only_line([recipe(need("ing:rice", q(2, Unit.CUP)))], [have("ing:rice", q(1, Unit.CUP))])
    assert line.status is GapStatus.PARTIAL
    assert line.missing.unit is Unit.CUP
    assert line.missing.amount == pytest.approx(1)


def test_missing():
    line = only_line([recipe(need("ing:rice", q(1, Unit.CUP)))], [])
    assert line.status is GapStatus.MISSING
    assert line.missing == q(1, Unit.CUP)


def test_specific_pantry_item_satisfies_generic_need():
    line = only_line(
        [recipe(need("ing:onion", q(1, Unit.EACH)))], [have("ing:onion_yellow", q(2, Unit.EACH))]
    )
    assert line.status is GapStatus.HAVE


def test_generic_pantry_item_needs_a_check_for_specific_need():
    line = only_line(
        [recipe(need("ing:onion_yellow", q(1, Unit.EACH)))], [have("ing:onion", q(2, Unit.EACH))]
    )
    assert line.status is GapStatus.CHECK


@pytest.mark.parametrize(
    "item",
    [
        have("ing:rice"),  # no amount
        have("ing:rice", q(3, Unit.EACH)),  # "3 bags": can't convert
        have("ing:rice", q(5, Unit.CUP), confidence=0.4),  # shaky inference
    ],
)
def test_unverifiable_stock_asks_the_user(item):
    line = only_line([recipe(need("ing:rice", q(1, Unit.CUP)))], [item])
    assert line.status is GapStatus.CHECK
    assert line.note


def test_staple_assumed_unless_user_is_out():
    dish = recipe(need("ing:salt", q(1, Unit.TSP)))
    assert only_line([dish], []).status is GapStatus.STAPLE
    assert only_line([dish], [], out_of={"ing:salt"}).status is GapStatus.MISSING


def test_servings_scale_the_need():
    line = only_line([recipe(need("ing:rice", q(1, Unit.CUP)))], [], servings=6)
    assert line.missing.amount == pytest.approx(3)


def test_repeated_ingredient_is_merged():
    dish = recipe(need("ing:butter", q(1, Unit.TBSP)), need("ing:butter", q(2, Unit.TBSP)))
    assert only_line([dish], []).missing.amount == pytest.approx(3)


def test_two_recipes_share_stock():
    main = recipe(need("ing:rice", q(2, Unit.CUP)), id="rcp:main")
    side = recipe(need("ing:rice", q(1, Unit.CUP)), id="rcp:side")
    line = only_line([main, side], [have("ing:rice", q(2, Unit.CUP))])
    assert line.status is GapStatus.PARTIAL
    assert line.missing.amount == pytest.approx(1)


def test_specific_need_is_served_first():
    dish = recipe(need("ing:onion", q(1, Unit.EACH)), need("ing:onion_yellow", q(1, Unit.EACH)))
    report = analyze_gap([dish], [have("ing:onion_yellow", q(1, Unit.EACH))], ONTOLOGY)
    by_id = {line.ingredient_id: line.status for line in report.lines}
    assert by_id == {"ing:onion": GapStatus.MISSING, "ing:onion_yellow": GapStatus.HAVE}


def test_coverage_weights_optional_and_ignores_staples():
    dish = recipe(
        need("ing:rice", q(2, Unit.CUP)),  # half on hand  -> 0.5 of weight 1
        need("ing:parsley", essential=False),  # missing   -> 0 of weight 0.25
        need("ing:salt"),  # staple, ignored
    )
    report = analyze_gap([dish], [have("ing:rice", q(1, Unit.CUP))], ONTOLOGY)
    assert report.coverage == pytest.approx(0.5 / 1.25)
    assert [line.ingredient_id for line in report.to_buy] == ["ing:rice", "ing:parsley"]
