# Demo deployment on Databricks Free Edition (close to $0)

This is the conference-demo path: sample data, non-commercial Free Edition
use, and no Azure services. It replaces the API Management front door and
Azure Maps from [deployment-checklist.md](../../docs/deployment-checklist.md)
with two things Databricks Apps already does: it hosts the web page and it
checks the workspace login itself (`PANTRY_SERVE_WEB=1`, see
`adapters/http/app_web.py`).

**Expect to fix things: nothing here has run against a real Free Edition
workspace yet.**

## 0. Before you start

- A Databricks Free Edition account (sign up at databricks.com; serverless-only,
  fair-use quota, non-commercial use)
- This repo cloned into the workspace (Repos → Add repo → GitHub → piumallick/pantry-to-plate)
- The Databricks CLI signed in: `databricks auth login`

## 1. Models (no deployment needed)

- [ ] List the model services and pick a fast one and a strong one:

```bash
databricks ai-gateway list-model-services --parent schemas/system.ai --view BASIC
```

- [ ] Note both full names for `app.yaml` (`PANTRY_MODEL_FAST`, `PANTRY_MODEL_REASONING`)
- [ ] Free Edition runs them within quota at no cost; exceeding fair usage stops
      compute for the rest of the day

## 2. Database (Lakebase — one project allowed)

- [ ] Create a Lakebase project, branch and endpoint; note the host, database and
      endpoint (`projects/<id>/branches/<id>/endpoints/<id>`)
- [ ] Create the tables:

```bash
export PANTRY_DB_CONNINFO="host=<lakebase host> dbname=<database> user=<your email> sslmode=require"
export PANTRY_LAKEBASE_ENDPOINT=projects/<id>/branches/<id>/endpoints/<id>
python -m pantry_agent.adapters.databricks.setup_database
```

**Check:** prints "Tables are ready."

## 3. The app (Databricks Apps — up to 3, stopped after 24 h)

- [ ] `databricks apps create pantry-agent`
- [ ] Three secrets, added to the app as resources with exactly these names:

| Resource name | Value |
|---|---|
| `edge-key` | `openssl rand -hex 32` |
| `confirm-secret` | another `openssl rand -hex 32` |
| `gateway-token` | a PAT from your Free Edition account. **Give it a long lifetime** — the default is short, and a demo that fails on an expired token is the avoidable kind. Set a calendar reminder to rotate it. |

- [ ] Give the app's service principal access to both models (EXECUTE on the
      model services, plus USE CATALOG/SCHEMA on system.ai), and in Lakebase:

```sql
GRANT USAGE ON SCHEMA pantry TO "<app client id>";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA pantry TO "<app client id>";
```

- [ ] Fill the `<...>` values in `app.yaml` (workspace host, model names, Lakebase
      host/endpoint). `PANTRY_SERVE_WEB=1` is already set: the app serves the web
      page and uses the signed-in workspace user as the customer.
- [ ] Upload and deploy (confirm the commands against the current docs):

```bash
databricks sync . /Workspace/Users/<you>/pantry-agent
databricks apps deploy pantry-agent --source-code-path /Workspace/Users/<you>/pantry-agent
```

**Check:** open the app URL — it asks you to log in; the page loads; a message
("I have chicken thighs and garlic", location around Chicago) streams events;
restart the app and the conversation is still there (Lakebase).

## 4. Measure: allergy parsing in MLflow

- [ ] Open `deploy/databricks/allergy-eval-mlflow` and run it in `rules` mode
      (free, deterministic) to check the harness, then `live` mode for the real
      numbers. The run appears under the `pantry-allergy-parsing` experiment with
      `right` / `missed` / `added` / `other` metrics.
- The set is 29 synthetic messages — small by design; the notebook says so, and
      so should any slide that shows the numbers.

## 5. Optional: recipe search by meaning (one AI Search endpoint)

- [ ] In a notebook with the repo installed, set the names at the top of
      `deploy/databricks/recipe_index.py` and run it
- [ ] Add the index to the app as a resource (can select), uncomment
      `PANTRY_SEARCH_INDEX` in `app.yaml`, redeploy

## 6. Optional: a licensed recipe collection (not yet run)

- [ ] Load a licensed recipe table, set the names in `deploy/databricks/collection_index.py`,
      run it, then set `PANTRY_COLLECTION_INDEX` in `app.yaml`. See section 5c of
      `docs/deployment-checklist.md`. AI Search is inside Databricks, so the Free Edition's
      outbound-internet limits don't matter here.

## Demo-day checklist

- [ ] Restart the app first: Free Edition apps stop 24 hours after their last
      start/update (restartable any time)
- [ ] Backup video of the full flow, cued up
- [ ] Quota headroom: don't burn the fair-use budget the morning of the talk
- [ ] The `gateway-token` PAT is still valid

## Known limits on this path (say them on stage)

- Non-commercial, no SLA, fair-use quota; compute can stop for the rest of the day
- Outbound internet is restricted to trusted domains — irrelevant here, because
  every model call goes to the AI Gateway inside the platform
- Sample data: stores, prices, stock and orders are made up
- The web page is served by the app itself, so the app's CAN USE list is the
  guest list; keep it to demo users
