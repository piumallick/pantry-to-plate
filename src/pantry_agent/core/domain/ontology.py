"""Questions about the ingredient hierarchy, shared by gap analysis and sourcing."""

from __future__ import annotations

from collections.abc import Mapping

from pantry_agent.core.domain.ingredients import Ingredient
from pantry_agent.core.domain.quantities import (
    IncompatibleUnitsError,
    Quantity,
    UnsupportedMeasurementSystemError,
)

Ontology = Mapping[str, Ingredient]


def lineage(ingredient_id: str, ontology: Ontology) -> list[str]:
    """[itself, parent, grandparent, ...]."""
    chain: list[str] = []
    current: str | None = ingredient_id
    while current and current not in chain:  # `not in` guards against cycles
        chain.append(current)
        ingredient = ontology.get(current)
        current = ingredient.parent_id if ingredient else None
    return chain


def convert_like(
    quantity: Quantity, target: Quantity, ingredient_id: str, ontology: Ontology
) -> Quantity | None:
    """`quantity` in the unit of `target`, or None if it can't be worked out."""
    # Borrow density / piece weight from a parent if the ingredient has none.
    chain = [ontology[i] for i in lineage(ingredient_id, ontology) if i in ontology]
    density = next((i.density_g_per_ml for i in chain if i.density_g_per_ml), None)
    each = next((i.grams_per_each for i in chain if i.grams_per_each), None)
    probe = Ingredient(id="ing:probe", name="probe", density_g_per_ml=density, grams_per_each=each)
    try:
        return probe.convert(quantity, target.unit, target.system)
    except (IncompatibleUnitsError, UnsupportedMeasurementSystemError):
        return None
