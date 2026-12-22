"""Plain-JSON views of domain results, for graph state and (next step) A2UI screens."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from pantry_agent.core.domain.adapt import Adaptation, swap_texts
from pantry_agent.core.domain.gap import GapLine
from pantry_agent.core.domain.ontology import Ontology
from pantry_agent.core.domain.quantities import Unit
from pantry_agent.core.domain.recipes import Recipe, RecipeSource
from pantry_agent.core.domain.recommend import RecipeMatch
from pantry_agent.core.domain.substitutions import Substitution
from pantry_agent.core.orders import OrderDraft, OrderLine, Slot
from pantry_agent.core.service import Blocked, ShoppingPlan, carried


def pantry_row(ingredient_id: str, name: str, amount: float | None, unit: Unit | None) -> dict:
    return {
        "ingredient_id": ingredient_id,
        "name": name,
        "amount": amount,
        "unit": unit.value if unit and amount is not None else None,
    }


def _scaled(quantity, scale: float):
    if scale == 1.0:
        return quantity
    return quantity.model_copy(update={"amount": round(quantity.amount * scale, 2)})


def recipe_card(
    match: RecipeMatch,
    ontology: Ontology,
    adaptation: Adaptation | None = None,
    *,
    ai_written: bool = False,
    cooking_for: int | None = None,
) -> dict:
    card = {
        "id": match.recipe.id,
        "title": match.recipe.title,
        "image": match.recipe.image,
        "time_min": match.recipe.time_min,
        "servings": match.recipe.servings,  # what the method is written for
        "cooking_for": cooking_for,  # the household; the shopping list is scaled to it
        "coverage": round(match.gap.coverage, 2),
        "to_buy": len(match.gap.to_buy),
        "source": match.recipe.source.value,
        "steps": list(match.recipe.steps),
        "use_first": [ontology[i].name for i in match.use_first],
    }
    if adaptation:
        card["swaps"] = swap_texts(adaptation.swaps, ontology)
        card["ai_written"] = ai_written  # the dish the swaps were made to was written by AI
    if match.recipe.credit:
        card["credit"] = match.recipe.credit
    if match.recipe.source in (
        RecipeSource.GENERATED,
        RecipeSource.ADAPTED,
        RecipeSource.COLLECTION,
    ):
        # Shown so the user can judge what the model wrote, or what was swapped.
        scale = cooking_for / match.recipe.servings if cooking_for else 1.0
        card["ingredients"] = [
            f"{_scaled(line.quantity, scale)} {ontology[line.ingredient_id].name}".replace(
                " each ", " "
            )
            if line.quantity
            else ontology[line.ingredient_id].name
            for line in match.recipe.ingredients
        ]
    return card


def adapted_entry(recipe: Recipe, adaptation: Adaptation) -> dict:
    """What the conversation keeps about an adapted recipe, as plain JSON."""
    return {
        "recipe": recipe.model_dump(mode="json"),
        "original_id": adaptation.original_id,
        "swaps": [[s.ingredient_id, s.substitute_id] for s in adaptation.swaps],
    }


def blocked_row(blocked: Blocked, ontology: Ontology) -> dict:
    """A recipe an allergy hides: what the customer is shown before they can ignore it."""
    words = [a.value.replace("_", " ") for a in blocked.allergens]
    return {
        "id": blocked.recipe.id,
        "title": blocked.recipe.title,
        "allergen_ids": [a.value for a in blocked.allergens],
        "allergens": ", ".join(words),
        "ingredients": [
            ontology[line.ingredient_id].name
            for line in blocked.recipe.ingredients
            if carried(line.ingredient_id, blocked.allergens, ontology)
        ],
    }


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
    for store in option["store_names"]:  # in the order they're visited
        lines.append(f"\n{store}")
        bought: dict[str, list[dict]] = {}  # one line per product, however many dishes need it
        for item in option["items"]:
            if item["store_name"] == store:
                bought.setdefault(item["sku"], []).append(item)
        if not bought:
            # A stop with nothing assigned is there in case a shelf is empty elsewhere.
            lines.append("- Backup stop: only if something was missing elsewhere")
        for same in bought.values():
            packs = sum(i["packs"] for i in same)
            own = " (store brand)" if same[0].get("store_brand") else ""
            swaps = [i["instead_of"] for i in same if i["instead_of"]]
            some = "" if len(swaps) == len(same) else "partly "
            swap = f" ({some}instead of {', '.join(swaps)})" if swaps else ""
            lines.append(f"- {packs} x {same[0]['name']}{own}{swap}")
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
