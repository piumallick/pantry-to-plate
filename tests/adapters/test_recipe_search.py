from dataclasses import replace

import pytest

from pantry_agent.adapters.databricks.recipe_search import AISearchRecipes, recipe_rows
from pantry_agent.adapters.memory import sample_metro as data
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.core.service import search_recipes, suggest_recipes

ONTOLOGY = sample_ports().catalog.ontology()


class Index:
    def __init__(self, ids=(), error=None):
        self.ids, self.error, self.asked = ids, error, None

    def similarity_search(self, **kwargs):
        self.asked = kwargs
        if self.error:
            raise self.error
        return {
            "manifest": {"columns": [{"name": "recipe_id"}, {"name": "score"}]},
            "result": {"data_array": [[i, 0.5] for i in self.ids]},
        }


def mains():
    return [r for r in data.RECIPES if not r.is_side]


def test_index_rows_hold_main_dishes_with_ingredient_names():
    rows = recipe_rows(data.RECIPES, ONTOLOGY)
    assert [r["recipe_id"] for r in rows] == [r.id for r in mains()]
    assert all("Ingredients: " in r["text"] for r in rows)


def test_ids_are_read_from_the_reply():
    index = Index(["rcp:a", "rcp:b"])
    assert AISearchRecipes(index).search("creamy", 20) == ["rcp:a", "rcp:b"]
    assert index.asked["query_text"] == "creamy" and index.asked["num_results"] == 20


def test_a_failing_search_is_unavailable_not_empty():
    assert AISearchRecipes(Index(error=TimeoutError())).search("creamy", 20) is None


@pytest.mark.parametrize("craving", ["", "creamy"])
def test_no_narrowing_without_a_craving_or_a_search(craving):
    ports = sample_ports()
    if craving:
        ports = replace(ports, search=None)
    assert search_recipes(ports, craving) is None


def test_search_narrows_and_unknown_ids_are_ignored():
    wanted = mains()[-1].id
    matches = suggest_recipes(sample_ports(), "someone", only=[wanted, "rcp:not_ours"])
    assert [m.recipe.id for m in matches] == [wanted]
