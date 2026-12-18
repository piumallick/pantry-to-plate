# Databricks notebook source
# Builds the recipe search index. NOT YET RUN. First: %pip install "<repo path>[search]"
# Re-run after recipes change.

# COMMAND ----------
from databricks.ai_search.client import AISearchClient

from pantry_agent.adapters.databricks.recipe_search import recipe_rows
from pantry_agent.adapters.memory import sample_metro as data
from pantry_agent.adapters.memory.repos import sample_ports

TABLE = "main.pantry.recipe_documents"  # catalog.schema.table; the schema must exist
INDEX = "main.pantry.recipe_index"
ENDPOINT = "pantry-search"
EMBEDDING_MODEL = "databricks-gte-large-en"  # check it is available in your region

# COMMAND ----------
rows = recipe_rows(data.RECIPES, sample_ports().catalog.ontology())
spark.createDataFrame(rows).write.mode("overwrite").saveAsTable(TABLE)  # noqa: F821
spark.sql(f"ALTER TABLE {TABLE} SET TBLPROPERTIES (delta.enableChangeDataFeed = true)")  # noqa: F821

# COMMAND ----------
client = AISearchClient()
if ENDPOINT not in [e["name"] for e in client.list_endpoints().get("endpoints", [])]:
    client.create_endpoint_and_wait(name=ENDPOINT, endpoint_type="STANDARD")

try:
    client.get_index(index_name=INDEX).sync()
except Exception:  # first run: there is no index yet
    client.create_delta_sync_index(
        endpoint_name=ENDPOINT,
        source_table_name=TABLE,
        index_name=INDEX,
        pipeline_type="TRIGGERED",
        primary_key="recipe_id",
        embedding_source_column="text",
        embedding_model_endpoint_name=EMBEDDING_MODEL,
    )
