# Pantry-to-Plate

A chat assistant that suggests recipes from what you already have, finds the missing
ingredients at nearby stores (or online), and shows it all as A2UI 1.0 screens.

**Status:** a working prototype on made-up data. Stores, prices, stock and orders are sample
data. A real AI model (OpenAI) can be used locally; no Databricks workspace or Azure service
has been connected yet.

## Try it

Needs Python 3.12 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
PANTRY_DEV=1 .venv/bin/python -m pantry_agent.adapters.http.main
```

Open http://localhost:8000 (set `PORT` to use another port). With `LLM_MODE=live` in `.env`,
messages go to the real model and recipes are searched by meaning with OpenAI embeddings
(paid calls; see `.env.example`). Otherwise a simple stand-in
replaces it, so use phrases like the suggestions on screen. The stand-in can write three dishes that aren't in the sample recipes: pancakes,
tomato omelette and garlic butter rice.

## What works

- Pantry from chat, a photo (needs a real model), recent purchases or a saved list
- Recipes with allergy, time and pantry rules; sides
- Store options weighing price, travel, stops, stock certainty and substitutions; delivery and
  pickup, with a signed confirmation before any order
- A map of you and nearby stores, with the nearest marked and each option's route drawn. With
  `PANTRY_MAPS_KEY` in `.env` it is an Azure Maps street map; without, a plain drawing
- Recipes written by the model for dishes we lack, checked, labelled and queued for review
- "Delete my data", conversation expiry (30 days)
- Allergy, diet (vegetarian, vegan) and household size settings, also picked up from chat and
  saved unless you say not to ("just for today"). Chat never removes an allergy
- Cooking steps for the sample recipes (written for four; AI-written dishes have none)
- Meal plans: several dinners with one combined shop ("plan 3 dinners")
- "Use it up first": food close to spoiling ranks its recipes higher, from estimated shelf lives
- Offers and store brands, labelled in the store options (made-up)
- "Not on shelf" reports, which lower that item's stock chance for 24 hours
- Event tracking, without typed text or location

## Add a recipe you found

"Add a recipe" on the web page takes pasted text from anywhere (a site, a video description, a
post) and an optional source link, which is saved but never opened. It needs a real model. Only
the ingredients are kept, every one must be on the app's list, and it waits for review.

## Review AI-written and pasted recipes

```bash
.venv/bin/python -m pantry_agent.adapters.review_cli list
```

Then `approve "<key>"` or `reject "<key>"`.

## Talk to it from another agent (A2A)

With the server running in development:

```bash
.venv/bin/python examples/a2a_client.py
```

The Agent Card is at `/.well-known/agent-card.json`. Other agents can get recipes, meal plans
and store options, but can't order. See `src/pantry_agent/adapters/a2a/app.py`. Outside
development it is off unless `PANTRY_A2A_URL` is set, and it isn't exposed through API
Management.

## See what customers do

```bash
.venv/bin/python -m pantry_agent.adapters.events_report --days 30
```

Shows the funnel from recipes shown to orders placed, popular recipes and reported
out-of-stock items. Totals only.

## Tests

```bash
.venv/bin/ruff check .
.venv/bin/pytest
```

The database tests need a local Postgres and are skipped without one. Every screen a test
produces, and every update to it, is checked against the official A2UI 1.0 schemas.

## HTTP interface

The server trusts its edge (API Management), so requests need `X-Edge-Key` and
`X-Customer-Ref`; in local development the web page's requests get them added. The routes are
listed in `src/pantry_agent/adapters/http/app.py`. A client may send
`A2UI-Renderer-Capabilities`. The basic catalog is enough to draw every screen; our catalog
adds one check function. Without the basic catalog the client receives text only.

## Where to look

| Path | What |
|---|---|
| `docs/backend-middleware-design.md` | Architecture and open questions |
| `docs/build-log.md` | Each build step: what, why, what's left |
| `docs/deployment-checklist.md` | Connecting real services, step by step |
| `src/pantry_agent/core/domain/` | Pure logic: quantities, gap analysis, sourcing, trip optimizer |
| `src/pantry_agent/core/graph.py` | The conversation (LangGraph) |
| `src/pantry_agent/core/ui/` | A2UI screens and function catalog |
| `src/pantry_agent/adapters/` | HTTP, Lakebase, Azure Maps, model gateway, sample data |
| `web/` | Web app (plain HTML, CSS and JavaScript) |

To try a real model, copy `.env.example` to `.env`, set `LLM_MODE=live` and `OPENAI_API_KEY`
(or fill in the gateway settings and leave `LLM_MODE` out), and run
`examples/step8_live_check.py`. Never commit or paste a key.

Recipe photos are from Wikimedia Commons; see `web/credits.html`.
