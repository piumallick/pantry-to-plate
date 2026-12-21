"""The two things the agent asks the core to do: suggest recipes, and plan the shopping.

Fetches data through the ports, then hands it to the pure domain functions.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace

from pantry_agent.core.domain.gap import GapReport, GapStatus, analyze_gap
from pantry_agent.core.domain.ontology import Ontology, lineage
from pantry_agent.core.domain.optimizer import EstimatedMinutes, TripResult, plan_trips
from pantry_agent.core.domain.pantry import PantryItem
from pantry_agent.core.domain.recipes import Recipe
from pantry_agent.core.domain.recommend import (
    RecipeMatch,
    is_safe,
    is_safe_ingredient,
    recommend_recipes,
)
from pantry_agent.core.domain.sourcing import Offer, SourcedNeed, source_needs
from pantry_agent.core.domain.substitutions import Substitution, pantry_substitutes
from pantry_agent.core.ports import Channel, GeoPoint, Ports
from pantry_agent.core.recipe_writer import suits
from pantry_agent.core.review import Status

NEAREST_STORES = 10
# More than we show: allergen and time filters remove some.
SEARCH_LIMIT = 20


@dataclass(frozen=True)
class ShoppingPlan:
    gap: GapReport
    at_home_swaps: dict[str, Substitution]
    needs: tuple[SourcedNeed, ...]
    trips: TripResult
    times_estimated: bool = False


class UnsafeRecipeError(ValueError):
    """A recipe containing something the user must avoid was asked for."""


def _related(a: str, b: str, ontology: Ontology) -> bool:
    """Same ingredient, or one is a kind of the other."""
    return a in lineage(b, ontology) or b in lineage(a, ontology)


def safe_substitutions(ports: Ports, customer_ref: str) -> list[Substitution]:
    """Swaps this user allows and can safely eat."""
    profile = ports.profiles.get(customer_ref)
    if not profile.allow_substitutes:
        return []
    ontology = ports.catalog.ontology()
    return [
        s
        for s in ports.catalog.substitutions()
        if is_safe_ingredient(s.substitute_id, profile.avoid, ontology, profile.diet)
    ]


def safe_sides(ports: Ports, customer_ref: str, recipe_id: str | None) -> list[Recipe]:
    """Sides paired with the recipe; every catalog side if there is no recipe_id."""
    profile = ports.profiles.get(customer_ref)
    ontology = ports.catalog.ontology()
    if recipe_id is None:  # an AI-written main has no pairings
        sides = [r for r in ports.recipes.all() if r.is_side]
    else:
        sides = ports.recipes.sides(recipe_id)
    return [r for r in sides if is_safe(r, profile.avoid, ontology, profile.diet)]


def search_recipes(ports: Ports, craving: str) -> Sequence[str] | None:
    """Recipe ids that fit what the user fancies. None: nothing to narrow by."""
    if not craving or ports.search is None:
        return None
    found = ports.search.search(craving, SEARCH_LIMIT)
    if found is None:  # search is down: show recipes without narrowing
        return None
    found = list(found)
    if ports.review:  # the search index is built from the catalog, not from approvals
        ids_by_name = {
            name.lower(): i.id
            for i in ports.catalog.ontology().values()
            for name in (i.name, *i.synonyms)
        }
        found += [
            item.recipe.id
            for item in ports.review.items(Status.APPROVED)
            if item.recipe.id not in found and suits(craving, item.recipe, ids_by_name)
        ]
    return found


def suggest_recipes(
    ports: Ports,
    customer_ref: str,
    *,
    max_time_min: int | None = None,
    only: Collection[str] | None = None,
    recipes: Sequence[Recipe] | None = None,
    limit: int = 5,
) -> list[RecipeMatch]:
    """only: limit to these recipe ids. Ids we don't hold are ignored."""
    profile = ports.profiles.get(customer_ref)
    return recommend_recipes(
        [
            r
            for r in (ports.recipes.all() if recipes is None else recipes)
            if only is None or r.id in only
        ],
        ports.pantry.get(customer_ref),
        ports.catalog.ontology(),
        avoid=profile.avoid,
        max_time_min=max_time_min,
        servings=profile.household_size,
        out_of=profile.out_of,
        diet=profile.diet,
        limit=limit,
    )


def check_gap(
    ports: Ports,
    customer_ref: str,
    recipe_ids: Sequence[str],
    *,
    confirmed: Collection[str] = (),
    denied: Collection[str] = (),
    swapped: Collection[str] = (),
    extra: Sequence[Recipe] = (),
) -> tuple[list[PantryItem], GapReport]:
    """What's missing, taking the user's answers to "do you have this?" into account.

    confirmed: ingredient ids the user says they have enough of.
    denied:    ingredient ids they don't, so pantry entries for them are ignored.
    Returns the pantry actually used, and the gap.
    """
    profile = ports.profiles.get(customer_ref)
    ontology = ports.catalog.ontology()
    pantry = [
        item
        for item in ports.pantry.get(customer_ref)
        if not any(_related(item.ingredient_id, d, ontology) for d in denied)
    ]
    # extra: recipes held by the conversation rather than the catalog.
    held = {r.id: r for r in extra}
    recipes = [held.get(r) or ports.recipes.get(r) for r in recipe_ids]
    for recipe in recipes:
        if not is_safe(recipe, profile.avoid, ontology, profile.diet):
            raise UnsafeRecipeError(recipe.id)

    gap = analyze_gap(
        recipes, pantry, ontology, servings=profile.household_size, out_of=profile.out_of
    )
    lines = tuple(
        replace(line, status=GapStatus.HAVE, missing=None, note="")
        if (line.status is GapStatus.CHECK or line.must_buy) and line.ingredient_id in confirmed
        else replace(line, status=GapStatus.HAVE, missing=None, note="using a swap from home")
        if line.must_buy and line.ingredient_id in swapped
        else line
        for line in gap.lines
    )
    return pantry, GapReport(lines)


def plan_shopping(
    ports: Ports,
    customer_ref: str,
    recipe_ids: Sequence[str],
    origin: GeoPoint,
    *,
    confirmed: Collection[str] = (),
    denied: Collection[str] = (),
    swapped: Collection[str] = (),
    extra: Sequence[Recipe] = (),
) -> ShoppingPlan:
    pantry, gap = check_gap(
        ports,
        customer_ref,
        recipe_ids,
        confirmed=confirmed,
        denied=denied,
        swapped=swapped,
        extra=extra,
    )
    profile = ports.profiles.get(customer_ref)
    ontology = ports.catalog.ontology()
    swaps = safe_substitutions(ports, customer_ref)
    at_home = pantry_substitutes(gap, pantry, swaps, ontology)
    if not gap.to_buy:
        return ShoppingPlan(gap, at_home, (), TripResult((), (), {}))

    products = [
        p
        for p in ports.catalog.products()
        if is_safe_ingredient(p.ingredient_id, profile.avoid, ontology, profile.diet)
    ]
    stores = ports.stores.nearby(origin, NEAREST_STORES)

    def source(channel: Channel) -> tuple[SourcedNeed, ...]:
        ids, skus = [s.id for s in stores], [p.sku for p in products]
        prices = ports.prices.prices(ids, skus, channel)
        offers = [
            Offer(
                store_id=a.store_id,
                sku=a.sku,
                price=prices[(a.store_id, a.sku)],
                p_available=a.p_available,
                as_of=a.as_of,
                basis=a.basis,
            )
            for a in ports.availability.availability(ids, skus, channel)
            if (a.store_id, a.sku) in prices  # no price, no offer
        ]
        return source_needs(
            gap, products, offers, ontology, avoid=profile.avoid, substitutions=swaps
        )

    in_store = source(Channel.IN_STORE)
    travel = ports.travel.minutes(origin, stores, profile.travel_mode)
    trips = plan_trips(
        in_store,
        travel,
        profile.trip,
        online=ports.orders.options(stores),
        online_needs=source(Channel.ONLINE),
    )
    estimated = isinstance(travel, EstimatedMinutes)
    return ShoppingPlan(gap, at_home, in_store, trips, estimated)
