"""Units and quantities.

Recipes, pantries and store products all describe amounts differently:
"2 cups flour", "about half a bag", "5 lb bag". Before we can compute what is
missing, every amount has to be comparable. This module is the single place
that knows how to do that.

Model:
  * Every unit belongs to one Dimension: MASS, VOLUME or COUNT.
  * Each dimension has a base unit (g, ml, each). Converting within a
    dimension is multiplying by a fixed factor.
  * Converting ACROSS dimensions (cup -> g, onion -> g) needs facts about the
    ingredient: its density, or the weight of one piece. Those facts are passed
    in, so this module never needs to know about specific ingredients.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Dimension(StrEnum):
    MASS = "mass"  # base unit: gram
    VOLUME = "volume"  # base unit: millilitre
    COUNT = "count"  # base unit: each (one onion, one egg)


class MeasurementSystem(StrEnum):
    """Which country's cooking measures a "cup" or "tbsp" refers to.

    Only US is filled in. The others are placeholders: to support one, add its
    spoon/cup sizes to _SYSTEM_FACTORS. Mass units and ml/l mean the same
    everywhere and already work in any system.
    """

    US = "us"
    UK = "uk"  # placeholder
    METRIC = "metric"  # placeholder
    AUSTRALIAN = "australian"  # placeholder


class Unit(StrEnum):
    # mass
    G = "g"
    KG = "kg"
    OZ = "oz"
    LB = "lb"
    # volume (US customary for cooking measures)
    ML = "ml"
    L = "l"
    TSP = "tsp"
    TBSP = "tbsp"
    FL_OZ = "fl_oz"
    CUP = "cup"
    # count
    EACH = "each"

    @property
    def dimension(self) -> Dimension:
        return _UNIT_INFO[self][0]

    def factor(self, system: MeasurementSystem = MeasurementSystem.US) -> float:
        """How many base units (g, ml or each) one of this unit is."""
        if self not in _SYSTEM_DEPENDENT:
            return _UNIT_INFO[self][1]
        try:
            return _SYSTEM_FACTORS[system][self]
        except KeyError:
            raise UnsupportedMeasurementSystemError(
                f"No {system.value!r} size defined for {self.value!r}"
            ) from None

    @classmethod
    def parse(cls, text: str) -> Unit:
        """Map free-text unit spellings ("Tbsp", "pounds", "cups") to a Unit."""
        key = text.strip().lower().rstrip(".")
        try:
            return _ALIASES[key]
        except KeyError:
            raise UnknownUnitError(text) from None


_UNIT_INFO: dict[Unit, tuple[Dimension, float]] = {
    Unit.G: (Dimension.MASS, 1.0),
    Unit.KG: (Dimension.MASS, 1000.0),
    Unit.OZ: (Dimension.MASS, 28.349523125),
    Unit.LB: (Dimension.MASS, 453.59237),
    Unit.ML: (Dimension.VOLUME, 1.0),
    Unit.L: (Dimension.VOLUME, 1000.0),
    Unit.TSP: (Dimension.VOLUME, 4.92892159375),
    Unit.TBSP: (Dimension.VOLUME, 14.78676478125),
    Unit.FL_OZ: (Dimension.VOLUME, 29.5735295625),
    Unit.CUP: (Dimension.VOLUME, 236.5882365),
    Unit.EACH: (Dimension.COUNT, 1.0),
}

# Units whose size differs by country.
_SYSTEM_DEPENDENT = frozenset({Unit.TSP, Unit.TBSP, Unit.FL_OZ, Unit.CUP})

_SYSTEM_FACTORS: dict[MeasurementSystem, dict[Unit, float]] = {
    MeasurementSystem.US: {u: _UNIT_INFO[u][1] for u in _SYSTEM_DEPENDENT},
    # Add other systems here.
}

_ALIASES: dict[str, Unit] = {
    **{u.value: u for u in Unit},
    "gram": Unit.G,
    "grams": Unit.G,
    "gr": Unit.G,
    "kilogram": Unit.KG,
    "kilograms": Unit.KG,
    "kgs": Unit.KG,
    "ounce": Unit.OZ,
    "ounces": Unit.OZ,
    "pound": Unit.LB,
    "pounds": Unit.LB,
    "lbs": Unit.LB,
    "millilitre": Unit.ML,
    "milliliter": Unit.ML,
    "millilitres": Unit.ML,
    "milliliters": Unit.ML,
    "litre": Unit.L,
    "liter": Unit.L,
    "litres": Unit.L,
    "liters": Unit.L,
    "teaspoon": Unit.TSP,
    "teaspoons": Unit.TSP,
    "tsps": Unit.TSP,
    "tablespoon": Unit.TBSP,
    "tablespoons": Unit.TBSP,
    "tbsps": Unit.TBSP,
    "tbs": Unit.TBSP,
    "fl oz": Unit.FL_OZ,
    "fluid ounce": Unit.FL_OZ,
    "fluid ounces": Unit.FL_OZ,
    "cups": Unit.CUP,
    "c": Unit.CUP,
    "piece": Unit.EACH,
    "pieces": Unit.EACH,
    "pc": Unit.EACH,
    "pcs": Unit.EACH,
    "whole": Unit.EACH,
    "": Unit.EACH,  # "2 onions" has no unit -> count
}


class UnknownUnitError(ValueError):
    def __init__(self, text: str) -> None:
        super().__init__(f"Unknown unit: {text!r}")
        self.text = text


class UnsupportedMeasurementSystemError(ValueError):
    """Raised for a measurement system that is declared but not filled in yet."""


class IncompatibleUnitsError(ValueError):
    """Raised when a cross-dimension conversion lacks the ingredient fact it needs."""


class Quantity(BaseModel):
    """An amount in a unit. Immutable, so it is safe to share in graph state."""

    model_config = ConfigDict(frozen=True)

    amount: float = Field(ge=0)
    unit: Unit
    system: MeasurementSystem = MeasurementSystem.US

    @property
    def dimension(self) -> Dimension:
        return self.unit.dimension

    def __str__(self) -> str:
        return f"{self.amount:g} {self.unit.value}"


def convert(
    quantity: Quantity,
    to: Unit,
    *,
    density_g_per_ml: float | None = None,
    grams_per_each: float | None = None,
    to_system: MeasurementSystem | None = None,
) -> Quantity:
    """Convert `quantity` into unit `to`.

    Same dimension: a fixed factor. Different dimensions: go through grams,
    using the density (volume <-> mass) and/or piece weight (count <-> mass).
    """
    target = to_system or quantity.system
    if quantity.unit == to and quantity.system == target:
        return quantity

    base = quantity.amount * quantity.unit.factor(quantity.system)  # in g, ml or each
    src, dst = quantity.dimension, to.dimension
    if src != dst:
        grams = _to_grams(base, src, density_g_per_ml, grams_per_each)
        base = _from_grams(grams, dst, density_g_per_ml, grams_per_each)

    return Quantity(amount=base / to.factor(target), unit=to, system=target)


def _to_grams(base: float, dim: Dimension, density: float | None, gpe: float | None) -> float:
    match dim:
        case Dimension.MASS:
            return base
        case Dimension.VOLUME:
            return base * _require(density, "density_g_per_ml", "volume", "mass")
        case Dimension.COUNT:
            return base * _require(gpe, "grams_per_each", "count", "mass")


def _from_grams(grams: float, dim: Dimension, density: float | None, gpe: float | None) -> float:
    match dim:
        case Dimension.MASS:
            return grams
        case Dimension.VOLUME:
            return grams / _require(density, "density_g_per_ml", "mass", "volume")
        case Dimension.COUNT:
            return grams / _require(gpe, "grams_per_each", "mass", "count")


def _require(value: float | None, name: str, src: str, dst: str) -> float:
    if value is None:
        raise IncompatibleUnitsError(f"Converting {src} to {dst} needs {name} for this ingredient")
    return value
