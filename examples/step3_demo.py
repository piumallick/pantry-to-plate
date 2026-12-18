"""Run steps 1-3 end to end on made-up data:  .venv/bin/python examples/step3_demo.py"""

from decimal import Decimal

from pantry_agent.core.domain.gap import analyze_gap
from pantry_agent.core.domain.ingredients import Ingredient
from pantry_agent.core.domain.pantry import PantryItem, PantrySource
from pantry_agent.core.domain.quantities import Quantity, Unit
from pantry_agent.core.domain.recipes import Recipe, RecipeIngredient
from pantry_agent.core.domain.sourcing import Offer, Product, source_needs


def q(amount, unit):
    return Quantity(amount=amount, unit=unit)


ONTOLOGY = {
    i.id: i
    for i in (
        Ingredient(id="ing:chicken_thigh", name="chicken thighs", grams_per_each=110),
        Ingredient(id="ing:rice", name="rice", density_g_per_ml=0.85),
        Ingredient(id="ing:onion", name="onion", grams_per_each=150),
        Ingredient(id="ing:saffron", name="saffron"),
        Ingredient(id="ing:salt", name="salt", is_staple=True),
    )
}

RECIPE = Recipe(
    id="rcp:saffron_chicken_rice",
    title="Saffron chicken and rice",
    servings=4,
    time_min=45,
    ingredients=(
        RecipeIngredient(ingredient_id="ing:chicken_thigh", quantity=q(1.5, Unit.LB)),
        RecipeIngredient(ingredient_id="ing:rice", quantity=q(2, Unit.CUP)),
        RecipeIngredient(ingredient_id="ing:onion", quantity=q(1, Unit.EACH)),
        RecipeIngredient(ingredient_id="ing:saffron", essential=False),
        RecipeIngredient(ingredient_id="ing:salt"),
    ),
)

PANTRY = [
    PantryItem(
        ingredient_id="ing:chicken_thigh", quantity=q(1.5, Unit.LB), source=PantrySource.CHAT
    ),
    PantryItem(ingredient_id="ing:rice", quantity=q(0.5, Unit.CUP), source=PantrySource.PHOTO),
    PantryItem(ingredient_id="ing:onion", source=PantrySource.LOYALTY, confidence=0.5),
]

PRODUCTS = [
    Product(
        sku="rice-2lb", ingredient_id="ing:rice", name="Long grain rice 2 lb", pack=q(2, Unit.LB)
    ),
    Product(
        sku="rice-10lb", ingredient_id="ing:rice", name="Long grain rice 10 lb", pack=q(10, Unit.LB)
    ),
    Product(sku="saffron-1g", ingredient_id="ing:saffron", name="Saffron 1 g", pack=q(1, Unit.G)),
]

OFFERS = [
    Offer(store_id="Elm St", sku="rice-2lb", price=Decimal("2.99"), p_available=0.95),
    Offer(store_id="Elm St", sku="rice-10lb", price=Decimal("9.49"), p_available=0.90),
    Offer(store_id="Northgate", sku="rice-2lb", price=Decimal("2.79"), p_available=0.80),
    Offer(store_id="Northgate", sku="saffron-1g", price=Decimal("7.99"), p_available=0.70),
]


def main() -> None:
    report = analyze_gap([RECIPE], PANTRY, ONTOLOGY)
    print(f"{RECIPE.title}: {report.coverage:.0%} on hand\n")
    for line in report.lines:
        short = f"  buy {line.missing}" if line.missing else ""
        note = f"  ({line.note})" if line.note else ""
        print(f"  {ONTOLOGY[line.ingredient_id].name:<15} {line.status:<8}{short}{note}")

    print("\nWhere to get it:")
    for need in source_needs(report, PRODUCTS, OFFERS, ONTOLOGY):
        print(f"  {ONTOLOGY[need.line.ingredient_id].name}")
        for store, c in need.by_store.items():
            print(
                f"    {store:<10} {c.packs} x {c.product.name:<22} ${c.cost}"
                f"   {c.offer.p_available:.0%} likely in stock"
            )


if __name__ == "__main__":
    main()
