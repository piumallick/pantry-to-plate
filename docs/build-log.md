# Build log

One entry per reviewed step: what was built, why, and what was deliberately left out.
Design reference: [backend-middleware-design.md](backend-middleware-design.md).

## Build order (bottom-up)

1. **Scaffold + quantities & ingredients** ← this step
2. Pantry & recipe models, gap analysis (what's missing, in what amount)
3. Shopping needs → SKU candidates, pack-size choice
4. Trip/order optimizer (cost function, enumeration, Pareto labels)
5. Ports (interfaces) + in-memory fake adapters with a sample metro
6. LangGraph agent graph with interrupts (on fakes)
7. A2UI composer + component catalog
8. Model gateway client (OpenAI-compatible, logical tiers)
9. Databricks adapters (Lakebase, Vector Search, Model Serving host)
10. Azure adapters (Maps, Event Hubs) and the APIM edge contract

Layers 1–4 are pure functions with no I/O, so they are fully unit-testable and stay
the same whichever host or cloud runs them.

---

## Step 1: Scaffold, quantities, ingredients

**Built**
- `pyproject.toml`: Python ≥3.12, pydantic v2, pytest, ruff. A `src/` layout means tests
  import the *installed* package, not whatever happens to sit in the working directory.
- `core/domain/quantities.py`: `Dimension`, `Unit`, `Quantity`, `convert()`, free-text unit parsing.
- `core/domain/ingredients.py`: `Ingredient` (canonical concept) and `Allergen`.
- 21 unit tests.

**Decisions**
| Decision | Why |
|---|---|
| Three dimensions (mass, volume, count) with base units g / ml / each | Same-dimension conversion becomes one multiplication. |
| Cross-dimension conversion always goes **through grams** | One hub instead of an N×N table. Volume↔count works in two hops. |
| Ingredient facts (density, piece weight) are *passed in* to `convert()` | `quantities` never needs to know about specific ingredients, so it has no dependencies. |
| Missing facts raise `IncompatibleUnitsError` instead of guessing | A silent guess here would produce a wrong shopping list. Callers decide the fallback (e.g., ask the user, or treat the item as "need one pack"). |
| pydantic models, `frozen=True` | Validation at the boundary (LLM output, feeds), JSON for tool I/O and LangGraph state, and immutability makes shared state safe. |
| Floats, not Decimal, for quantities | Cooking amounts are approximate. Money will use Decimal in the pricing step. |
| Ingredient ids namespaced `ing:...` | Prevents mixing ingredient ids with SKU ids or recipe ids in logs and state. |
| US customary cooking volumes | Pilot is a US metro. Metric units work; other countries' cup sizes are a placeholder (step 1b). |

**Not yet**
- Approximate pantry amounts ("about half a bag", "some"): pantry model, step 2.
- Ingredient-specific units ("clove" of garlic, "can" of tomatoes): handled at the SKU and
  recipe layer, as an ingredient-specific `EACH` with a piece weight.

---

## Step 1b: Measurement-system placeholder (review feedback)

- `MeasurementSystem` (US, UK, METRIC, AUSTRALIAN) and a `system` field on `Quantity`,
  defaulting to US. Only US cup/tbsp/tsp/fl oz sizes are filled in.
- Asking for an unfilled system raises `UnsupportedMeasurementSystemError` rather than
  quietly using US sizes. To add one, add its sizes to `_SYSTEM_FACTORS`.
- g, kg, oz, lb, ml and l are the same in every system.

## Step 2: Pantry, recipes, gap analysis

**Built:** `pantry.py`, `recipes.py`, `gap.py` (`analyze_gap`, `GapReport.coverage`).

| Rule | Why |
|---|---|
| Result per ingredient: HAVE, CHECK, PARTIAL, MISSING, STAPLE | CHECK lets the app ask instead of guessing. |
| CHECK when the amount is unknown, units can't convert, confidence < 0.7, or the pantry only has the generic kind | Each would otherwise cause a wrong "you have it" or an unnecessary trip. |
| A specific item satisfies a generic need (yellow onion → onion), not the reverse | The reverse is uncertain, so it is CHECK. |
| Specific needs consume stock first; several recipes share one stock | The same onion is never counted twice. |
| Repeated recipe lines are merged before comparing | Butter "for the pan" plus "for the sauce" is one need. |
| Staples are assumed unless listed in `out_of` | Salt should never cause a shopping trip. |
| Coverage: essential = 1, optional = 0.25, staples excluded, CHECK counts as on hand | Ranks recipes by how much real shopping they need. |

**Thresholds to tune with real data:** 0.7 confidence, 0.25 optional weight.

**Not yet:** expiry dates, ingredient substitutions (step 4, where they trade off against an
extra stop), ranking several recipes (needs a recipe repository, step 5).

## Step 3: Sourcing (products and pack sizes)

**Built:** `sourcing.py` (`Product`, `Offer`, `source_needs`), `ontology.py` (hierarchy helpers
moved out of `gap.py` so both can use them), `examples/step3_demo.py`.

**Output:** for every item to buy, one chosen product per store, with pack count, cost and
chance of being in stock. This grid is the optimizer's input.

| Rule | Why |
|---|---|
| `Product` (what it is) is separate from `Offer` (price and stock at one store) | They change at different rates and come from different feeds. |
| Default: least leftover, but not more than 3 packs when a bigger one exists | Avoids both waste and a basket of tiny packs. `BEST_UNIT_PRICE` is the alternative. |
| Prefer products at least 60% likely in stock; else take the most likely | A perfect pack size is no use if the shelf is empty. |
| Allergen products are removed before ranking | Hard safety filter, never a trade-off or a model decision. |
| Unit mismatch: one pack, `amount_verified=False` | The UI can say "check the size" instead of guessing. |
| Money is `Decimal` | Exact cents. |
| CHECK lines are not sourced | The user confirms them first; a "no" turns them into MISSING. |

**Not yet:** mixing pack sizes of one item, substitutions (step 4), real catalog adapter (step 5).

## Step 4: Trip optimizer (in-store)

**Built:** `optimizer.py` (`plan_trips`), `examples/step4_demo.py`.

**Method:** try every ordered route of 0..3 stores and keep the lowest score (in minutes):

    travel + 8 per extra stop + money above the cheapest price (at $20/h)
    + miss penalty x chance of not getting the item   (essential 90, optional 10)

| Rule | Why |
|---|---|
| Optional items: 10-minute penalty | Product decision: worth a short detour only. |
| Price counts only as the premium over the cheapest offer | Otherwise skipping an item would look like "saving money". |
| A later stop that also sells the item raises its chance of being found | Rewards a backup store; visit order matters. |
| Labels compare only routes that get the most essentials | Else "fastest" is always staying home. |
| "Cheapest" compares only routes getting at least the recommended items | Different baskets have incomparable prices (found by running the demo). |
| Skipped optional items report the extra minutes to get them | Lets the user overrule the default. |
| An item sold at a stop on the route is always bought | No separate "leave it out to save money" option. |

**Tunable guesses:** 8, $20/h, 90, 10 (`TripPreferences`).

**Not yet (step 4b):** substitutions, online delivery/pickup. Also: store opening hours,
and limiting candidates to the nearest ~10 stores (adapter, step 5).

## Step 4b: Substitutions and online ordering

**Built:** `substitutions.py`, substitute-aware `source_needs`, `OnlineOption` and delivery/pickup
in `plan_trips`, `examples/step4b_demo.py`.

| Rule | Why |
|---|---|
| Substitutions are one-way, with a quality (0-1) and a ratio | 1 onion = 3 shallots; the reverse is not implied. |
| Within a store, a likely exact item beats any substitute | Swaps only fill holes. |
| A substitute costs (1 - quality) x 30 minutes | Lets it compete against an extra stop. |
| Substitutes at home are suggested, never applied | The user decides; amounts are not checked. |
| An order is a one-store route: fee + wait (5 min per hour), no travel if delivered | One scoring method for going and ordering. |
| Order price includes the fee | Comparable totals. |
| "Fastest" and "fewest stops" cover in-store trips only | Delivery has no travel but arrives hours later. |
| Best pickup and best delivery are always shown | The user asked for online as an alternative. |

**Assumptions to verify with the conglomerate:** online prices equal shelf prices, and the
picker's chance of finding an item equals the shopper's.

**Not yet:** placing the order (order draft, confirmation token: graph and adapter steps),
substitute allergens beyond the product's own tags, several substitutes for one item in one plan.

## Step 4c: Review fixes

- "Cheapest" is shown only if it saves at least $2 (`TripPreferences.min_saving_to_show`).
- Added D10 (online vs in-store price and stock) and D11 (picker vs shopper find rate) to the
  design document's open questions. `plan_trips` accepts separately sourced `online_needs`.

## Step 5: Ports, service, sample metro

**Built:** `core/ports.py`, `core/service.py`, `core/domain/recommend.py`,
`adapters/memory/` (made-up metro: 5 stores, 13 products, 4 recipes),
`examples/step5_demo.py`.

| Rule | Why |
|---|---|
| Ports are `Protocol`s; adapters inherit nothing | Real systems plug in without touching the core. |
| A test fails if `core/` imports an adapter | Keeps the hosting escape hatch honest. |
| Price and availability are separate ports, both taking a channel | Different feeds; online may differ from in-store. |
| Stock estimates carry `as_of` and `basis` onto each offer | The UI can say how fresh a number is. |
| Allergen check covers every recipe ingredient; unknown ingredient = unsafe | Fail closed. |
| Planning a recipe re-checks allergens | The id may come from the model or a button, not from our list. |
| Only the 10 nearest stores are considered | Keeps route search small. An item sold only farther away shows as unavailable. |

**Simplifications:** straight-line travel times; synchronous calls (price, stock and travel
lookups run one after another, and may need to be parallel for the latency target).

**Not yet:** order placement, model client, event logging (steps 6-8).

## Step 6: Agent graph (LangGraph)

**Built:** `core/graph.py`, `core/views.py`, `core/model.py`, `core/orders.py`,
`adapters/memory/scripted_model.py` and `orders.py`, `examples/step6_demo.py`.
`service.check_gap` applies the user's answers to "do you have this?".

| Rule | Why |
|---|---|
| The model only turns text into structured data | Everything else is code. |
| Unknown ingredient names are shown back, never guessed | A wrong match gives a wrong shopping list. |
| Pantry, unsure items, recipe, plan and order each pause for the user | The agent recommends; the user commits. |
| Nothing with a side effect runs before an `interrupt()` | A resumed node runs again from the top. |
| Button answers are checked against what was shown | Client input is not trusted. |
| Typed text at any pause is re-read; with a recipe chosen, it is re-planned | Users change their minds. |
| Orders need a token bound to the draft and customer, 10-minute lifetime, single use | Chat text or the model can't place an order. |
| State is plain JSON | Any checkpoint store works; screens read it directly. |

**Found while testing:** "garlic" was unrecognised because the ingredient was named
"garlic clove". Synonym coverage in the real ontology matters.

**Not yet:** suggested sides (needs pairing data), photo and loyalty pantry input, suggesting
swaps you have at home on screen, delivery slots and payment reference, re-checking price at
order time, coarsening location before it is checkpointed, keeping used tokens in a database.

## Step 7: A2UI screens, plus review points from step 6

**Built:** `core/ui/composers.py`, `core/ui/catalog.json` (6 components), `core/session.py`
(text or button press in, text + A2UI out), `examples/step7_demo.py`.

**A2UI 1.0 facts relied on** (a2ui.org specification, read 2026-12-18): messages carry
`"version": "1.0"` and one of `createSurface`, `updateComponents`, `updateDataModel`,
`deleteSurface`, `callRendererFunction`, `agentFunctionResponse`; component properties are flat;
bindings are `{"@path": "/json/pointer"}`; a button declares `action.event {name, context}`;
catalogs need `protocolVersion: "1.0"`; MIME type (A2A binding) `application/a2ui+json`.

| Rule | Why |
|---|---|
| Fixed templates; the model writes no UI | Always valid, costs no tokens, can't be injected. |
| Basic catalog for headings and buttons, ours for domain components | Less for the app team to build. |
| A new surface per pause; presses on old surfaces are ignored | Old buttons stay visible in chat. |
| A conversation is bound to one customer | A guessed thread id is not enough. |
| Each screen accepts only its own button names | Client input is not trusted. |
| Confirmation token sits in the button, not the data model | It isn't editable or shown. |
| Every screen has a text fallback | Plain chat clients, transcripts, evaluation. |

**Review points handled**
- Prices, fee and slot are re-checked at order time; any change needs a new confirmation.
- Time slots; swaps from home (offered, never assumed); suggested sides.
- Found on the way: the allergen filter relied only on product tags. It now also checks the
  ingredient, for products, swaps and sides.

**Still open**
- Photo and purchase-history pantry input: needs the vision model and loyalty data (step 8 on).
- Payment method reference; stock (not only price) re-check at order time.
- A live trip map and order-status screen; showing how fresh stock figures are.
- Messages are structurally tested, **not validated against the official JSON schemas**, and no
  real renderer has drawn them yet.

## Step 8: Model gateway

**Built:** `adapters/gateway/client.py` (OpenAI-compatible HTTP client), `core/llm_model.py`
(prompts), `core/explain.py` (explanations and their check), `.env.example`,
`examples/step8_live_check.py`. Tests use a fake gateway; **no real model has been called yet.**

Databricks base URL: `https://<workspace-host>/ai-gateway/mlflow/v1`
([Azure docs](https://learn.microsoft.com/en-us/azure/databricks/ai-gateway/query-model-services)).
The docs recommend the newer Responses API; we use chat completions because LiteLLM and API
Management accept it too.

| Rule | Why |
|---|---|
| Code asks for a tier; config names the model | Swap models without code changes. |
| Only the message and ingredient names are sent | No identity or location leaves our system. |
| Replies are validated; one re-ask on bad JSON, one retry on passing errors | Models and networks fail sometimes. |
| https only; errors never include the token | The token travels with every call. |
| Differences are computed in code and given to the model | Models are unreliable at arithmetic. |
| Explanation is rejected if it has a number or store not in the facts | A template is used instead. |

**Limits of the check:** a real number used wrongly, numbers spelled as words, claims like
"cheapest", and unknown store names get through. Evaluate on real output before launch.

**Not yet:** vision (photo pantry), embeddings, prompt evaluation set, tracing, timing of the
reasoning call against the 5-second target.

## Step 9a: Lakebase storage

Step 9 is split: **9a storage** (this), 9b Model Serving host, 9c Vector Search.

**Built:** `adapters/databricks/lakebase.py` (schema, connection pool, pantry, profiles, used
confirmations, LangGraph Postgres checkpointer), `credentials.py`, `tests/adapters/`.
Tested against local Postgres 16; **not yet against a Lakebase instance.**

| Rule | Why |
|---|---|
| Plain Postgres SQL | Works on Lakebase, Azure Database for PostgreSQL or a laptop. |
| A new password for each new connection; connections recycled after 45 min | Lakebase tokens last 60 min ([Azure docs](https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/external-apps-connect)). |
| Confirmation use is one atomic insert, stored as a hash | Works once across all servers. |
| Pantry save is one transaction | No half-saved pantry. |
| Location rounded to 3 decimals (about 100 m) before it is stored | Conversations are persisted. |
| `setup()` runs at deployment, not at app start | Servers need no permission to create tables. |

**Still open**
- Stored conversations are never deleted: needs a retention period and a cleanup job.
- Two messages from one customer at the same moment could overwrite each other's pantry change.
- A stored conversation includes the confirmation token; keep database access restricted.
- Catalog, price and stock still come from sample data (synced tables come with real feeds).

## Step 9b: Web server for Databricks Apps

**Hosting changed.** Databricks now recommends against Model Serving for new agents. Chosen
instead: our own FastAPI server on Databricks Apps (not the Agent Bricks server, whose request
format is fixed).

**Built:** `adapters/http/` (server and start-up), streaming in `core/session.py`,
`setup_database.py`, `app.yaml`, `requirements.txt`, `tests/adapters/test_http.py`.
Checked: fresh install, real server, local Postgres, HTTP calls. **Not deployed to Databricks.**

| Rule | Why |
|---|---|
| Server-Sent Events: progress, screens, text, done | Something appears at once. |
| `X-Edge-Key` + `X-Customer-Ref` required | Only API Management may say who the customer is. |
| Without `PANTRY_DEV=1` every setting is required | A deployment can't silently run on stand-ins. |
| Errors mid-stream give a generic message | No internals leak. |

**To verify on a workspace:** `app.yaml` and `requirements.txt` install; which port variable Apps
sets; request and streaming time limits; service-principal call from API Management;
Lakebase sign-in.

**Still open**
- API Management must *overwrite* `X-Customer-Ref` from the validated login (step 10).
- Orders are held in each instance's memory until the real order system is connected.
- No rate limit here (belongs in API Management); two simultaneous messages in one conversation
  are not serialised.

## Step 10: Azure front door and Azure Maps

**Built:** `edge/apim-policy.xml`, `adapters/azure/maps.py`, `tests/adapters/test_azure.py`.
**Tested against fakes only:** no API Management or Maps account has been used.

| Rule | Why |
|---|---|
| APIM validates the login, then overwrites customer id, edge key and authorization | A client can't pose as someone else. |
| Customer id is a hash of the login subject | The agent never sees the retailer's id. |
| 30 requests a minute per customer | Limits abuse and model cost. |
| APIM swaps the customer token for a service principal token, cached 50 min | Databricks only accepts its own identities. |
| `buffer-response="false"` | Events arrive as produced. |
| Maps down or unroutable: straight-line estimate, not cached | A plan beats an error. |
| Matrix cached 30 min per rounded origin | Fewer calls; traffic ages. |

**To verify:** the policy loads in APIM; the `all-apis` token scope and `subscription-key` header
name (not stated on the pages read); Maps cost per request.

**Still open:** the screen doesn't say when times are estimates; store-to-store times are not
precomputed; the hash is unkeyed, so guessable subjects could be matched to ids.

## Step 10 fixes

- The app's routes moved to `/api/v1/...` and APIM calls them there: Databricks Apps accepts
  token calls only under `/api/`
  ([docs](https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/connect-local)).
  Clients still call `/v1/...` on APIM.
- The customer id is now a keyed hash (HMAC, `pantry-customer-ref-key`), replacing the unkeyed
  one noted as open above.

## Step 9c: recipe search by meaning

**Built:** `RecipeSearch` port, `adapters/databricks/recipe_search.py` (Databricks AI Search,
formerly Vector Search), `deploy/databricks/recipe_index.py`, a keyword stand-in for local work.
**Tested against fakes only.**

| Rule | Why |
|---|---|
| Search returns ids only; recipes come from our catalog | A stale index can't invent or alter a recipe. |
| Allergen, time and pantry ranking run after search | Safety never depends on a similarity score. |
| Search down or not set up: suggest as before | It is a nicety, not a dependency. |
| Nothing fits: say so, then show other recipes | No pretending a match. |
| Only the few words describing the dish are searched | Not the whole message. |

**Also:** API Management now returns 502 if it can't get a Databricks token.
**Still open:** no timeout of our own on search calls; the index is refreshed by hand.

## Step 11: pantry from a photo

**Built:** `POST /api/v1/conversations/{id}/photos`, `core/images.py`, a photo prompt, an optional
vision model. **Tested against fakes only; no real model has seen a photo.**

| Rule | Why |
|---|---|
| The photo is never stored; only names seen enter the conversation | Kitchen photos are personal. |
| EXIF, comments and trailing data are removed first | They can hold the user's location. |
| JPEG only, 4 MB | One format to clean; the app converts and shrinks. |
| The user confirms the list and types amounts | A model can't judge quantity, and can be wrong. |
| Seen names go through the same ingredient list | Text in a photo can't become an action. |

**Still open:** an item confirmed without an amount replaces the saved one, as in chat. Removing
EXIF also removes the rotation flag. Loyalty history and saved lists are not built.

## Step 12: web front end

**Built:** `web/` (plain HTML, CSS and JavaScript modules, no dependencies) and
`adapters/http/dev_web.py`.

| Choice | Why |
|---|---|
| No framework or build step | Nothing to install or audit; six components don't need one. |
| Our own small A2UI renderer | Covers only what our server sends; easy to read. |
| Server text is never treated as HTML; strict content policy | Stops injected scripts. |
| Photos shrunk to JPEG in the browser | Smaller upload, correct rotation, no hidden details. |
| The edge key stays on the server in local use | A browser must never hold it. |

**Tried** in the built-in browser with the stand-in model: typed pantry, recipe, side, quick check,
store comparison, pickup checkout, time change, order, photo upload, dark mode, phone width, delivery cart and cancel.
**Not tried:** a real model, placing a delivery order, choosing an in-store trip, screen readers, other browsers.
**For a retailer app:** set `window.PANTRY_CONFIG` (`apiBase`, `getToken`, `locations`). The page
and API Management on different addresses also need a CORS policy, not written yet.

## Step 13: saved pantry and recent purchases

**Built:** "show my pantry" and "add from my purchases", both on the confirm screen; a
`PurchaseHistory` port with made-up data. **No real loyalty data is connected.**

| Rule | Why |
|---|---|
| Purchases start unticked | Buying something doesn't mean it is still there. |
| History is read only when asked | Past purchases are personal. |
| The saved list is replaced by what the user confirms | That is how items get removed. |
| A button message with no list changes nothing | A broken client must not empty the pantry. |
| Adding an item without an amount keeps the known amount | Fixes the loss noted in step 11. |

**Still open:** a real loyalty adapter and the retailer's consent rules; perishables are not aged out.

## Step 14: retention, one turn at a time, estimated times

| Rule | Why |
|---|---|
| Conversations untouched for 30 days are deleted, checked daily by the server | They hold messages and a rough location. |
| Saved pantry and profile are kept | They are the customer's own data. |
| A second message during a turn gets 409 | Two turns at once could corrupt the conversation or act twice. |
| The shared lock is a row that expires after 150 s | Holds no connection; a crash clears itself. |
| Travel times that are guesses say "(estimated)" | A straight-line figure shouldn't look routed. |

**Tested** against a local Postgres, not Lakebase. **Still open:** no way yet for a customer to
delete their saved data on request; the model's one-line explanation doesn't say "estimated".

## Step 15: delete my data, recipe pictures, new colours

| Rule | Why |
|---|---|
| `DELETE /api/v1/customer` removes chats, saved pantry and profile | The customer's right to be forgotten. Placed orders belong to the order system. |
| The screen warns that allergies are forgotten too | Forgetting them silently could be dangerous. |
| Refused (409), deleting nothing, while a turn is running | A running turn would write data back. |
| A turn's lock lasts 30 s and is renewed | A crashed server frees the conversation within 30 s. |
| "Travel times are estimated" is added by code | A model can't leave it out. |
| Recipes may carry a picture address | Sample pictures are drawn for this project; a retailer supplies its own. |
| Colours follow kroger.com; no logo or name used | Requested look, without passing as theirs. |

**Still open:** 30-day retention is a default to agree with privacy. Pictures from another host
need adding to the web page's content policy. Data held by the model service or logs is not covered.

## Step 16: real recipe photos

Five photos from Wikimedia Commons replace the drawings, credited on `web/credits.html`
(public domain, CC BY 2.0, CC BY-SA 3.0). Metadata is stripped. The raita picture is cacık.
Demo use: a retailer would supply its own photography.

## Step 17: one style for recipe photos

All five cropped to a close-up with the food filling the frame, at 800 by 500, with the same
slight color boost on screen. Credits state the changes. Lighting still differs between photos.

## Step 18: asking for a dish by name

A named dish was ignored by the local stand-in, and the cake asked for wasn't in the sample
data. Both fixed; the screen now says what it matched or couldn't find. The cake has no photo.

**Still not built:** the "curated + LLM fallback" choice made at the start, where the model
writes a recipe we don't hold.

## Step 19: AI recipe fallback

A named dish that no catalog title covers is written by the model (`core/recipe_writer.py`).
**No real model has been tried; the local stand-in has three fixed answers.**

| Rule | Why |
|---|---|
| Every ingredient must be on the store's list, or the draft is dropped | Allergens and products come from that list. |
| Allergy and time filters run on the result | Same rules as curated recipes. |
| Labelled "AI-written", ingredients shown | The model can still omit or misjudge; the user decides. |
| No cooking instructions | Nothing unverified about food safety. |
| Allergies are not sent to the model | Health data; code filters instead. |
| The recipe lives in the conversation only | Unreviewed text doesn't enter the catalog. |

**Still open:** no review path into the curated catalog; no sides for AI-written dishes; a
curated dish named differently ("noodles with peanut sauce") may be rewritten.

## Step 20: AI dishes get sides; our recipes aren't rewritten

- A catalog dish named a bit differently ("noodles with peanut sauce", "peanut noodle") is
  shown as ours. Extra words count only if loose ("sauce", "easy", "homemade").
- A savory AI-written main offers every curated side that passes the allergy filter.
  The model says whether it is savory; there are no real pairings for these dishes.

**Still open:** a review path for AI recipes into the catalog; a real model run.

## Step 21: review queue for AI recipes

A written recipe is queued. A reviewer runs `python -m pantry_agent.adapters.review_cli list`,
then `approve` or `reject`. Approved recipes are shown as ours; a rejected dish isn't written
again. Stored: the normalized dish name and the recipe, nothing about the customer.

| Decision | Why |
|---|---|
| A command, no web page or endpoint | Customers can never reach approval; database access is the permission. |
| Keyed by the dish asked for | Repeat requests add to a count, so reviewers see demand. |
| Unreviewed recipes are still shown, labelled | As before; only rejection blocks them. |
| Local development uses `.review-queue.json` | The command and the server are separate processes. |

**Still open:** reviewers can't edit a draft; approved recipes have no photo. The catalog plus approvals is read
on each use, which suits a pilot. The deployment needs `setup()` run again for the new table.

## Step 22: approved recipes in broader requests

"Something with butter" now finds approved recipes too: a word match on title and ingredient
names, added to the search results. The AI Search index isn't rebuilt, so approved recipes
are matched by words, not by meaning. Without any search set up, nothing changes.

## Step 23: A2UI checked against the official 1.0 schemas

All messages conform; no app code changed. `tests/conftest.py` now checks every screen any test
produces, using copies of the published schemas in `tests/a2ui_v1_0/`.

Checked: our catalog file, server messages, button messages back (also captured from the web
client), each component against its catalog, unknown properties, child and data references.
Deliberately broken messages are rejected. Needs `jsonschema` (dev dependency).

**Not covered:** rendering in an official A2UI renderer; capability negotiation and renderer
`error` messages, which we don't implement.

## Step 24: renderer errors, catalog negotiation, and a fresh start after finishing

- **Fix:** once nothing is waiting for an answer, the next message no longer re-checks the
  previous recipe.
- **Negotiation:** `GET /api/v1/capabilities`; renderers send the `A2UI-Renderer-Capabilities`
  header. Without one of our catalogs they get text only. A missing header means "both".
  Inline catalogs aren't accepted.
- **Errors:** the actions route takes A2UI `error` messages, logs them, and answers with the
  screen as text. The conversation stays paused. The web client reports screens it can't draw.

**Limits:** a text-only client can't answer the buttons, so it can't finish a flow. Renderer
function calls aren't supported (we offer none). No official renderer has been tried: the
published Angular, Lit and React packages stop at A2UI 0.9, and `@a2ui/web_core` (which has 1.0
message processing, not drawing) needs Node.

## Step 25: tried with the official A2UI library

`@a2ui/web_core` 0.18.0 (Node 26.15.1, temporary install, not part of the project):

- Its 1.0 processor accepted all 13 sampled screens and 9 button messages, and rejected six
  broken ones.
- Its basic elements drew headings, buttons and columns, with our six components plugged in
  through a throwaway wrapper around `web/components.js`. All six screens drew, and a delivery
  order went through to the real dev server.

**Found and fixed:** picking another time and pressing "Place order" ordered the old time. Only
our own page greyed the button out. The button now sends the time on screen and the server
shows the updated cart instead of ordering.

**Limits:** our six components are still our own code; `validate-color` was stubbed (theme
colours only); no visual styling comparison; repeatable only by hand.

## Step 26: answered screens shrink to a line

In the web app, once you choose, the options are replaced by one line ("Cooking: ...").
Typing something else removes the unanswered screen. Only the current screen offers choices.

## Step 27: standard components, in-place updates, client checks, negotiation

**What.** The six custom components are gone; screens use the basic catalog (Column, Row, List,
Card, Text, Image, CheckBox, ChoicePicker, TextField, Button, Modal, Divider). The session works
out the messages between the old and new screen: update in place, or delete and create.
`sameChoice` is our one function; a client without our catalog gets the same screens without it.

**Why.** Any A2UI 1.0 renderer can now draw the whole app with no code of ours.

**For your review.**
- A plain renderer looks plainer: our web app styles by component id.
- Recipes and store plans have one button per card instead of select-then-confirm.
- The sides button check and other checks are conveniences; the server does not rely on them.

**Checked.** Test suite; the official `@a2ui/web_core` accepted a sample of every message type
and drew a delivery order from start to finish (a throwaway check, not part of the tests).

## Step 28: store map and device location

**What.** The store screen shows you and the nearby stores on a map, numbered by distance, with
the nearest ringed and the recommended route drawn; "Show on map" does the same per option. The
web app can start from the device's location.

**Why this way.** The map is an SVG in a standard `Image`, so every renderer shows it and no map
service learns where the shopper is.

**For your review.** No streets; distances are straight-line (travel times still come from the
routing adapter). The sample stores are only around Chicago, so a location more than 30 miles
away is declined.

## Step 29: Azure Maps street map

**What.** `adapters/azure/static_map.py` fetches static map images with numbered pins and the
route line. The same `PANTRY_MAPS_KEY` also switches on real travel times.

**Why this way.** The server embeds the picture, so the key never reaches a browser and any
renderer can show it. A failure falls back to the plain drawing.

**For your review.** Screens carry the pictures inline, so they are much larger. The line is
straight, not the driving route (that needs the Route Directions API). Not yet tried with a
real key: run `examples/maps_live_check.py`.

## Step 30: allergy swaps, a guarded override, and an audit trail

**What.** A recipe an allergy hides can come back as an "adapted" card: `core/domain/adapt.py`
swaps ingredients using the catalog's substitution list (marked `allergy_only` so shopping
never uses them) or leaves out an optional one, then the result goes through the same `is_safe`
check as any recipe. The recipe list also shows what is hidden, each with "Ignore my allergy for
this recipe", which opens an `AllergyOverride` screen with a required tick. `core/audit.py` and
its file and Lakebase versions record the choices; `audit_report` and `GET /api/v1/choices` read them.

**Why this way.**
- The override is a button, never chat text, because a misread sentence must not switch off an
  allergy rule (the same reason chat can't remove an allergy).
- The allergens come from our own record of what the recipe contains, not from the button.
- It applies to one recipe and one allergen set: `check_gap` and shopping take a per-recipe
  waiver, and sourcing lets those products through only for the ingredients that carry the
  allergen. A new search forgets it.
- No audit log, no override: the entry is written before it takes effect, and an order with an
  ignored allergy isn't placed if its record can't be saved.
- The audit log is separate from events, which are erased with the customer; it keeps entries
  for a year under an anonymous id after "Delete my data".

**Checked.** Tests, including breaking each safeguard on purpose (tick not needed, waiver for
every recipe, audit failure ignored, shopping filter off) to see a test fail; a run against the
local server with the offline model.

**AI-written dishes.** If you ask for a dish we don't hold and an allergy holds back what the
model writes, the screen now says so ("AI wrote Paneer Tikka Masala, but it contains milk, which
you avoid") instead of "I couldn't find it", and offers a version with swaps and the guarded
override for that dish. Audit entries carry the dish title, since an AI dish's id means nothing
later. A dish a reviewer rejected gets neither. The suggested questions moved to a left pane.

**For your review.** Not tried in a browser (the screens pass the A2UI schemas). Meal plans
don't offer swaps or the override. Sides stay filtered by the allergy. The swaps are sample
data. The Lakebase table is tested on a local Postgres only; whether to offer the override at
all is a privacy, legal and food-safety decision.

## Step 31: a licensed recipe collection (optional, off by default)

When a named dish isn't in our recipes, the app can look in a recipe collection you loaded into
Databricks AI Search before asking the AI to write it. Nothing changes unless
`PANTRY_COLLECTION_INDEX` is set.

- A match must really be the dish named (same title test as for our own recipes).
- The model only reads the ingredients out (as for a pasted recipe); every ingredient must be on
  our list, or the match is skipped and the AI writes the dish as before.
- It goes to the review queue with its link and collection name, and the same allergy, diet and
  time rules apply, including swaps and the guarded override. The card is labelled "From a recipe
  collection" with the source and licence, and shows the ingredients to check.
- `deploy/databricks/collection_index.py` builds the index from a table you supply. Choosing the
  dataset and checking its licence is yours to do; none is bundled or assumed.

**Checked.** Tests with a fake index and model. **Not run** against Databricks.

### RAG, step 1: a dataset and how much of it we can use

Candidates checked (web search, not legal advice): RecipeNLG is non-commercial research only;
the Food.com and Epicurious copies on Hugging Face carry mixed labels on scraped data; TheMealDB's
free key is for development and personal use. The Wikibooks Cookbook dump (3,895 recipes, 3,817
with ingredients; its card says CC BY-SA 4.0) has the clearest source. Share-alike needs a decision
from you before customers see it.

`examples/collection_coverage.py` counts how many recipes use only ingredients on our list (word
matching, no model). Result with our 68 ingredients: **266 of 3,817 (7.0%)**. Adding the 100 most
common missing ones would give about 18%, and 400 about 37%. Most missing items are pepper, herbs,
spices, stock, vinegar and common meats. `pantry_agent.adapters.wikibooks` writes the table rows
for `deploy/databricks/collection_index.py`.

### RAG, step 2: the first 44 ingredients

Added herbs, spices, baking basics, vinegar, a few vegetables and fruit, nuts and seeds, meats and
fish, and sauces and stocks (with a product each, so they can be bought). Coverage of the
Wikibooks dump went from **7.0% to 20.7%** (789 of 3,817 recipes use only known ingredients).
Plain "pepper" now means black pepper. Allergens for the label-dependent items are guesses, set to
the safe side, and need a person's check: Worcestershire sauce (fish, soy, wheat), chicken stock and
stock cubes (wheat, soy, milk), margarine (milk, soy), chocolate chips (milk, soy), ghee (milk),
mayonnaise (egg). The collection stays demo-only (CC BY-SA is share-alike). Next gaps: crayfish and
other shellfish, coriander seed, wine, mustard, coconut, curry leaves, beans, peas, okra, buttermilk.

### RAG, step 3: measuring retrieval

56 fixed queries in `tests/data/retrieval_queries.json`: 20 exact dish names, 20 reworded, 6
misspelt, and 10 dishes that are not in the collection (including "paneer tikka masala", which
the collection only has with chicken). Each is checked against the real titles. Two numbers per
query set: whether an expected title is in the top k, and whether the app's own title test
(`title_fits`) would accept a result. The absent queries count **false accepts**: a different dish
shown as the one asked for.

Keyword baseline (BM25, no Databricks, `examples/score_retrieval.py`): expected title in the top 3
for 87% of present dishes, the app would accept a result for 89%, no false accepts. Weak spots:
spelling variants ("biriyani", "hummous"), and a bare name whose own recipe ranks below its sauce
("Pad Thai" returns "Pad Thai Sauce" first). `deploy/databricks/retrieval_eval.py` runs the same
queries on the AI Search index and logs them to MLflow. It has **not been run**, so there is no
hosted-index number yet. For a trial without Databricks, `PANTRY_COLLECTION_FILE=collection.jsonl`
in local development searches the file by keyword.

### RAG, step 4: three cheap fixes

- **Servings and time** from the Wikibooks page now go into each row's text, so the model reads
  them instead of guessing (the time rule depends on it). Rows must be rebuilt and the index
  re-synced. The method is still not kept.
- **Spelling:** `recipe_writer._SPELLINGS` maps a short, exact list of variants to one word
  (biriyani/biryani, hummous/hummus, lasagne/lasagna, omelet, yoghurt, aubergine...). It applies to
  our own recipes too. It is exact on purpose: loose matching would accept "chicken marsala" for
  "chicken masala". Typos outside the list are left to the model that reads the message and to
  the hosted search.
- **Closest title, not first result:** the app asks for 6 results, keeps those whose title fits,
  and reads the closest first ("Hummus I" before "Hummus with Sprouted Chickpea"), at most 3.

Keyword baseline after the fixes: expected title in the top 3 for 96% of present dishes (was 87%),
the app would accept a result for 96% (was 89%), still no false accepts. The remaining misses are
bare names whose own recipe ranks below a variant ("Pad Thai", "Falafel"), which the closest-title
rule now handles in the app.

