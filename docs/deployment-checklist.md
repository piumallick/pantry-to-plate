# Deployment checklist: first run on real services

**Nothing here has been run against a real Databricks or Azure account.** Expect to fix things.
Do the parts in order; each ends with a check. Stop at the first failed check.

Rules while you work:
- Keys and tokens go into `.env` (ignored by git), Databricks secrets or Key Vault. Never into a
  file that is committed, or into a chat.
- Use a development workspace. Stores, prices and orders are still **made-up sample data**, so
  no real customer should use this.

## 0. Before you start

- [ ] An Azure Databricks workspace with AI Gateway, Lakebase and Databricks Apps available
- [ ] An Azure subscription where you can create API Management and Azure Maps
- [ ] The [Databricks CLI](https://learn.microsoft.com/en-us/azure/databricks/dev-tools/cli/),
      signed in: `databricks auth login --host https://<workspace-host>`
- [ ] A fresh copy of the code, installed, with tests passing:

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]" && .venv/bin/pytest
```

## 1. Models (no deployment needed)

- [ ] Pick a fast model and a stronger one in AI Gateway; note their full names
- [ ] `cp .env.example .env`, then fill in the URL, token and both names
- [ ] Run:

```bash
set -a && source .env && set +a && .venv/bin/python examples/step8_live_check.py
```

- [ ] Photo check: add a JPEG of some food to the command, for example
      `.venv/bin/python examples/step8_live_check.py ~/Pictures/fridge.jpg`. If the reasoning model
      can't read images, set `PANTRY_MODEL_VISION`

**Check:** most messages show PASS and the explanation "Passes the check: True". Note any FAIL
and the model used.

## 2. Database (Lakebase)

- [ ] Create a Lakebase project; note the host, database and endpoint
      (`projects/<id>/branches/<id>/endpoints/<id>`)
- [ ] Add to `.env` (your own sign-in is used here):

```
PANTRY_DB_CONNINFO="host=<lakebase host> dbname=<database> user=<your email> sslmode=require"
PANTRY_LAKEBASE_ENDPOINT=projects/<id>/branches/<id>/endpoints/<id>
```

- [ ] Create the tables:

```bash
set -a && source .env && set +a && .venv/bin/python -m pantry_agent.adapters.databricks.setup_database
```

**Check:** prints "Tables are ready." The `pantry` schema holds `pantry_item`,
`customer_profile`, `used_confirmation`, `event` and `checkpoint*` tables. Run it again after
an upgrade: it adds new tables and columns (the `audit_entry` table arrived later).

## 3. Travel times (Azure Maps)

- [ ] Create an Azure Maps account; copy a subscription key into `.env` as `PANTRY_MAPS_KEY`
- [ ] Run `.venv/bin/python examples/maps_live_check.py`, then open `azure-map.jpg`: check the
      pins, labels and route line
- [ ] Check the Azure Maps terms for attribution and for caching map images (the server keeps
      them in memory for up to an hour), and that sending positions to Maps is approved

**Check:** done in part 5, from the app's logs.

## 4. The app (Databricks Apps)

- [ ] Create the app: `databricks apps create pantry-agent`
- [ ] Store four secrets and add them to the app as resources with exactly these names:

| Resource name | Value |
|---|---|
| `edge-key` | new random string, 32+ characters (`openssl rand -hex 32`) |
| `confirm-secret` | another new random string |
| `maps-key` | the Azure Maps key |
| `gateway-token` | a token allowed to call the two models |

- [ ] Note the app's service principal (its client id). In Lakebase, add a role for it, then
      give it the tables:

```sql
GRANT USAGE ON SCHEMA pantry TO "<app client id>";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA pantry TO "<app client id>";
```

- [ ] Give the app permission to query both models
- [ ] Fill the `<...>` values in `app.yaml`. They are not secrets, but **this repository may
      become public**, so edit your deployment copy and don't commit real hostnames
- [ ] Upload and deploy (confirm the commands against the current docs):

```bash
databricks sync . /Workspace/Users/<you>/pantry-agent
```

```bash
databricks apps deploy pantry-agent --source-code-path /Workspace/Users/<you>/pantry-agent
```

**Check:** the app's log shows the server listening and no "is not set" error. If it fails to
install or to bind its port, note the message: `requirements.txt` and the port variable are
unconfirmed.

## 5. Call the app directly

You need **CAN USE** on the app. Set `APP_URL`, `EDGE_KEY` (the `edge-key` value) and `TOKEN`
(from `databricks auth token`) in your shell, then:

```bash
curl -sN "$APP_URL/api/v1/conversations/checklist-0001/messages" \
  -H "Authorization: Bearer $TOKEN" -H "X-Edge-Key: $EDGE_KEY" -H "X-Customer-Ref: tester" \
  -H "Content-Type: application/json" \
  -d '{"text":"I have chicken thighs and garlic","location":{"lat":41.88,"lon":-87.64}}'
```

- [ ] Events arrive: `progress`, `a2ui`, `text`, `done`
- [ ] Restart the app, then send another message to the same conversation: it still remembers
- [ ] Continue to a shopping plan (button presses go to `.../actions`). Or ask for help turning
      this into a script
- [ ] App logs show **no** "Azure Maps unavailable" warning

The sample stores are around Chicago, so keep that location.

## 5b. Recipe search (optional; Databricks AI Search, formerly Vector Search)

- [ ] In a Databricks notebook with the repository installed (`%pip install ".[search]"`), set the
      names at the top of `deploy/databricks/recipe_index.py` and run it
- [ ] Add the index to the app as a resource (permission: can select), uncomment
      `PANTRY_SEARCH_INDEX` in `app.yaml`, redeploy

**Check:** "cook something with rice" lists rice dishes first; the app logs show no "Recipe search
failed" warning. The package calls, the table property and the permissions are untested.

## 5c. Licensed recipe collection (optional, off by default, not yet run)

Lets a named dish we don't hold be found in an outside recipe collection you loaded, before the
AI writes one. It never fetches from the web.

- [ ] Read the dataset's licence and terms first; many are research-only or forbid showing the
      recipes to customers. Keep its name, licence and link in the table
- [ ] Load a table with columns `recipe_id, title, text, source, license, url`; set the names at
      the top of `deploy/databricks/collection_index.py` and run it in a notebook
- [ ] Add the index as an app resource (can select), uncomment `PANTRY_COLLECTION_INDEX` in
      `app.yaml`, redeploy

- [ ] Run `deploy/databricks/retrieval_eval.py` and compare with `python examples/score_retrieval.py
      collection.jsonl` (the keyword baseline, which needs no Databricks). The hosted index should
      beat it, and have no false accepts on the "absent" queries

**Check:** ask for a dish that is in the collection but not in our recipes; the card says "From a
recipe collection" with the source and licence, and it appears in the review queue with the link.
Dishes with an ingredient we don't list are skipped; the AI's version is written instead.
Untested on a workspace: the index columns, permissions and package calls.

## 6. The front door (API Management)

- [ ] Create API Management (**not** the Consumption tier)
- [ ] Create a service principal for it, give it **CAN USE** on the app, and nobody else beyond
      your testers
- [ ] Create the named values listed at the top of `edge/apim-policy.xml`
- [ ] Add an API with the three POST operations `messages`, `actions` and `photos`
      under `/v1/conversations/{id}/`, plus `DELETE /v1/customer`, `GET /v1/capabilities`, `GET` and `PUT /v1/profile`, and
      `POST /v1/feedback/not-found`;
      apply the policy
- [ ] Keep request and response body logging off for this API

**Checks**
- [ ] The policy saves without errors (the C# expressions have never been compiled)
- [ ] No login token: 401. Expired token: 401
- [ ] With a valid login **and** your own `X-Customer-Ref: someone-else` header, the app treats
      you as yourself
- [ ] Two different logins cannot open each other's conversation (403)
- [ ] Events arrive one by one, not all at the end
- [ ] The 31st request within a minute: 429
- [ ] The Databricks token request succeeds (scope `all-apis` is unconfirmed)

## 6b. Recipe review

- [ ] Run part 2's database setup again if it ran before the `recipe_review` table existed.
- [ ] Name who reviews AI-written recipes, and give only them (and the app) write access.
- [ ] With the database settings loaded:
      `.venv/bin/python -m pantry_agent.adapters.review_cli list`, then `approve "<key>"` or
      `reject "<key>"`. Check allergens and amounts before approving.

## 7. Measure

- [ ] Time to the first event (target under 1.5 s)
- [ ] Time to the plan comparison screen (target under 5 s)
- [ ] A turn that runs longest still completes (no platform timeout)
- [ ] Azure Maps and model cost for 100 test conversations

## Known gaps before any real user

- The allergy override and audit trail (`audit_entry`) are a prototype: agree with privacy and
  legal whether customers may ignore an allergy at all, the warning's wording, and the one-year
  retention after "Delete my data". Have food safety review the swaps (milk to coconut milk,
  butter to oil, shrimp to tofu are sample data)
- Sample catalog, stores, prices, stock and order system
- No payment step
- Cooking steps, shelf lives, diet facts and offers are sample content; have food safety and
  allergen data reviewed before real customers see it
- Event tracking has no opt-out or consent step, and events are kept for a year; agree both
  with privacy
- Conversations are deleted after 30 days (`PANTRY_RETENTION_DAYS`); agree the period with privacy
- Secrets have no rotation plan
- The web app is a prototype: it isn't hosted anywhere or embedded in the retailer's app
- The store map draws straight lines, not driving routes. Without `PANTRY_MAPS_KEY` it has no
  streets either. The Azure Maps images haven't been tried with a real key
- Recipe photos are stand-ins from Wikimedia Commons; use the retailer's own
- Kroger-like colours: get brand approval before presenting it as Kroger
