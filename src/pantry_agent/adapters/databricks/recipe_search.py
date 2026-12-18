"""Recipe search by meaning with Databricks AI Search (formerly Vector Search).

NOT YET RUN AGAINST A WORKSPACE. The index holds one row per main dish; we read
back only the ids.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence

from pantry_agent.core.domain.ontology import Ontology
from pantry_agent.core.domain.recipes import Recipe

log = logging.getLogger(__name__)


def recipe_rows(recipes: Sequence[Recipe], ontology: Ontology) -> list[dict]:
    """What gets indexed: the title and ingredient names. Sides are left out."""
    rows = []
    for recipe in recipes:
        if recipe.is_side:
            continue
        names = ", ".join(
            ontology[i.ingredient_id].name
            for i in recipe.ingredients
            if i.ingredient_id in ontology
        )
        text = f"{recipe.title}. Ingredients: {names}. Ready in {recipe.time_min} minutes."
        rows.append({"recipe_id": recipe.id, "text": text})
    return rows


class AISearchRecipes:
    def __init__(self, index) -> None:
        self._index = index

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> AISearchRecipes:
        from databricks.ai_search.client import AISearchClient

        host = env["DATABRICKS_HOST"]
        client = AISearchClient(
            workspace_url=host if host.startswith("https://") else f"https://{host}",
            service_principal_client_id=env["DATABRICKS_CLIENT_ID"],
            service_principal_client_secret=env["DATABRICKS_CLIENT_SECRET"],
        )
        return cls(client.get_index(index_name=env["PANTRY_SEARCH_INDEX"]))

    def search(self, text: str, limit: int) -> list[str] | None:
        try:
            reply = self._index.similarity_search(
                query_text=text, columns=["recipe_id"], num_results=limit, query_type="hybrid"
            )
            columns = [c["name"] for c in reply["manifest"]["columns"]]
            position = columns.index("recipe_id")
            return [row[position] for row in reply["result"].get("data_array", [])]
        except Exception as error:  # the SDK's error types aren't documented
            # Type only: the message may quote what the user typed.
            log.warning("Recipe search failed (%s)", type(error).__name__)
            return None
