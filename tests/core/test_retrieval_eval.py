import json
from pathlib import Path

from pantry_agent.adapters.memory.keyword_collection import KeywordCollection
from pantry_agent.core import retrieval_eval
from pantry_agent.core.ports import CollectionRecipe

ROWS = [
    {"title": "Pad Thai", "text": "Pad Thai\nIngredients:\nrice noodles\ntofu", "source": "s"},
    {"title": "Pad Thai Sauce", "text": "Pad Thai Sauce\nIngredients:\ntamarind"},
    {"title": "Blueberry Pancakes", "text": "Blueberry Pancakes\nIngredients:\nflour\nblueberries"},
    {"title": "Hummus I", "text": "Hummus I\nIngredients:\nchickpeas\ntahini"},
]


def queries(*rows):
    return retrieval_eval.load(rows)


def fixed(*titles):
    return lambda text, limit: [CollectionRecipe(title=t, text="x") for t in titles][:limit]


def test_the_shipped_query_set_is_well_formed():
    path = Path(__file__).parents[1] / "data" / "retrieval_queries.json"
    rows = json.loads(path.read_text(encoding="utf-8"))
    assert {r["kind"] for r in rows} == {"exact", "reworded", "misspelt", "absent"}
    assert all(r.get("expect") for r in rows if r["kind"] != "absent")
    assert not any(r.get("expect") for r in rows if r["kind"] == "absent")


def test_a_hit_counts_by_rank():
    q = queries({"query": "Pad Thai", "kind": "exact", "expect": ["Pad Thai"]})
    first = retrieval_eval.score(fixed("Pad Thai", "Other"), q)
    third = retrieval_eval.score(fixed("A", "B", "Pad Thai"), q)
    assert first.found[1] == 1 and first.reciprocal_rank == 1
    assert third.found[1] == 0 and third.found[3] == 1 and round(third.reciprocal_rank, 2) == 0.33


def test_the_nearest_guess_is_found_but_not_accepted_by_the_app():
    q = queries({"query": "lasagne", "kind": "misspelt", "expect": ["Lasagne"]})
    s = retrieval_eval.score(fixed("Lasagne with Beans"), q)
    assert s.found[1] == 0 and s.accepted[1] == 1  # title_fits allows the extra words


def test_an_absent_dish_that_gets_accepted_is_a_false_accept():
    q = queries({"query": "tikka masala", "kind": "absent"})
    assert retrieval_eval.score(fixed("Chicken Tikka Masala"), q).false_accepts == 1
    assert retrieval_eval.score(fixed("Samosa"), q).false_accepts == 0


def test_a_failed_search_is_counted_and_scored_as_a_miss():
    q = queries({"query": "Pad Thai", "kind": "exact", "expect": ["Pad Thai"]})
    s = retrieval_eval.score(lambda text, limit: None, q)
    assert s.failed == 1 and s.found[5] == 0


def test_the_keyword_baseline_prefers_the_title_and_folds_plurals():
    search = KeywordCollection(ROWS).search
    assert search("pad thai", 1)[0].title == "Pad Thai"
    assert search("blueberry pancake", 1)[0].title == "Blueberry Pancakes"
    assert search("xylophone", 3) == []


def test_the_report_names_the_misses():
    q = queries({"query": "Pad Thai", "kind": "exact", "expect": ["Pad Thai"]})
    text = retrieval_eval.report(retrieval_eval.score(fixed("Samosa"), q))
    assert "MISS 'Pad Thai'" in text and "top 3" in text
