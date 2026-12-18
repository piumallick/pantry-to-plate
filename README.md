# Pantry-to-Plate

A chat assistant that suggests recipes from what you already have, finds the missing
ingredients at nearby stores (or online), and shows it all as A2UI screens.

**Try the web app:** `PANTRY_DEV=1 .venv/bin/python -m pantry_agent.adapters.http.main`, then open
http://localhost:8000.

**Status:** back end, middleware and web prototype. Stores, prices, stock and orders are made-up
sample data; no real model or Databricks workspace has been connected yet. No front end.
Storage is Postgres/Lakebase-ready (tested on local Postgres).

## Run it

Needs Python 3.12 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/python examples/step6_demo.py
```

## Where to look

| Path | What |
|---|---|
| `docs/backend-middleware-design.md` | Architecture and open questions |
| `docs/build-log.md` | Each build step: what, why, what's left |
| `src/pantry_agent/core/domain/` | Pure logic: quantities, gap analysis, sourcing, trip optimizer |
| `src/pantry_agent/core/graph.py` | The conversation (LangGraph) |
| `src/pantry_agent/core/ui/` | A2UI screens and component catalog |
| `src/pantry_agent/adapters/` | Sample metro (in memory) and model gateway client |

To use a real model, copy `.env.example` to `.env` and run `examples/step8_live_check.py`.

## Run the server locally

```bash
PANTRY_DEV=1 .venv/bin/python -m pantry_agent.adapters.http.main
```

Listens on 127.0.0.1:8000 with memory storage and the scripted model. Requests need the headers
`X-Edge-Key: local-development-key` and `X-Customer-Ref: <any id>`.
