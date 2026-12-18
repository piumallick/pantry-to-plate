# Pantry-to-Plate Assistant: Back-end & Middleware Design

**Status:** Draft v0.1 · 2026-12-15
**Scope:** Back end, middleware, data platform. The front end (the A2UI renderer inside the retailer's existing web and mobile apps) comes later. This document defines the contract the front end will consume.

---

## 1. Decisions so far

> **Change 2026-12-18:** Databricks now recommends against Model Serving for new agents
> ([deploy docs](https://learn.microsoft.com/en-us/azure/databricks/agents/deploy/)). We host our own
> server on Databricks Apps instead. Where later sections and diagrams say "Model Serving" or
> "ResponsesAgent", read "FastAPI server on Databricks Apps". APIM calls it with a service
> principal's OAuth token. Spike S1 becomes: streaming duration and concurrency on Apps.

| Area | Decision | Consequence |
|---|---|---|
| Inventory data | Unknown, so design for any source | Availability is a **probability** with a freshness timestamp, never a boolean. Pluggable source adapters. |
| Cloud | Azure for object storage, Databricks for Delta + Workflows | ADLS Gen2 + Unity Catalog; medallion pipelines on Lakeflow |
| Serving tier | **Start on Databricks**, keep a hybrid escape hatch | Our own FastAPI server on **Databricks Apps** (changed 2026-12-18, was Model Serving); agent core is host-agnostic |
| LLM | Model-agnostic, behind a gateway | All model calls go through Databricks AI Gateway using *logical* model names |
| Agent framework | LangGraph | Explicit graph, interrupts for human-in-the-loop, Postgres checkpointer |
| Recipes | Curated catalog, LLM fallback | Generated recipes pass a validator and are labeled as AI-generated |
| Pantry input | Chat, photo (user confirms approximate quantities), loyalty history, saved list | Every pantry item carries `source` + `confidence` |
| Ordering | Full order API (pickup/delivery, slots, payment tokens) | Order placement is a gated side effect that needs a signed user confirmation |
| Efficiency factors | Travel time, number of stops, price, substitutions | One cost function in minutes-equivalent; deterministic optimizer |
| Clients | Embedded in the existing retailer app (web + mobile), built last | The back end streams A2UI 1.0; host app supplies identity |
| Scale | One-metro pilot (tens of stores) | Exact optimization by enumeration; no solver needed yet |
| Language | Python everywhere | |

### Guiding principles
1. **The LLM talks; the code calculates.** The LLM handles intent, ingredient parsing, recipe adaptation, and explaining trade-offs. Coverage, quantities, availability, routing, and the "one far store vs. several near ones" decision are deterministic code. LLMs are unreliable at combinatorial arithmetic, and the numbers shown to users must be reproducible.
2. **The agent recommends; the user commits.** Nothing with a side effect (placing an order, reserving a slot, editing a saved pantry) happens on the LLM's say-so alone.
3. **Uncertainty is visible.** "Likely in stock (82%) · updated 3h ago" beats a false "In stock".
4. **The host can be swapped.** The agent core has no Databricks imports. Moving to AKS or Container Apps means changing adapters, not rewriting.

---

## 2. System context

```mermaid
flowchart LR
  subgraph Host["Retailer app (web + mobile) - built last"]
    UI[Chat surface + A2UI renderer]
  end

  subgraph Edge["Azure edge"]
    APIM[Azure API Management<br/>JWT validation, rate limits,<br/>SSE pass-through]
  end

  subgraph DBX["Azure Databricks"]
    AGENT[Agent endpoint<br/>LangGraph + MLflow ResponsesAgent<br/>on Model Serving]
    GW[AI Gateway<br/>logical model routes, fallbacks,<br/>guardrails, inference tables]
    LB[(Lakebase Postgres<br/>sessions, pantry, profiles,<br/>synced serving tables)]
    VS[(Vector Search<br/>recipes, SKUs, ingredients)]
    LH[(Delta / Unity Catalog<br/>bronze, silver, gold)]
    JOBS[Lakeflow pipelines + Workflows]
    ADMIN[Databricks App<br/>internal curation console]
  end

  subgraph Conglomerate["Conglomerate systems"]
    CAT[Product catalog / prices]
    INV[Inventory feed - TBD]
    STORES[Store master]
    LOY[Loyalty transactions]
    OMS[Order API - pickup/delivery]
    PICK[Picking / OOS events]
  end

  MAPS[Azure Maps<br/>Route Matrix]
  EH[Azure Event Hubs]
  ADLS[(ADLS Gen2)]

  UI <-->|SSE / HTTPS| APIM
  APIM <-->|service principal OAuth| AGENT
  AGENT --> GW
  AGENT --> LB
  AGENT --> VS
  AGENT --> MAPS
  AGENT --> OMS
  AGENT --> EH
  EH --> JOBS
  CAT & INV & STORES & LOY & PICK --> ADLS --> JOBS --> LH
  LH -->|synced tables| LB
  LH --> VS
  ADMIN --> LH
```

### Why there is an edge layer even with "all on Databricks"
Databricks serving endpoints and Apps authenticate *Databricks* identities (users and service principals), not the retailer's consumers. So a thin edge is required in every option:

- **Azure API Management** validates the host app's customer JWT, maps it to a pseudonymous `customer_ref`, applies per-user rate limits, and calls the agent endpoint with a service-principal token (OAuth M2M).
- This same layer makes the hybrid move cheap: to move the agent to AKS or Container Apps later, point APIM at the new backend. Clients never notice.

> **Spike item S1:** Confirm that Model Serving custom-agent endpoints sustain SSE streams for the length of a turn (≤60 s) at pilot concurrency, and measure cold-start behavior with scale-to-zero off. If not, use the hybrid path (same container image on Container Apps).

---

## 3. Middleware: the agent

### 3.1 Code layout (ports & adapters)

```
pantry_agent/
  core/                 # pure Python; no cloud SDK imports
    graph.py            # LangGraph definition
    state.py            # typed graph state
    domain/             # dataclasses + pure functions
      ingredients.py    # canonicalization, units, quantities
      coverage.py       # recipe vs pantry gap analysis
      optimizer.py      # trip/order planning (deterministic)
      scoring.py        # cost function, Pareto front
    ui/                 # A2UI composer: typed view-models -> A2UI messages
      catalog.json      # our A2UI catalog (protocolVersion "1.0")
      composers.py
    ports.py            # Protocols: ModelClient, PantryRepo, RecipeRepo,
                        # AvailabilityProvider, PriceProvider, TravelTimeProvider,
                        # OrderGateway, EventSink, Checkpointer
  adapters/
    databricks/         # AI Gateway client, Lakebase repos, Vector Search,
                        # ResponsesAgent wrapper (host = Model Serving)
    azure/              # Azure Maps, Event Hubs, (later) Azure Postgres / AI Search
    conglomerate/       # Order API, inventory adapters
    fastapi_host/       # hybrid: same graph served from a container
  evals/                # MLflow evaluation datasets + judges
```

`ModelClient` speaks the OpenAI-compatible chat API, so the AI Gateway, LiteLLM, or Azure APIM's AI gateway are interchangeable.

### 3.2 Logical model tiers (all routed by AI Gateway)

| Logical name | Used for | Characteristics |
|---|---|---|
| `fast` | intent routing, chat-to-pantry extraction, short replies | cheap, low latency, JSON-mode |
| `vision` | fridge/pantry photo → candidate items | multimodal |
| `reasoning` | recipe adaptation and fallback generation, explaining trip trade-offs | strongest model |
| `embed` | recipes, SKUs, ingredient ontology | embedding model |

Swapping or A/B testing a model is gateway configuration, not code. AI Gateway also provides fallbacks, rate limits, PII guardrails, and inference tables for evaluation.

### 3.3 Agent graph (LangGraph)

A single graph with deterministic nodes and LLM nodes, not a multi-agent supervisor. At pilot scale, a supervisor adds latency and failure modes without adding capability.

```mermaid
flowchart TD
  START([user turn / UI action]) --> ROUTE{route_intent<br/>LLM fast}
  ROUTE -->|pantry update| PANTRY[resolve_pantry<br/>chat / photo / loyalty / saved]
  PANTRY --> CONFIRM_P[[interrupt: confirm pantry<br/>A2UI PantryConfirm]]
  CONFIRM_P --> SAVE_P[persist pantry]
  ROUTE -->|find recipe| RECIPES[recommend_recipes<br/>retrieval + coverage ranking]
  SAVE_P --> RECIPES
  RECIPES --> PICK[[interrupt: user picks recipe]]
  PICK --> GAP[gap_analysis<br/>deterministic]
  GAP -->|nothing missing| COOK[present recipe + sides]
  GAP -->|missing items| SOURCE[source_items<br/>SKU match, availability, price]
  SOURCE --> PLAN[plan_options<br/>optimizer: trips + online]
  PLAN --> EXPLAIN[explain_options<br/>LLM reasoning + faithfulness check]
  EXPLAIN --> CHOOSE[[interrupt: user picks plan]]
  CHOOSE -->|in-store| TRIP[trip plan: route, per-store list]
  CHOOSE -->|online| CART[build order draft]
  CART --> CONFIRM_O[[interrupt: signed order confirmation]]
  CONFIRM_O --> ORDER[place_order<br/>idempotent]
  TRIP --> SIDES[suggest_sides]
  ORDER --> SIDES
  COOK --> SIDES
  SIDES --> END([stream A2UI + text])
```

- **Interrupts** (`[[...]]`) suspend the graph. State is checkpointed to Lakebase Postgres through LangGraph's Postgres checkpointer. The next A2UI user action resumes the graph.
- **Sides** can add items to the gap. If the user accepts a side, the graph loops back to `gap_analysis`, so the trip and order cover both.
- The user can jump in anywhere ("actually I already have garlic"). `route_intent` treats that as a pantry update, then re-runs `gap_analysis → plan_options` from the checkpoint.

### 3.4 Graph state (abridged)

```python
class AgentState(TypedDict):
    customer_ref: str                 # pseudonymous, from APIM
    location: GeoPoint | None         # session-only; coarsened before persisting
    travel_mode: Literal["drive", "walk", "transit"]
    profile: UserProfile              # diet, allergens, household size, value_of_time, prefs
    pantry: list[PantryItem]
    candidate_recipes: list[RecipeMatch]
    selected_recipe: Recipe | None
    gap: list[ShoppingNeed]           # ingredient, qty needed, essential/optional
    sourcing: SourcingMatrix          # store x need -> (sku, p_available, price, freshness)
    plan_options: list[PlanOption]    # Pareto-labeled
    selected_plan: PlanOption | None
    order_draft: OrderDraft | None
    ui_surfaces: dict[str, SurfaceState]
```

### 3.5 Tools / domain services

| Tool | Kind | Notes |
|---|---|---|
| `extract_pantry_from_text(text)` | LLM `fast` + ontology lookup | Output is canonical ingredient IDs; unknown terms go to Vector Search over the ontology |
| `extract_pantry_from_photo(image_ref)` | LLM `vision` | Returns candidates only. The user confirms them and sets approximate quantities in the A2UI form |
| `infer_pantry_from_loyalty(customer_ref)` | deterministic | Recent purchases × category shelf-life decay → "probably have" with confidence; opt-in only |
| `get_saved_pantry / upsert_pantry` | Lakebase | Upsert only after user confirmation |
| `search_recipes(pantry, profile, query?)` | Vector Search + SQL | Hybrid retrieval, then coverage re-rank (§4.2) |
| `generate_recipe(constraints)` | LLM `reasoning` | Fallback only; must pass `validate_recipe` |
| `gap_analysis(recipe, pantry)` | pure function | Unit conversion, assumed staples, essential/optional |
| `match_skus(need, store_ids)` | Lakebase synced tables | Ingredient → SKU candidates with pack-size choice |
| `get_availability(store_ids, skus)` | `AvailabilityProvider` | Returns `p_available` + `as_of` (§4.4) |
| `get_prices(store_ids, skus)` | Lakebase synced tables | Includes promos if the feed has them |
| `travel_times(origin, store_ids, mode)` | Azure Maps Route Matrix | Cached (§4.6) |
| `plan_options(...)` | pure function | §4.5 |
| `build_order_draft(plan)` / `place_order(draft_id, confirmation_token)` | Order API adapter | `place_order` is **not** callable by the LLM; only the confirmation node calls it |
| `suggest_sides(recipe, pantry)` | pairing table + LLM | §4.3 |

---

## 4. Core logic

### 4.1 Ingredient canonicalization: the hard data problem
Everything depends on three mappings:

```
free text / recipe line  ->  canonical ingredient (ontology)  ->  retailer SKUs (many)
"2 cups flour"               ing:flour_all_purpose               5lb bag, 2lb bag, store brand...
```

- **Ontology:** canonical ingredients with synonyms, parent/child links (`onion` > `yellow onion`), substitution edges with a quality score, allergen tags, and unit densities (cup → grams).
- **Built offline** in Databricks: an LLM batch job proposes ingredient↔SKU matches, low-confidence ones go to human review in the internal curation console (a Databricks App), and approved matches land in `gold.ingredient_sku_map`.
- **At runtime:** exact lookup first, then Vector Search over the ontology. Anything still unmatched is logged for curation.
- **Pack-size selection:** the smallest pack ≥ the needed quantity by default, or the best unit price if the user prefers.

### 4.2 Recipe recommendation
1. **Hard filters (deterministic):** allergens, diet, equipment, max time. These never go through the LLM.
2. **Retrieval:** structured ingredient-overlap query (precomputed ingredient sets per recipe) ∪ semantic search on the user's request ("something spicy, 30 min").
3. **Coverage score:**
   `coverage = Σ w_i · have_i / Σ w_i`, where essential ingredients weigh more than garnishes, and assumed staples (salt, pepper, oil, water) count as owned unless the user says otherwise. Partial quantities count proportionally.
4. **Rank:** coverage, then preference match, then (lightly) popularity and seasonality. Return 3–5 options, each with a "missing N items" badge.
5. **LLM fallback** when the best coverage is below a threshold or the user asks for something the catalog lacks. `reasoning` adapts the closest curated recipe (preferred) or generates a new one. `validate_recipe` checks that every ingredient canonicalizes, allergens are re-derived deterministically, food-safety rules hold (poultry/pork internal temperatures, raw egg warnings), and quantities are within sane bounds. Generated recipes are labeled as AI-generated in the UI.

### 4.3 Sides
- An offline pairing table built from co-occurrence in curated menus and loyalty baskets (lift), stored in `gold.recipe_pairings`.
- At runtime, take the top pairings, prefer high pantry coverage, and let the LLM pick 2–3 with a one-line reason. A side the user adds re-enters `gap_analysis`.

### 4.4 Availability: designed for any data source
Interface:

```python
class AvailabilityEstimate(BaseModel):
    store_id: str
    sku: str
    p_available: float      # calibrated probability
    as_of: datetime         # freshness of the underlying signal
    basis: Literal["realtime", "snapshot", "assortment", "model"]
```

Adapters, from weakest to strongest data:

| Source | How `p_available` is computed |
|---|---|
| Assortment only (carried / not carried) | Category-level base rate × store-level OOS history, if any |
| Daily snapshot | f(on-hand at snapshot, expected sales velocity since snapshot, time of day) |
| Near-real-time counts | High p when on-hand ≥ threshold; decays with staleness |
| Any of the above + signals | Calibrated by a model trained on e-commerce **picking out-of-stock events** and user "couldn't find it" feedback |

Picking out-of-stock events from the online order business are probably the best ground truth available, so ask for them early (§8). Calibration is tracked in MLflow (reliability curves per category).

### 4.5 Trip & order optimization
This is a known operations-research problem, the **Traveling Purchaser Problem**: choose which stores to visit, in what order, and what to buy where.

**Inputs:** the missing needs (with essential/optional flags and substitution options), K candidate stores (the nearest by travel time, K≈10 for the pilot), `p_available`, prices, a travel-time matrix (user → stores, store → store, store → user), and the user's travel mode.

**Cost of a plan, in minutes-equivalent:**

```
cost(P) = travel_minutes(P)
        + stop_penalty_min * (num_stops(P) - 1)          # parking, checkout lines
        + 60 * basket_price(P) / value_of_time_per_hour   # money -> minutes
        + Σ_essential miss_penalty_min * (1 - p_found_i(P))
        + Σ substitution_penalty_min(i)                  # if a substitute is used
```

- `p_found_i(P) = 1 − Π_{s∈P} (1 − p_{s,i})` when item i can be picked up at several stops in the plan, so multi-stop plans earn credit for having a backup store.
- `value_of_time_per_hour` and `stop_penalty_min` start at sensible defaults, can be set by the user ("I hate multiple stops"), and are later learned from which plans users pick.

**Algorithm for the pilot:** exact enumeration. Store subsets of size ≤3 from K=10 give 175 subsets; with every visiting order (≤6 per subset), that is about 820 candidate routes. For each route, assign each item to its cheapest-cost stop. This takes milliseconds. Move to OR-Tools (a mixed-integer model) only past roughly K=25 or 4+ stops.

**Online order options** are planned in the same frame: `travel = 0`, plus a delivery or pickup fee, a slot wait time (shown, weighted lightly), availability from the fulfillment store, and the substitution policy. Pickup plans add one trip to the pickup store.

**Output:** the Pareto front over (time, price, P(all essentials found)), reduced to 3–4 labeled options: *Fastest*, *Cheapest*, *Fewest stops*, *Deliver it*. Each option carries every number the UI shows.

**LLM role:** `explain_options` receives the labeled options as structured data and writes the recommendation ("Two nearby stores save you 18 minutes over driving to Northgate, and both carry saffron."). A faithfulness check confirms that every number and store name in the text appears in the structured data; if not, the text is regenerated or replaced by a template.

### 4.6 Travel times
- Azure Maps Route Matrix with time-of-day traffic.
- Store → store matrices are precomputed nightly per time bucket (stores don't move).
- User → stores results are cached by geohash cell (~600 m) × mode × 30-minute bucket. In a one-metro pilot, this cache absorbs most calls.
- Straight-line distance is only a fallback when Maps is unavailable, and the UI says so.

### 4.7 Ordering (full Order API)
1. `build_order_draft` creates a server-side draft: items, substitution preferences, fulfillment type, and slot options. Its `draft_hash` covers every field.
2. The A2UI `CartReview` surface shows the draft. The user picks a slot and payment method from **references** supplied by the Order API. Payment tokens never enter the LLM context or graph state.
3. The confirm button's user action carries a single-use `confirmation_token` bound to `draft_hash` and `customer_ref`, issued by the back end.
4. The `place_order` node checks the token, calls the Order API with an idempotency key, and streams the status.
5. Since the LLM cannot mint tokens, a prompt injection (for example, text in a generated recipe or a photo) cannot place an order.

---

## 5. A2UI layer

- The agent streams **A2UI 1.0** messages (`application/a2ui+json`), interleaved with plain text, in the endpoint's streamed response. APIM passes the stream through as SSE.
- **The LLM does not write UI JSON free-form.** LLM nodes choose *which* surface to show and fill typed view-models. `ui/composers.py` turns those into A2UI components and data-model updates. This keeps the UI valid, consistent, and cheap in tokens. Because A2UI separates components from the data model, a skeleton can stream first and fill in as optimizer results arrive.
- **Custom component catalog** (`protocolVersion: "1.0"`), to be implemented by the host app's renderers later:

| Component | Shows |
|---|---|
| `PantryConfirm` | detected items (photo/loyalty/chat), checkbox + approx-quantity stepper per item |
| `RecipeCardList` | options with coverage, time, missing count, AI-generated badge |
| `IngredientChecklist` | have / missing / substitute, with quantities |
| `PlanComparison` | 3–4 labeled plans with time, cost, stops, certainty bar |
| `TripMap` | ordered stops, route, per-store pick list |
| `CartReview` | order draft, slot picker, payment-method reference, confirm |
| `OrderStatus` | live status |
| `SidesCarousel` | suggested sides with "add to plan" |
| `CookMode` | step-by-step instructions, timers |

- **User actions** (button clicks, form submits) return to the agent as structured events and resume the matching interrupt. These use A2UI's `action` message.
- Every surface also has a text fallback, so the agent stays usable in a plain chat client and evaluations can run on text.

> Pin the exact message and envelope names to the A2UI 1.0 spec at a2ui.org when implementing. 1.0 has breaking changes from 0.9 (MIME type, catalog `protocolVersion`).

---

### As built (2026-12-18)

- **No custom components** (changed the same day): the six screens are built from the standard
  basic catalog, with list templates bound to the data model. Our catalog holds one function,
  `sameChoice`. The table above is the original plan.
- A screen that stays up (new delivery time, changed prices) is updated with `updateDataModel`
  and `updateComponents`; moving on sends `deleteSurface`.
- Client-side checks: amount is a number, a side is ticked, the delivery time matches the quote.
  The server enforces the rules that matter whether or not the client does.
- Catalog negotiation: screens use only catalogs the renderer lists.
- The map is an `Image`. With a key, the server fetches it from Azure Maps and embeds it, so
  the key stays on the server; Maps receives the shopper's position (about 100 m). Without a
  key, or if Maps fails, we draw a plain SVG (`core/ui/maps.py`).
- Our HTTP transport: `GET /api/v1/capabilities`, the `A2UI-Renderer-Capabilities` header, and
  `action` and `error` messages on the actions route.
- The recipe fallback writes ingredients only, with no instructions, and unreviewed recipes are
  shown labelled. See build-log steps 19 to 22.
- Web first: a plain web app in `web/` stands in for the host app.

---

## 6. Data platform

### 6.1 Storage roles

| Store | Holds | Why |
|---|---|---|
| ADLS Gen2 (Unity Catalog volumes) | raw feeds, recipe images, uploaded pantry photos | Photos auto-deleted after 24 h; only extracted items are kept |
| Delta (Unity Catalog) | bronze / silver / gold analytical tables | System of record for derived data |
| Lakebase Postgres | **operational**: profiles, saved pantry, LangGraph checkpoints, plans, order drafts. **Serving**: synced read-only copies of gold tables | Millisecond lookups in the request path |
| Vector Search | recipes, SKUs, ingredient ontology | Semantic retrieval |
| Event Hubs → Delta | interaction and feedback events | Decouples the request path from analytics; works unchanged in the hybrid setup |

### 6.2 Key tables

**Gold (synced to Lakebase for serving)**
- `store_master(store_id, banner, geo, hours, services[pickup, delivery])`
- `sku_catalog(sku, name, brand, pack_qty, pack_unit, category, allergens)`
- `ingredient_ontology(ingredient_id, names[], parent_id, density_g_per_ml, allergens, staple_flag)`
- `ingredient_substitutions(ingredient_id, substitute_id, quality_score, ratio)`
- `ingredient_sku_map(ingredient_id, sku, match_confidence, reviewed)`
- `store_sku_price(store_id, sku, price, promo_price, valid_from, valid_to)`
- `store_sku_availability(store_id, sku, p_available, as_of, basis)`
- `recipes(recipe_id, title, servings, time_min, diet_tags, source[curated|adapted|generated])`, `recipe_ingredients(recipe_id, ingredient_id, qty, unit, essential)`
- `recipe_pairings(recipe_id, side_recipe_id, lift)`
- `travel_matrix_store_store(from, to, mode, time_bucket, minutes)`

**Operational (Lakebase, read/write)**
- `customer_profile(customer_ref, diet, allergens, household_size, value_of_time, stop_penalty, home_geohash, consents{loyalty, photo})`
- `pantry_item(customer_ref, ingredient_id, approx_qty, unit, source[chat|photo|loyalty|manual], confidence, est_expiry, updated_at)`
- LangGraph checkpoint tables
- `plan_option`, `order_draft(draft_id, draft_hash, status, …)`, `confirmation_token`

### 6.3 Pipelines (Lakeflow, scheduled by Workflows)
- Ingest feeds → bronze (catalog, prices, store master, inventory in whatever form arrives, loyalty, picking OOS).
- Silver: SKU normalization, store geo-enrichment.
- Gold: ontology and SKU mapping (LLM batch + review queue), availability model scoring, pairings, store→store matrices.
- Feedback loop: Event Hubs → `bronze.events` → availability calibration, learned `value_of_time`, recipe-ranking training data.

---

## 7. Cross-cutting concerns

**Security & privacy**
- The customer JWT is validated at APIM. Only a pseudonymous `customer_ref` reaches the agent and the LLM. Names, emails, and addresses never go into prompts.
- Location is used for the session only; just a coarse geohash is persisted. Loyalty-based inference and photo upload each need explicit opt-in (stored in `consents`).
- Secrets in Azure Key Vault and Databricks secret scopes. Unity Catalog grants scope the agent's service principal to serving tables only.
- AI Gateway guardrails filter PII and unsafe content on inputs and outputs.
- Allergen and diet filters are deterministic, and the UI warns again on any AI-generated or adapted recipe.

**Observability & evaluation**
- MLflow Tracing on every graph run (node latencies, tool I/O, model tier used). AI Gateway inference tables for model calls.
- Offline evaluation sets, run in CI on every prompt or model change:
  pantry extraction accuracy · recipe relevance (LLM judge + human labels) · optimizer regression (golden scenarios with known best plans) · explanation faithfulness · A2UI schema validity.
- Product KPIs: recipe acceptance, plan acceptance by label, "couldn't find it" rate, order conversion, time to first useful UI.

**Latency targets (pilot)**
- First streamed UI skeleton: < 1.5 s. Plan options: < 5 s, p95.
- How: `fast` tier for routing and extraction, parallel tool calls in `source_items` (availability, prices, travel times), aggressive caching, and data-model updates that fill the skeleton progressively.

**Cost controls**
- Use the `reasoning` tier only for recipe adaptation and generation and for plan explanation.
- Cache recipe embeddings and plan explanations keyed by option hash.
- Gateway rate limits per `customer_ref`.

---

## 8. Open questions for the conglomerate (data discovery)

| # | Question | Why it matters |
|---|---|---|
| D1 | What inventory signal exists per store/SKU, and how fresh is it? | Chooses the availability adapter (§4.4) |
| D2 | Can we get **e-commerce picking out-of-stock and substitution events**? | Best ground truth for calibrating availability |
| D3 | Are prices store-specific? Are promotions available in a feed? | The price term in the optimizer |
| D4 | Order API details: slot reservation TTL, substitution preferences, payment-method references, idempotency, sandbox access | §4.7 |
| D5 | Does a recipe catalog exist, how big is it, and are ingredients already linked to SKUs? | Size of the ontology/mapping effort |
| D6 | Loyalty data: retention window, consent model, latency | Feasibility of pantry inference |
| D7 | Identity: what token will the host app pass, and is there a stable customer ID? | APIM configuration |
| D8 | Store master: hours, in-store aisle locations (optional, for pick-list ordering) | Trip UX |
| D9 | Data residency and AI usage policies (which models may process customer data) | Gateway model allow-list |
| D10 | Do online (order) prices and stock differ from in-store? | Online options are priced per channel; assumed equal for now |
| D11 | How often do order pickers fail to find an item, compared with shoppers? | Chance of an online order arriving complete |

## 9. Spikes before build

- **S1:** Model Serving agent endpoint: SSE stream duration, concurrency, cold start (§2).
- **S2:** Lakebase synced-table freshness and lookup latency for availability and price tables at pilot size.
- **S3:** A2UI 1.0 end to end: catalog definition, streamed data-model updates, and user-action round trip with a throwaway web renderer.
- **S4:** Azure Maps Route Matrix cost and latency for the pilot metro.
- **S5:** Vision-tier accuracy on 100 real fridge/pantry photos.

## 10. Phasing

| Phase | Scope |
|---|---|
| 0. Data discovery | D1–D9, ontology seed, ingredient↔SKU mapping for the curated recipe set, spikes S1–S5 |
| 1. Core loop | Chat + saved pantry → curated recipes → gap → availability (whatever basis exists) → trip optimizer → A2UI surfaces; evaluation harness |
| 2. Richer inputs + ordering | Photo pantry, loyalty inference, LLM recipe fallback, full online ordering with signed confirmation, sides |
| 3. Learning | Availability calibration from picking/feedback, learned value-of-time, ranking model |
| 4. Front end | Host-app A2UI renderers (web + mobile) embedded in the retailer app |
