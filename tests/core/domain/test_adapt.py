from pantry_agent.adapters.memory.sample_metro import INGREDIENTS, RECIPES, SUBSTITUTIONS
from pantry_agent.core.domain.adapt import adapt_recipe, swap_texts
from pantry_agent.core.domain.ingredients import Allergen
from pantry_agent.core.domain.recipes import RecipeSource
from pantry_agent.core.domain.recommend import is_safe
from pantry_agent.core.domain.substitutions import Substitution

ONTOLOGY = {i.id: i for i in INGREDIENTS}
RECIPE = {r.id: r for r in RECIPES}
MILK = {Allergen.MILK}


def adapt(recipe_id, avoid=MILK, substitutions=SUBSTITUTIONS):
    return adapt_recipe(RECIPE[recipe_id], avoid, ONTOLOGY, substitutions)


def test_a_cake_is_rewritten_without_milk():
    adapted = adapt("rcp:pineapple_upside_down_cake")
    assert swap_texts(adapted.swaps, ONTOLOGY) == [
        "butter → cooking oil",
        "milk → coconut milk",
    ]
    assert is_safe(adapted.recipe, MILK, ONTOLOGY)
    assert adapted.recipe.id == "rcp:pineapple_upside_down_cake_adapted"
    assert adapted.recipe.source is RecipeSource.ADAPTED
    assert adapted.original_id == "rcp:pineapple_upside_down_cake"


def test_the_original_recipe_is_not_changed():
    before = RECIPE["rcp:french_toast"]
    adapt("rcp:french_toast")
    assert RECIPE["rcp:french_toast"] == before
    assert not is_safe(before, MILK, ONTOLOGY)


def test_amounts_follow_the_swap_ratio():
    adapted = adapt("rcp:pineapple_upside_down_cake")
    oil = next(i for i in adapted.recipe.ingredients if i.ingredient_id == "ing:oil")
    assert (oil.quantity.amount, oil.quantity.unit.value) == (0.375, "cup")  # 0.5 cup butter


def test_the_method_says_what_changed():
    adapted = adapt("rcp:french_toast")
    assert adapted.recipe.steps[0].startswith("Before you start")
    assert "milk → coconut milk" in adapted.recipe.steps[0]
    assert adapted.recipe.steps[1:] == RECIPE["rcp:french_toast"].steps


def test_a_garnish_is_left_out_when_there_is_no_swap():
    adapted = adapt("rcp:beef_tacos")
    assert swap_texts(adapted.swaps, ONTOLOGY) == ["leave out cheddar cheese"]
    assert "ing:cheese" not in {i.ingredient_id for i in adapted.recipe.ingredients}


def test_a_recipe_that_needs_the_allergen_cannot_be_adapted():
    assert adapt("rcp:bean_quesadillas") is None  # the cheese is essential and has no swap
    assert adapt("rcp:peanut_noodles", {Allergen.PEANUT}) is None


def test_a_safe_recipe_is_not_adapted():
    assert adapt("rcp:tomato_spaghetti") is None
    assert adapt("rcp:pineapple_upside_down_cake", set()) is None


def test_a_swap_with_another_allergen_the_customer_avoids_is_not_used():
    almond = [Substitution(ingredient_id="ing:milk", substitute_id="ing:almond_milk", quality=0.9)]
    assert adapt("rcp:banana_oatmeal", {Allergen.MILK}, almond) is not None
    assert adapt("rcp:banana_oatmeal", {Allergen.MILK, Allergen.TREE_NUT}, almond) is None


def test_swaps_marked_for_allergies_only_are_still_usable_here():
    shrimp = adapt("rcp:shrimp_stir_fry", {Allergen.SHELLFISH})
    assert swap_texts(shrimp.swaps, ONTOLOGY) == ["shrimp → tofu"]


def test_swaps_that_land_on_one_ingredient_become_one_line():
    from pantry_agent.core.domain.quantities import Quantity, Unit
    from pantry_agent.core.domain.recipes import Recipe, RecipeIngredient

    cup = Quantity(amount=0.5, unit=Unit.CUP)
    recipe = Recipe(
        id="rcp:test_dish",
        title="Test dish",
        servings=4,
        time_min=10,
        ingredients=(
            RecipeIngredient(ingredient_id="ing:yogurt", quantity=cup),
            RecipeIngredient(ingredient_id="ing:cream", quantity=cup),
            RecipeIngredient(ingredient_id="ing:garlic"),
        ),
    )
    adapted = adapt_recipe(recipe, MILK, ONTOLOGY, SUBSTITUTIONS)
    coconut = [i for i in adapted.recipe.ingredients if i.ingredient_id == "ing:coconut_milk"]
    assert len(coconut) == 1 and coconut[0].quantity.amount == 1.0


def test_amounts_in_different_units_are_not_merged():
    from pantry_agent.core.domain.quantities import Quantity, Unit
    from pantry_agent.core.domain.recipes import Recipe, RecipeIngredient

    recipe = Recipe(
        id="rcp:test_dish",
        title="Test dish",
        servings=4,
        time_min=10,
        ingredients=(
            RecipeIngredient(
                ingredient_id="ing:yogurt", quantity=Quantity(amount=1, unit=Unit.CUP)
            ),
            RecipeIngredient(ingredient_id="ing:milk", quantity=Quantity(amount=2, unit=Unit.TBSP)),
        ),
    )
    adapted = adapt_recipe(recipe, MILK, ONTOLOGY, SUBSTITUTIONS)
    amounts = [str(i.quantity) for i in adapted.recipe.ingredients]
    assert amounts == ["1 cup", "2 tbsp"]
