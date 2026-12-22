"""Score collection search on the fixed query set, with the plain keyword baseline.

    python examples/score_retrieval.py collection.jsonl [queries.json]

collection.jsonl is what `python -m pantry_agent.adapters.wikibooks` writes. This needs no
Databricks: it shows the number the hosted index (deploy/databricks/retrieval_eval.py) must beat.
"""

from __future__ import annotations

import json
import sys

from pantry_agent.adapters.memory.keyword_collection import KeywordCollection
from pantry_agent.core import retrieval_eval

QUERIES = "tests/data/retrieval_queries.json"


def main(argv: list[str]) -> None:
    if not argv:
        sys.exit(__doc__)
    with open(argv[0], encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    with open(argv[1] if len(argv) > 1 else QUERIES, encoding="utf-8") as handle:
        queries = retrieval_eval.load(json.load(handle))
    print(retrieval_eval.report(retrieval_eval.score(KeywordCollection(rows).search, queries)))


if __name__ == "__main__":
    main(sys.argv[1:])
