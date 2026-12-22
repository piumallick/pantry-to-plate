"""A licensed recipe collection held in a Databricks AI Search index.

Off unless PANTRY_COLLECTION_INDEX is set. The index is built from a table you load
yourself (see deploy/databricks/collection_index.py); this app never fetches recipes
from the web. Anything missing from a row is left blank. NOT YET RUN on a workspace.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from pantry_agent.core.ports import CollectionRecipe

log = logging.getLogger(__name__)

COLUMNS = ["recipe_id", "title", "text", "source", "license", "url"]


class AISearchCollection:
    def __init__(self, index) -> None:
        self._index = index

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> AISearchCollection:
        from databricks.ai_search.client import AISearchClient

        host = env["DATABRICKS_HOST"]
        client = AISearchClient(
            workspace_url=host if host.startswith("https://") else f"https://{host}",
            service_principal_client_id=env["DATABRICKS_CLIENT_ID"],
            service_principal_client_secret=env["DATABRICKS_CLIENT_SECRET"],
        )
        return cls(client.get_index(index_name=env["PANTRY_COLLECTION_INDEX"]))

    def search(self, text: str, limit: int) -> list[CollectionRecipe] | None:
        try:
            reply = self._index.similarity_search(
                query_text=text, columns=COLUMNS, num_results=limit, query_type="hybrid"
            )
            names = [c["name"] for c in reply["manifest"]["columns"]]
            rows = [dict(zip(names, row, strict=False)) for row in reply["result"]["data_array"]]
        except Exception as error:  # the search must never break the chat
            # Type only: the message may quote what the user typed.
            log.warning("Recipe collection search failed (%s)", type(error).__name__)
            return None
        return [
            CollectionRecipe(
                title=str(row.get("title") or ""),
                text=str(row.get("text") or ""),
                source=str(row.get("source") or ""),
                license=str(row.get("license") or ""),
                url=str(row.get("url") or ""),
            )
            for row in rows
            if row.get("title") and row.get("text")
        ]
