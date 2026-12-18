"""Plan the shopping trip for step 3's recipe:  .venv/bin/python examples/step4_demo.py"""

from step3_demo import OFFERS, ONTOLOGY, PANTRY, PRODUCTS, RECIPE

from pantry_agent.core.domain.gap import analyze_gap
from pantry_agent.core.domain.optimizer import HOME, plan_trips
from pantry_agent.core.domain.sourcing import source_needs

TRAVEL = {(HOME, "Elm St"): 5, (HOME, "Northgate"): 18, ("Elm St", "Northgate"): 15}


def name(ingredient_id: str) -> str:
    return ONTOLOGY[ingredient_id].name


def main() -> None:
    report = analyze_gap([RECIPE], PANTRY, ONTOLOGY)
    needs = source_needs(report, PRODUCTS, OFFERS, ONTOLOGY)
    result = plan_trips(needs, TRAVEL)

    for option in result.options:
        plan = option.plan
        print(f"{', '.join(option.labels).upper()}")
        print(
            f"  {' -> '.join(plan.stores) or 'no trip'}: {plan.travel_min:.0f} min,"
            f" ${plan.price}, {plan.p_all_essentials:.0%} sure of the essentials"
        )
        for p in plan.purchases:
            print(f"    {name(p.ingredient_id)} at {p.store_id} ({p.p_found:.0%})")
        for ingredient_id in plan.skipped:
            print(f"    skips {name(ingredient_id)}")
    for ingredient_id, minutes in result.detours.items():
        print(f"\nAdd {minutes:.0f} min of travel to also get {name(ingredient_id)}?")


if __name__ == "__main__":
    main()
