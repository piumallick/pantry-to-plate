"""Substitutions and online ordering:  .venv/bin/python examples/step4b_demo.py"""

from decimal import Decimal

from step3_demo import OFFERS, ONTOLOGY, PANTRY, PRODUCTS, RECIPE, q
from step4_demo import TRAVEL

from pantry_agent.core.domain.gap import analyze_gap
from pantry_agent.core.domain.ingredients import Ingredient
from pantry_agent.core.domain.optimizer import Fulfillment, OnlineOption, plan_trips
from pantry_agent.core.domain.quantities import Unit
from pantry_agent.core.domain.sourcing import Offer, Product, source_needs
from pantry_agent.core.domain.substitutions import Substitution

# The user checked the onion and it's gone; Elm St has no saffron but has turmeric.
NAMES = ONTOLOGY | {"ing:turmeric": Ingredient(id="ing:turmeric", name="turmeric")}
CONFIRMED_PANTRY = [i for i in PANTRY if i.ingredient_id != "ing:onion"]
MORE_PRODUCTS = [
    Product(sku="onion", ingredient_id="ing:onion", name="Yellow onion", pack=q(1, Unit.EACH)),
    Product(sku="turmeric", ingredient_id="ing:turmeric", name="Turmeric 2 oz", pack=q(2, Unit.OZ)),
]
MORE_OFFERS = [
    Offer(store_id="Elm St", sku="onion", price=Decimal("0.89"), p_available=0.97),
    Offer(store_id="Elm St", sku="turmeric", price=Decimal("2.49"), p_available=0.95),
    Offer(store_id="Northgate", sku="onion", price=Decimal("0.79"), p_available=0.95),
]
SWAPS = [Substitution(ingredient_id="ing:saffron", substitute_id="ing:turmeric", quality=0.5)]
ONLINE = [
    OnlineOption(
        fulfillment=Fulfillment.DELIVERY,
        store_id="Northgate",
        fee=Decimal("5.99"),
        wait_hours=3,
    ),
    OnlineOption(fulfillment=Fulfillment.PICKUP, store_id="Elm St", fee=Decimal("0"), wait_hours=1),
]


def main() -> None:
    report = analyze_gap([RECIPE], CONFIRMED_PANTRY, NAMES)
    needs = source_needs(
        report, PRODUCTS + MORE_PRODUCTS, OFFERS + MORE_OFFERS, NAMES, substitutions=SWAPS
    )
    result = plan_trips(needs, TRAVEL, online=ONLINE)

    for option in result.options:
        plan = option.plan
        wait = f", ready in {plan.wait_hours:g} h" if plan.wait_hours else ""
        print(f"{', '.join(option.labels).upper()}")
        print(
            f"  {plan.fulfillment} {' -> '.join(plan.stores)}: {plan.travel_min:.0f} min travel,"
            f" ${plan.price}, {plan.p_all_essentials:.0%} sure{wait}"
        )
        for p in plan.purchases:
            swap = ""
            if p.choice.substitution:
                swap = f"  (instead of {NAMES[p.ingredient_id].name})"
            print(f"    {p.choice.product.name} at {p.store_id}{swap}")


if __name__ == "__main__":
    main()
