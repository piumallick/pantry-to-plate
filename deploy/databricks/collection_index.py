# Databricks notebook source
# Builds a search index over a licensed recipe collection. OPTIONAL, OFF BY DEFAULT, NOT YET RUN.
# First: %pip install "<repo path>[search]"
#
# You supply the data. Before loading any dataset, read its licence and terms: many
# recipe datasets are research-only or forbid showing the recipes to customers. Keep the
# licence and link in the table; the app shows both on the recipe.
#
# The source table needs these columns (strings):
#   recipe_id  unique id
#   title      the dish name, as it should be matched
#   text       the title, then the ingredient lines, then (if the licence allows) the method
#   source     the collection's name, for the credit line
#   license    its licence, for the credit line
#   url        a link to the recipe, or blank
# Then set PANTRY_COLLECTION_INDEX to the index name below, in app.yaml.

# COMMAND ----------
from databricks.ai_search.client import AISearchClient

SOURCE_TABLE = "main.pantry.collection_source"  # the table you loaded; the schema must exist
TABLE = "main.pantry.collection_documents"
INDEX = "main.pantry.collection_index"
ENDPOINT = "pantry-search"  # shared with the catalog index; created if missing
EMBEDDING_MODEL = "databricks-gte-large-en"  # check it is available in your region

# COMMAND ----------
columns = ["recipe_id", "title", "text", "source", "license", "url"]
(
    spark.table(SOURCE_TABLE)  # noqa: F821
    .select(*columns)
    .dropna(subset=["recipe_id", "title", "text"])
    .write.mode("overwrite")
    .saveAsTable(TABLE)
)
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
