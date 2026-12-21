"""Recipe search by meaning with OpenAI embeddings, held in memory.

Recipes and the few words the user fancies become vectors, and the closest
recipes win. Only those words and recipe text are sent. It only narrows the
list: allergy, time and pantry rules are applied afterwards, as always.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Sequence

import httpx

from pantry_agent.adapters.databricks.recipe_search import recipe_rows
from pantry_agent.core.domain.ontology import Ontology
from pantry_agent.core.domain.recipes import Recipe

log = logging.getLogger(__name__)

DEFAULT_MODEL = "text-embedding-3-small"
# Cosine similarity. A recipe must reach MIN_SCORE, and come close to the best one.
MIN_SCORE = 0.25
NEAR_BEST = 0.75


class EmbeddingSearch:
    def __init__(
        self,
        recipes: Callable[[], Sequence[Recipe]],
        ontology: Ontology,
        api_key: str,
        *,
        model: str = DEFAULT_MODEL,
        timeout_s: float = 20,
        transport: httpx.BaseTransport | None = None,  # tests plug a fake in here
    ) -> None:
        self._recipes, self._ontology, self._model = recipes, ontology, model
        self._http = httpx.Client(
            base_url="https://api.openai.com/v1",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout_s,
            transport=transport,
        )
        self._known: dict[str, list[float]] = {}  # recipe text -> vector

    def search(self, text: str, limit: int) -> list[str] | None:
        try:
            scored = self.scores(text)
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as error:
            # Type only: the message may quote what the user typed.
            log.warning("Recipe search failed (%s)", type(error).__name__)
            return None
        if not scored:
            return []
        cutoff = max(MIN_SCORE, scored[0][0] * NEAR_BEST)
        return [recipe_id for score, recipe_id in scored if score >= cutoff][:limit]

    def scores(self, text: str) -> list[tuple[float, str]]:
        """(similarity, recipe id), best first."""
        rows = recipe_rows(self._recipes(), self._ontology)
        # Embed each recipe once; approved ones are picked up as they appear.
        new = [r["text"] for r in rows if r["text"] not in self._known]
        if new:
            self._known.update(zip(new, self._embed(new), strict=True))
        asked = self._embed([text])[0]
        return sorted(
            ((_cosine(asked, self._known[r["text"]]), r["recipe_id"]) for r in rows),
            reverse=True,
        )

    def _embed(self, texts: list[str]) -> list[list[float]]:
        response = self._http.post("/embeddings", json={"model": self._model, "input": texts})
        response.raise_for_status()
        data = sorted(response.json()["data"], key=lambda d: d["index"])
        return [d["embedding"] for d in data]


def _cosine(a: list[float], b: list[float]) -> float:
    size = math.hypot(*a) * math.hypot(*b)
    return sum(x * y for x, y in zip(a, b, strict=True)) / size if size else 0.0
