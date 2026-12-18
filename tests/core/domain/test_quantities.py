import pytest
from pydantic import ValidationError

from pantry_agent.core.domain.ingredients import Allergen, Ingredient
from pantry_agent.core.domain.quantities import (
    Dimension,
    IncompatibleUnitsError,
    MeasurementSystem,
    Quantity,
    Unit,
    UnknownUnitError,
    UnsupportedMeasurementSystemError,
    convert,
)

FLOUR = Ingredient(
    id="ing:flour_all_purpose",
    name="all-purpose flour",
    allergens=frozenset({Allergen.WHEAT}),
    density_g_per_ml=0.528,  # ~125 g per US cup
)
ONION = Ingredient(id="ing:onion_yellow", name="yellow onion", grams_per_each=150)


def q(amount: float, unit: Unit) -> Quantity:
    return Quantity(amount=amount, unit=unit)


# --- same dimension: fixed factors -------------------------------------------


def test_tablespoon_is_three_teaspoons():
    assert convert(q(1, Unit.TBSP), Unit.TSP).amount == pytest.approx(3)


def test_cup_to_millilitres():
    assert convert(q(2, Unit.CUP), Unit.ML).amount == pytest.approx(473.18, abs=0.01)


def test_pound_to_grams():
    assert convert(q(5, Unit.LB), Unit.G).amount == pytest.approx(2267.96, abs=0.01)


def test_same_unit_returns_same_object():
    original = q(3, Unit.CUP)
    assert convert(original, Unit.CUP) is original


# --- across dimensions: needs ingredient facts -------------------------------


def test_cup_of_flour_to_grams_uses_density():
    assert FLOUR.convert(q(1, Unit.CUP), Unit.G).amount == pytest.approx(124.9, abs=0.1)


def test_onions_to_grams_uses_piece_weight():
    assert ONION.convert(q(2, Unit.EACH), Unit.G).amount == pytest.approx(300)


def test_grams_to_onions():
    assert ONION.convert(q(450, Unit.G), Unit.EACH).amount == pytest.approx(3)


def test_volume_to_count_goes_through_grams():
    # 1 cup chopped ~ 0.6 g/ml * 236.6 ml = 142 g -> ~0.95 of a 150 g onion
    chopped_onion = ONION.model_copy(update={"density_g_per_ml": 0.6})
    result = chopped_onion.convert(q(1, Unit.CUP), Unit.EACH)
    assert result.amount == pytest.approx(0.946, abs=0.001)


def test_missing_density_raises_clear_error():
    with pytest.raises(IncompatibleUnitsError, match="density_g_per_ml"):
        ONION.convert(q(1, Unit.CUP), Unit.G)


def test_missing_piece_weight_raises_clear_error():
    with pytest.raises(IncompatibleUnitsError, match="grams_per_each"):
        FLOUR.convert(q(1, Unit.EACH), Unit.G)


# --- parsing free-text units -------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tbsp", Unit.TBSP),
        ("tablespoons", Unit.TBSP),
        ("cups", Unit.CUP),
        ("lbs.", Unit.LB),
        ("fl oz", Unit.FL_OZ),
        ("", Unit.EACH),  # "2 onions"
    ],
)
def test_parse_unit_aliases(text, expected):
    assert Unit.parse(text) == expected


def test_parse_unknown_unit():
    with pytest.raises(UnknownUnitError):
        Unit.parse("smidgen")


def test_every_unit_has_dimension_and_factor():
    for unit in Unit:
        assert isinstance(unit.dimension, Dimension)
        assert unit.factor() > 0


# --- model validation --------------------------------------------------------


def test_negative_quantity_rejected():
    with pytest.raises(ValidationError):
        q(-1, Unit.G)


def test_quantity_is_immutable():
    quantity = q(1, Unit.G)
    with pytest.raises(ValidationError):
        quantity.amount = 2


def test_ingredient_id_must_be_namespaced():
    with pytest.raises(ValidationError):
        Ingredient(id="onion", name="onion")


# --- measurement systems -------------------------------------------------------


def test_unfilled_system_fails_loudly_instead_of_using_us_sizes():
    uk_cup = Quantity(amount=1, unit=Unit.CUP, system=MeasurementSystem.UK)
    with pytest.raises(UnsupportedMeasurementSystemError):
        convert(uk_cup, Unit.ML)


def test_universal_units_work_in_any_system():
    kg = Quantity(amount=1, unit=Unit.KG, system=MeasurementSystem.METRIC)
    assert convert(kg, Unit.G).amount == pytest.approx(1000)
