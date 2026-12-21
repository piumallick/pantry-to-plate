import json
from dataclasses import replace

import httpx

from pantry_agent.adapters.gateway.recipe_search import EmbeddingSearch
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.core import service


def search_with(handler):
    ports = sample_ports()
    return ports, EmbeddingSearch(
        ports.recipes.all,
        ports.catalog.ontology(),
        "test-key",
        transport=httpx.MockTransport(handler),
    )


def embeddings(sent):
    """Lassi and "a drink" point one way, everything else another."""

    def reply(request):
        texts = json.loads(request.content)["input"]
        sent.append(texts)
        data = [
            {"index": n, "embedding": [1, 0] if "lassi" in t.lower() or t == "a drink" else [0, 1]}
            for n, t in enumerate(texts)
        ]
        return httpx.Response(200, json={"data": data[::-1]})  # order isn't promised

    return reply


def test_the_closest_recipe_is_found_and_recipes_are_embedded_once():
    sent = []
    ports, search = search_with(embeddings(sent))
    first = search.search("a drink", 10)
    assert [ports.recipes.get(i).title for i in first] == ["Mango lassi"]
    assert search.search("a drink", 10) == first
    assert [len(texts) > 1 for texts in sent] == [True, False, False]


def test_nothing_close_finds_nothing():
    def reply(request):
        texts = json.loads(request.content)["input"]
        vector = [1, 0] if texts == ["car repair"] else [0, 1]
        return httpx.Response(
            200, json={"data": [{"index": n, "embedding": vector} for n in range(len(texts))]}
        )

    assert search_with(reply)[1].search("car repair", 10) == []


def test_a_failed_search_narrows_nothing():
    ports, search = search_with(lambda request: httpx.Response(500))
    assert search.search("a drink", 10) is None
    ports = replace(ports, search=search)
    assert service.search_recipes(ports, "a drink") is None
