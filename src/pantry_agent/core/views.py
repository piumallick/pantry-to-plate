"""Plain-JSON views of domain results, for graph state and (next step) A2UI screens."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from pantry_agent.core.domain.gap import GapLine
from pantry_agent.core.domain.ontology import Ontology
from pantry_agent.core.domain.quantities import Unit
from pantry_agent.core.domain.recipes import RecipeSource
from pantry_agent.core.domain.recommend import RecipeMatch
from pantry_agent.core.domain.substitutions import Substitution
from pantry_agent.core.orders import OrderDraft, OrderLine, Slot
from pantry_agent.core.service import ShoppingPlan


def pantry_row(ingredient_id: str, name: str, amount: float | None, unit: Unit | None) -> dict:
    return {
        "ingredient_id": ingredient_id,
        "name": name,
        "amount": amount,
        "unit": unit.value if unit and amount is not None else None,
    }


def recipe_card(match: RecipeMatch, ontology: Ontology) -> dict:
    card = {
        "id": match.recipe.id,
        "title": match.recipe.title,
        "image": match.recipe.image,
        "time_min": match.recipe.time_min,
        "coverage": round(match.gap.coverage, 2),
        "to_buy": len(match.gap.to_buy),
        "source": match.recipe.source.value,
        "steps": list(match.recipe.steps),
        "use_first": [ontology[i].name for i in match.use_first],
    }
    if match.recipe.source is RecipeSource.GENERATED:
        # Shown so the user can judge what the model wrote.
        card["ingredients"] = [
            f"{line.quantity} {ontology[line.ingredient_id].name}".replace(" each ", " ")
            if line.quantity
            else ontology[line.ingredient_id].name
            for line in match.recipe.ingredients
        ]
    return card


def check_row(line: GapLine, ontology: Ontology) -> dict:
    return {
        "ingredient_id": line.ingredient_id,
        "name": ontology[line.ingredient_id].name,
        "needed": str(line.needed) if line.needed else None,
        "why": line.note,
    }


def swap_row(ingredient_id: str, sub: Substitution, ontology: Ontology) -> dict:
    return {
        "ingredient_id": ingredient_id,
        "name": ontology[ingredient_id].name,
        "use": ontology[sub.substitute_id].name,
        "ratio": sub.ratio,
    }


def plan_options(
    shopping: ShoppingPlan,
    ontology: Ontology,
    store_names: dict[str, str],
    regular: Mapping[tuple[str, str], Decimal] | None = None,
) -> list[dict]:
    options = []
    for number, option in enumerate(shopping.trips.options, start=1):
        plan = option.plan
        options.append(
            {
                "id": f"opt{number}",
                "labels": list(option.labels),
                "fulfillment": plan.fulfillment.value,
                "stores": list(plan.stores),
                "store_names": [store_names[s] for s in plan.stores],
                "travel_min": round(plan.travel_min),
                "travel_estimated": shopping.times_estimated
                and plan.fulfillment.value != "delivery",
                "price": str(plan.price),
                "fee": str(plan.fee),
                "wait_hours": plan.wait_hours,
                "p_essentials": round(plan.p_all_essentials, 2),
                "items": [
                    {
                        "sku": p.choice.product.sku,
                        "name": p.choice.product.name,
                        "store_id": p.store_id,
                        "store_name": store_names[p.store_id],
                        "packs": p.choice.packs,
                        "unit_price": str(p.choice.offer.price),
                        "store_brand": p.choice.product.store_brand,
                        "was_price": str(was)
                        if (was := (regular or {}).get((p.store_id, p.choice.product.sku)))
                        else None,
                        "instead_of": ontology[p.ingredient_id].name
                        if p.choice.substitution
                        else None,
                    }
                    for p in plan.purchases
                ],
                "skipped": [ontology[i].name for i in plan.skipped],
            }
        )
    return options


def trip_summary(option: dict) -> str:
    guess = " (estimated)" if option.get("travel_estimated") else ""
    where = " then ".join(option["store_names"])
    lines = [f"{where}, about {option['travel_min']} min of travel{guess}."]
    for item in option["items"]:
        swap = f" (instead of {item['instead_of']})" if item["instead_of"] else ""
        own = " (store brand)" if item.get("store_brand") else ""
        lines.append(f"- {item['packs']} x {item['name']}{own} at {item['store_name']}{swap}")
    return "\n".join(lines)


def order_draft(customer_ref: str, option: dict, slot: Slot) -> OrderDraft:
    return OrderDraft(
        customer_ref=customer_ref,
        fulfillment=option["fulfillment"],
        store_id=option["stores"][0],
        slot_id=slot.id,
        slot_label=slot.label,
        fee=slot.fee,
        lines=tuple(
            OrderLine(
                sku=i["sku"], name=i["name"], packs=i["packs"], unit_price=Decimal(i["unit_price"])
            )
            for i in option["items"]
        ),
    )
