from pathlib import Path

import pytest

import pantry_agent.core
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.adapters.memory.sample_metro import HOME
from pantry_agent.core.domain.ingredients import Allergen
from pantry_agent.core.domain.pantry import PantryItem, PantrySource
from pantry_agent.core.ports import UserProfile
from pantry_agent.core.service import UnsafeRecipeError, plan_shopping, suggest_recipes

USER = "cust-1"


def ports_with(*ingredients, **profile):
    ports = sample_ports()
    ports.pantry.save(
        USER, [PantryItem(ingredient_id=f"ing:{i}", source=PantrySource.CHAT) for i in ingredients]
    )
    ports.profiles.profiles[USER] = UserProfile(**profile)
    return ports


def test_recipes_are_ranked_by_what_is_on_hand():
    ports = ports_with("spaghetti", "tomato", "garlic")
    assert suggest_recipes(ports, USER)[0].recipe.id == "rcp:tomato_spaghetti"


def test_allergen_recipes_are_never_suggested_or_planned():
    ports = ports_with("spaghetti", "peanut_butter", "garlic", avoid={Allergen.PEANUT})
    assert "rcp:peanut_noodles" not in [m.recipe.id for m in suggest_recipes(ports, USER)]
    with pytest.raises(UnsafeRecipeError):
        plan_shopping(ports, USER, ["rcp:peanut_noodles"], HOME)


def test_everything_on_hand_means_no_trip():
    ports = ports_with("spaghetti", "tomato", "garlic")
    plan = plan_shopping(ports, USER, ["rcp:tomato_spaghetti"], HOME)
    assert plan.trips.options == ()


def test_plan_covers_every_missing_essential():
    plan = plan_shopping(ports_with(), USER, ["rcp:saffron_chicken_rice"], HOME)
    best = next(o.plan for o in plan.trips.options if "recommended" in o.labels)
    essentials = {line.ingredient_id for line in plan.gap.to_buy if line.essential}
    assert essentials <= {p.ingredient_id for p in best.purchases}
    assert all(p.choice.offer.basis == "snapshot" for p in best.purchases)


def test_substitutes_can_be_switched_off_in_the_profile():
    plan = plan_shopping(
        ports_with(allow_substitutes=False), USER, ["rcp:saffron_chicken_rice"], HOME
    )
    assert not any(c.substitution for n in plan.needs for c in n.by_store.values())


def test_core_never_imports_adapters():
    root = Path(pantry_agent.core.__file__).parent
    offenders = [p.name for p in root.rglob("*.py") if "pantry_agent.adapters" in p.read_text()]
    assert offenders == []
