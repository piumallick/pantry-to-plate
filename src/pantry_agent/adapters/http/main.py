"""Start the server:  python -m pantry_agent.adapters.http.main

Stores, prices and orders are still the sample data.

PANTRY_DEV=1 allows stand-ins (memory storage, scripted model) for local work.
Without it every setting below is required, so a deployment can't silently run
on stand-ins.

    PANTRY_EDGE_KEY            shared with API Management
    PANTRY_CONFIRM_SECRET      signs order confirmations; same on every instance
    PANTRY_DB_CONNINFO         e.g. "host=... dbname=... user=... sslmode=require"
    PANTRY_MAPS_KEY            Azure Maps subscription key: travel times and map images.
                               In local development it is also read from ./.env
    PANTRY_LAKEBASE_ENDPOINT   projects/<id>/branches/<id>/endpoints/<id>
    PANTRY_GATEWAY_URL, _TOKEN, PANTRY_MODEL_FAST, PANTRY_MODEL_REASONING
    PANTRY_MODEL_VISION        optional: model for photos (default: the reasoning model)
    LLM_MODE                   "live": call OpenAI (backup Anthropic) instead of the gateway;
                               "fake": scripted model, local development only. The other
                               LLM settings are listed in adapters/gateway/providers.py.
                               In local development they are also read from ./.env
    PANTRY_RETENTION_DAYS      delete conversations untouched this long (default 30)
    PANTRY_REVIEW_FILE         local development only: recipe review queue file
    PANTRY_EVENTS_FILE         local development only: what customers did, for events_report
    PANTRY_PROFILE_FILE        local development only: saved preferences (.profiles.json)
    PANTRY_SEARCH_INDEX        optional: AI Search index for recipes (catalog.schema.name)
    PANTRY_COLLECTION_INDEX    optional, off by default: AI Search index of a licensed recipe
                               collection you loaded (catalog.schema.name); searched for a
                               named dish we don't hold, before the AI writes one
    PANTRY_COLLECTION_FILE     local development only: a collection.jsonl (see
                               adapters/wikibooks.py) searched by keyword, no Databricks needed
    PANTRY_A2A_URL             optional: public address of /a2a; setting it turns A2A on
    PANTRY_SERVE_WEB           "1": on Databricks Apps, serve the web page from the app
                               itself, with the signed-in workspace user as the customer
                               (see adapters/http/app_web.py)
    PANTRY_WEB_DIR             where the web/ folder is, if not beside a source checkout
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

from fastapi import FastAPI

from pantry_agent.adapters.audit_report import audit_file
from pantry_agent.adapters.azure.maps import AzureMapsTravel
from pantry_agent.adapters.azure.static_map import AzureStaticMap
from pantry_agent.adapters.events_report import events_file
from pantry_agent.adapters.gateway.providers import chat_from_env, with_env_file
from pantry_agent.adapters.gateway.recipe_search import DEFAULT_MODEL, EmbeddingSearch
from pantry_agent.adapters.http.app import create_app
from pantry_agent.adapters.memory.audit import FileAuditLog
from pantry_agent.adapters.memory.events import FileEventLog
from pantry_agent.adapters.memory.orders import MemoryOrderGateway
from pantry_agent.adapters.memory.repos import (
    FileProfiles,
    MemoryAvailability,
    MemoryRecipes,
    sample_ports,
)
from pantry_agent.adapters.memory.review import FileReviewQueue
from pantry_agent.adapters.reported_stock import ReportedAvailability
from pantry_agent.adapters.review_cli import queue_file
from pantry_agent.core.graph import Deps, build_graph
from pantry_agent.core.orders import Confirmations
from pantry_agent.core.review import ReviewedRecipes
from pantry_agent.core.session import AgentSession
from pantry_agent.core.ui.maps import schematic


def build_app(env: Mapping[str, str] = os.environ) -> FastAPI:
    dev = env.get("PANTRY_DEV") == "1"

    def required(name: str, dev_default: str) -> str:
        if value := env.get(name):
            return value
        if dev:
            return dev_default
        raise RuntimeError(f"{name} is not set")

    edge_key = required("PANTRY_EDGE_KEY", "local-development-key")
    secret = required("PANTRY_CONFIRM_SECRET", "local-development-secret").encode()
    ports, used_tokens, lock, conversations = sample_ports(), None, None, None
    if env.get("PANTRY_MAPS_KEY") or not dev:
        maps = AzureMapsTravel(required("PANTRY_MAPS_KEY", ""), fallback=ports.travel)
        ports = replace(ports, travel=maps)
    draw_map = schematic
    if env.get("PANTRY_MAPS_KEY"):
        draw_map = AzureStaticMap(env["PANTRY_MAPS_KEY"])

    if env.get("PANTRY_SEARCH_INDEX"):
        from pantry_agent.adapters.databricks.recipe_search import AISearchRecipes

        ports = replace(ports, search=AISearchRecipes.from_env(env))
    elif not dev:
        ports = replace(ports, search=None)  # optional; never the stand-in

    if env.get("PANTRY_COLLECTION_FILE") and dev:  # local trial: keyword search over a file
        import json

        from pantry_agent.adapters.memory.keyword_collection import KeywordCollection

        with open(env["PANTRY_COLLECTION_FILE"], encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle if line.strip()]
        ports = replace(ports, collection=KeywordCollection(rows))
    elif env.get("PANTRY_COLLECTION_INDEX"):  # off unless a licensed collection is set up
        from pantry_agent.adapters.databricks.external_recipes import AISearchCollection

        ports = replace(ports, collection=AISearchCollection.from_env(env))

    if env.get("PANTRY_DB_CONNINFO") or not dev:
        from pantry_agent.adapters.databricks import lakebase

        endpoint = env.get("PANTRY_LAKEBASE_ENDPOINT")
        password = None
        if endpoint:
            from pantry_agent.adapters.databricks.credentials import lakebase_password

            password = lakebase_password(endpoint)
        pool = lakebase.make_pool(required("PANTRY_DB_CONNINFO", ""), password)
        ports = replace(
            ports, pantry=lakebase.LakebasePantry(pool), profiles=lakebase.LakebaseProfiles(pool)
        )
        used_tokens = lakebase.LakebaseUsedTokens(pool)
        lock = lakebase.LakebaseTurnLock(pool)
        conversations = lakebase.LakebaseConversations(pool)
        lakebase.start_purging(pool, int(env.get("PANTRY_RETENTION_DAYS") or 30))
        saver = lakebase.checkpointer(pool)
        review = lakebase.LakebaseReviewQueue(pool)
        events = lakebase.LakebaseEventLog(pool)
        audit = lakebase.LakebaseAuditLog(pool)
    else:
        from langgraph.checkpoint.memory import InMemorySaver

        saver = InMemorySaver()
        review = FileReviewQueue(queue_file(env))
        events = FileEventLog(events_file(env))
        audit = FileAuditLog(audit_file(env))
        audit.purge()  # entries older than a year
        if env.get("PANTRY_PROFILE_FILE"):
            ports = replace(ports, profiles=FileProfiles(Path(env["PANTRY_PROFILE_FILE"])))
    ports = replace(
        ports,
        review=review,
        recipes=ReviewedRecipes(MemoryRecipes(), review),
        events=events,
        audit=audit,
        availability=ReportedAvailability(MemoryAvailability(), events),
    )
    # After the line above, so approved recipes are searched too.
    if not env.get("PANTRY_SEARCH_INDEX") and env.get("LLM_MODE") == "live":
        if key := env.get("OPENAI_API_KEY"):
            search = EmbeddingSearch(
                ports.recipes.all,
                ports.catalog.ontology(),
                key,
                model=env.get("EMBEDDING_MODEL") or DEFAULT_MODEL,
                timeout_s=float(env.get("LLM_TIMEOUT_SECONDS") or 20),
            )
            ports = replace(ports, search=search)

    if uses_real_model(env):
        from pantry_agent.core.llm_model import LLMModel

        model = LLMModel(chat_from_env(env))
    else:
        from pantry_agent.adapters.memory.scripted_model import ScriptedModel

        model = ScriptedModel()

    deps = Deps(ports, model, MemoryOrderGateway(), Confirmations(secret, used_tokens))
    known = [i.name for i in ports.catalog.ontology().values()]
    session = AgentSession(
        build_graph(deps, saver), model, known, lock, conversations, ports, draw_map
    )
    app = create_app(session, edge_key)
    if url := env.get("PANTRY_A2A_URL"):
        from pantry_agent.adapters.a2a.app import add_a2a

        add_a2a(app, session, edge_key, url)
    return app


def uses_real_model(env: Mapping[str, str]) -> bool:
    if env.get("PANTRY_DEV") != "1":
        return True
    mode = env.get("LLM_MODE")
    return mode == "live" or (mode != "fake" and bool(env.get("PANTRY_GATEWAY_URL")))


def maps_key_from_file(path: Path) -> str:
    """Just this one setting: the rest of .env is for the live check scripts."""
    if not path.is_file():
        return ""
    for line in path.read_text().splitlines():
        name, _, value = line.partition("=")
        if name.strip() == "PANTRY_MAPS_KEY":
            return value.strip().strip("\"'")
    return ""


def web_dir(env: Mapping[str, str]) -> Path:
    """The web/ folder: set PANTRY_WEB_DIR; else a source checkout; else the
    current folder (a pip-installed app has its files synced beside it)."""
    if value := env.get("PANTRY_WEB_DIR"):
        return Path(value)
    checkout = Path(__file__).resolve().parents[4] / "web"
    return checkout if checkout.is_dir() else Path.cwd() / "web"


def main() -> None:
    import uvicorn

    port = int(os.environ.get("DATABRICKS_APP_PORT") or os.environ.get("PORT") or 8000)
    dev = os.environ.get("PANTRY_DEV") == "1"
    env = dict(os.environ)
    if dev and not env.get("PANTRY_MAPS_KEY"):
        env["PANTRY_MAPS_KEY"] = maps_key_from_file(Path(".env"))
    if dev:
        env = with_env_file(env, Path(".env"))
        env.setdefault("PANTRY_PROFILE_FILE", ".profiles.json")
        env.setdefault("PANTRY_A2A_URL", f"http://127.0.0.1:{port}/a2a")
    app = build_app(env)
    web = web_dir(env)
    if dev and web.is_dir():
        # Development listens on this machine only.
        from pantry_agent.adapters.http.dev_web import add_web

        add_web(
            app,
            web,
            os.environ.get("PANTRY_EDGE_KEY") or "local-development-key",
            scripted_model=not uses_real_model(env),
        )
    if not dev and env.get("PANTRY_SERVE_WEB") == "1":
        # Databricks Apps: the platform hosts the page and identifies the
        # signed-in user, so a demo needs no API Management in front. app_web
        # plays the edge, with the user's keyed hash as the customer.
        if not web.is_dir():
            raise RuntimeError(f"the web/ folder was not found at {web}")
        from pantry_agent.adapters.http.app_web import add_web

        add_web(app, web, env["PANTRY_EDGE_KEY"], secret=env["PANTRY_CONFIRM_SECRET"].encode())
    uvicorn.run(app, host="127.0.0.1" if dev else "0.0.0.0", port=port)


if __name__ == "__main__":
    main()
