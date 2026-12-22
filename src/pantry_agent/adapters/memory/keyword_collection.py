"""A plain keyword (BM25) search over collection rows: a stand-in and a baseline.

Not used by the app. It lets the retrieval test set run anywhere, and gives AI Search a
number to beat: if the hosted index doesn't score above this, it isn't earning its keep.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence

from pantry_agent.core.ports import CollectionRecipe
from pantry_agent.core.recipe_writer import spelling

_WORD = re.compile(r"[a-z]+")


def _tokens(text: str) -> list[str]:
    # Crude plural folding, so "pancakes" finds "pancake".
    found = []
    for word in _WORD.findall(text.lower()):
        word = spelling(word)
        found.append(spelling(word[:-1] if len(word) > 3 and word.endswith("s") else word))
    return found


class KeywordCollection:
    def __init__(self, rows: Sequence[dict], k1: float = 1.5, b: float = 0.75) -> None:
        self._rows, self._k1, self._b = list(rows), k1, b
        # The title counts three times: a dish name matters more than a line in the method.
        self._docs = [Counter(_tokens(r["title"]) * 3 + _tokens(r["text"])) for r in self._rows]
        self._lengths = [sum(d.values()) for d in self._docs]
        self._average = sum(self._lengths) / max(len(self._docs), 1)
        frequency = Counter(w for d in self._docs for w in d)
        total = len(self._docs)
        self._idf = {w: math.log(1 + (total - n + 0.5) / (n + 0.5)) for w, n in frequency.items()}

    def search(self, text: str, limit: int) -> list[CollectionRecipe]:
        words = [w for w in _tokens(text) if w in self._idf]
        scored = []
        for index, doc in enumerate(self._docs):
            weight = self._k1 * (1 - self._b + self._b * self._lengths[index] / self._average)
            total = sum(
                self._idf[w] * doc[w] * (self._k1 + 1) / (doc[w] + weight)
                for w in words
                if w in doc
            )
            if total:
                scored.append((total, index))
        scored.sort(key=lambda pair: -pair[0])
        return [
            CollectionRecipe(
                title=self._rows[i]["title"],
                text=self._rows[i]["text"],
                source=self._rows[i].get("source", ""),
                license=self._rows[i].get("license", ""),
                url=self._rows[i].get("url", ""),
            )
            for _, i in scored[:limit]
        ]
