import json

from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.adapters.memory.review import MemoryReviewQueue
from pantry_agent.core.llm_model import LLMModel
from pantry_agent.core.recipe_import import import_recipe
from pantry_agent.core.review import Status

TEXT = "Garlic butter toast. 2 tbsp butter, 1 clove garlic, a pinch of salt."


def run(reply, text=TEXT, url=""):
    class Chat:
        def complete(self, tier, system, user, image=None):
            return json.dumps(reply)

    ports = sample_ports()
    queue = MemoryReviewQueue()
    ports = type(ports)(**{**ports.__dict__, "review": queue})
    return import_recipe(LLMModel(Chat()), ports, text, url), queue


def recipe(*ingredients, title="Garlic butter toast"):
    rows = [
        {"name": n, "amount": a, "unit": u, "line": n, "essential": True} for n, a, u in ingredients
    ]
    return {"title": title, "servings": 2, "time_min": 10, "ingredients": rows}


def test_a_recipe_of_known_ingredients_waits_for_review():
    result, queue = run(
        recipe(("butter", 2, "tbsp"), ("garlic", 1, "clove"), ("salt", 1, "pinch")),
        url="https://example.com/toast",
    )
    assert result.status == "queued"
    [item] = queue.items(Status.PENDING)
    assert item.imported.source_url == "https://example.com/toast"
    assert not item.imported.warnings
    # Units we don't use lose the amount; the ingredient stays.
    assert [line.quantity is None for line in item.recipe.ingredients] == [False, True, True]


def test_one_unknown_ingredient_stops_the_import():
    result, queue = run(recipe(("butter", 2, "tbsp"), ("gochujang", 1, "tbsp")))
    assert result.status == "unknown_ingredients" and "gochujang" in result.message
    assert not queue.items(Status.PENDING)


def test_the_reviewer_is_warned_about_an_allergen_that_went_missing():
    _, queue = run(recipe(("salt", None, "")), text="Toast with sesame seeds and salt")
    [item] = queue.items(Status.PENDING)
    assert any("sesame" in w for w in item.imported.warnings)


def test_coconut_milk_is_not_reported_as_milk():
    _, queue = run(recipe(("coconut milk", 1, "cup")), text="1 cup coconut milk, warmed gently")
    assert not queue.items(Status.PENDING)[0].imported.warnings


def test_a_repeated_ingredient_becomes_one_line():
    _, queue = run(recipe(("butter", 2, "tbsp"), ("butter", 1, "tbsp")))
    [line] = queue.items(Status.PENDING)[0].recipe.ingredients
    assert line.quantity is None


def test_text_without_a_recipe():
    assert run({"title": None})[0].status == "not_a_recipe"


def test_a_dish_we_already_have_is_not_added_again():
    result, queue = run(recipe(("butter", 1, "tbsp"), title="Mango lassi"))
    assert result.status == "duplicate" and not queue.items(Status.PENDING)


def test_water_is_not_something_to_shop_for():
    result, queue = run(recipe(("rice", 1, "cup"), ("Water", 2, "cup"), title="Plain rice pot"))
    assert result.status == "queued"
    assert [line.ingredient_id for line in queue.items(Status.PENDING)[0].recipe.ingredients] == [
        "ing:rice"
    ]


def test_vague_ingredients_carry_every_likely_allergen():
    ontology = sample_ports().catalog.ontology()
    assert {"milk", "soy", "tree_nut"} <= set(ontology["ing:dairy_free_yogurt"].allergens)
    assert {"milk", "egg", "soy", "peanut", "tree_nut", "wheat"} <= set(
        ontology["ing:protein_powder"].allergens
    )
    assert ontology["ing:almond_milk"].allergens == {"tree_nut"}
