"""Suggest a recipe and plan the shopping:  .venv/bin/python examples/step5_demo.py"""

from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.adapters.memory.sample_metro import HOME
from pantry_agent.core.domain.pantry import PantryItem, PantrySource
from pantry_agent.core.domain.quantities import Quantity, Unit
from pantry_agent.core.service import plan_shopping, suggest_recipes

USER = "demo-user"


def main() -> None:
    ports = sample_ports()
    ports.pantry.save(
        USER,
        [
            PantryItem(
                ingredient_id="ing:chicken_thigh",
                quantity=Quantity(amount=2, unit=Unit.LB),
                source=PantrySource.CHAT,
            ),
            PantryItem(ingredient_id="ing:garlic", source=PantrySource.CHAT),
        ],
    )
    names = {i: ing.name for i, ing in ports.catalog.ontology().items()}

    matches = suggest_recipes(ports, USER)
    print("Recipes you're closest to:")
    for m in matches:
        print(f"  {m.gap.coverage:>4.0%}  {m.recipe.title}  ({len(m.gap.to_buy)} to buy)")

    chosen = matches[0].recipe
    plan = plan_shopping(ports, USER, [chosen.id], HOME)
    print(f"\nShopping for {chosen.title}:")
    for option in plan.trips.options:
        p = option.plan
        print(f"\n  {', '.join(option.labels).upper()}")
        print(
            f"  {p.fulfillment} {' -> '.join(p.stores)}: {p.travel_min:.0f} min travel,"
            f" ${p.price}, {p.p_all_essentials:.0%} sure"
        )
        for item in p.purchases:
            print(f"    {item.choice.product.name} at {item.store_id}")
    for ingredient_id, minutes in plan.trips.detours.items():
        print(f"\n  Add {minutes:.0f} min of travel to also get {names[ingredient_id]}?")


if __name__ == "__main__":
    main()
