# Databricks notebook source
# Scores the recipe collection's AI Search index on a fixed set of queries. NOT YET RUN.
# First: %pip install "<repo path>[search]" mlflow, then build the index with collection_index.py.
# Compare the numbers with the keyword baseline: python examples/score_retrieval.py (needs no
# Databricks). If the index doesn't beat it, the hosted search isn't worth its cost.

# COMMAND ----------
import json
import os

import mlflow
from databricks.ai_search.client import AISearchClient

from pantry_agent.adapters.databricks.external_recipes import AISearchCollection
from pantry_agent.core import retrieval_eval

INDEX = "main.pantry.collection_index"
QUERIES = "/Workspace/Repos/<your-email>/pantry-to-plate/tests/data/retrieval_queries.json"
TABLE = "main.pantry.collection_documents"

# COMMAND ----------
client = AISearchClient()  # in a notebook, signs in as you
index = client.get_index(index_name=INDEX)
search = AISearchCollection(index).search

with open(QUERIES, encoding="utf-8") as handle:
    queries = retrieval_eval.load(json.load(handle))

# The expected titles must be in the table, or a miss is the data's fault, not the search's.
titles = {r.title for r in spark.table(TABLE).select("title").collect()}  # noqa: F821
absent_from_data = sorted({t for q in queries for t in q.expect} - titles)
print("expected titles missing from the table:", absent_from_data or "none")

# COMMAND ----------
scores = retrieval_eval.score(search, queries)
print(retrieval_eval.report(scores))

# COMMAND ----------
# Optional: keep the run, so a change to the index or the embedding model can be compared.
mlflow.set_experiment(os.environ.get("MLFLOW_EXPERIMENT", "/Shared/pantry-retrieval-eval"))
with mlflow.start_run(run_name=INDEX):
    n = scores.present or 1
    for k in retrieval_eval.KS:
        mlflow.log_metric(f"found_top{k}", scores.found[k] / n)
        mlflow.log_metric(f"accepted_top{k}", scores.accepted[k] / n)
    mlflow.log_metric("mrr", scores.reciprocal_rank / n)
    mlflow.log_metric("false_accepts", scores.false_accepts)
    mlflow.log_metric("search_failures", scores.failed)
    mlflow.log_text(retrieval_eval.report(scores), "report.txt")
