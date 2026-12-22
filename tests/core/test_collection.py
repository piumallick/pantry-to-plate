import json

from pantry_agent.adapters.databricks.external_recipes import AISearchCollection
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.adapters.memory.review import MemoryReviewQueue
from pantry_agent.core.collection import find_in_collection
from pantry_agent.core.llm_model import LLMModel
from pantry_agent.core.ports import CollectionRecipe
from pantry_agent.core.review import Status

DISH = CollectionRecipe(
    title="Garlic butter toast",
    text="Garlic butter toast. 2 tbsp butter, 1 clove garlic, a pinch of salt.",
    source="Open Recipes",
    license="CC BY 4.0",
    url="https://example.com/toast",
)


class Collection:
    def __init__(self, *found):
        self.found, self.asked = list(found), []

    def search(self, text, limit):
        self.asked.append((text, limit))
        return self.found


def model(*ingredients):
    rows = [{"name": n, "amount": a, "unit": u, "line": n} for n, a, u in ingredients]
    reply = {"title": "Garlic butter toast", "servings": 2, "time_min": 10, "ingredients": rows}

    class Chat:
        def complete(self, tier, system, user, image=None):
            return json.dumps(reply)

    return LLMModel(Chat())


KNOWN = (("butter", 2, "tbsp"), ("garlic", 1, "clove"), ("salt", None, ""))


def ports(collection):
    base = sample_ports()
    return type(base)(**{**base.__dict__, "collection": collection, "review": MemoryReviewQueue()})


def test_off_without_a_collection():
    assert find_in_collection(model(*KNOWN), ports(None), "garlic butter toast") is None


def test_a_matching_dish_is_read_credited_and_never_trusted_blindly():
    got = find_in_collection(model(*KNOWN), ports(Collection(DISH)), "garlic butter toast")
    assert got and got.recipe.source.value == "collection"
    assert "Open Recipes" in got.recipe.credit and "CC BY 4.0" in got.recipe.credit
    assert got.imported.from_collection == "Open Recipes"
    assert got.imported.source_url == "https://example.com/toast"


def test_the_nearest_guess_is_not_the_dish():
    other = CollectionRecipe(title="Chocolate cake", text="Chocolate cake. 1 egg.")
    assert (
        find_in_collection(model(*KNOWN), ports(Collection(other)), "garlic butter toast") is None
    )


def test_an_unknown_ingredient_means_it_is_not_used():
    unknown = (*KNOWN, ("gochujang", 1, "tbsp"))
    assert (
        find_in_collection(model(*unknown), ports(Collection(DISH)), "garlic butter toast") is None
    )


def test_the_search_failing_is_the_same_as_finding_nothing():
    assert find_in_collection(model(*KNOWN), ports(Collection()), "garlic butter toast") is None


class Index:
    def __init__(self, rows=(), error=None):
        self.rows, self.error, self.asked = rows, error, None

    def similarity_search(self, **kwargs):
        self.asked = kwargs
        if self.error:
            raise self.error
        names = ["recipe_id", "title", "text", "source", "license", "url", "score"]
        return {
            "manifest": {"columns": [{"name": n} for n in names]},
            "result": {"data_array": self.rows},
        }


def test_the_index_rows_become_collection_recipes():
    index = Index([["r1", "Toast", "Toast. 1 egg.", "Open", "CC0", None, 0.9]])
    [found] = AISearchCollection(index).search("toast", 3)
    assert (found.title, found.source, found.license, found.url) == ("Toast", "Open", "CC0", "")
    assert index.asked["num_results"] == 3 and "text" in index.asked["columns"]


def test_rows_without_a_title_or_text_are_dropped():
    index = Index([["r1", "", "x", "", "", "", 0.1], ["r2", "Toast", "", "", "", "", 0.1]])
    assert AISearchCollection(index).search("toast", 3) == []


def test_a_failing_index_returns_none_and_logs_only_the_error_type(caplog):
    index = Index(error=RuntimeError("secret words the user typed"))
    assert AISearchCollection(index).search("toast", 3) is None
    assert "secret words" not in caplog.text


def test_the_review_queue_keeps_where_it_came_from():
    p = ports(Collection(DISH))
    got = find_in_collection(model(*KNOWN), p, "garlic butter toast")
    p.review.submit("k", got.recipe, got.takes_sides, got.imported)
    [item] = p.review.items(Status.PENDING)
    assert item.imported.from_collection == "Open Recipes"


def test_another_spelling_of_the_dish_word_is_the_same_dish():
    from pantry_agent.core.recipe_writer import title_fits

    assert title_fits("biriyani", "Chicken Biryani") and title_fits("lasagne", "Basic Lasagna")
    # Loose matching would accept this one; it is a different dish.
    assert not title_fits("chicken masala", "Chicken Marsala")


def test_the_closest_title_is_read_first_not_the_first_result():
    from pantry_agent.core.recipe_writer import extra_words

    far = CollectionRecipe(title="Hummus with Sprouted Chickpea", text="x")
    near = CollectionRecipe(
        title="Hummus I", text="Garlic butter toast. 2 tbsp butter, 1 clove garlic"
    )
    assert extra_words("hummus", near.title) < extra_words("hummus", far.title)
    asked = []

    class Reads:
        def read_recipe(self, text, known):
            asked.append(text)
            return None

    find_in_collection(Reads(), ports(Collection(far, near)), "hummus")
    assert asked[0] == near.text


def test_at_most_a_few_candidates_are_read():
    many = [CollectionRecipe(title=f"Hummus {n}", text=str(n)) for n in range(6)]
    asked = []

    class Reads:
        def read_recipe(self, text, known):
            asked.append(text)
            return None

    find_in_collection(Reads(), ports(Collection(*many)), "hummus")
    assert len(asked) == 3


def test_a_spelling_that_ends_in_s_is_still_matched():
    from pantry_agent.core.recipe_writer import title_fits

    assert title_fits("hummous", "Hummus I")
