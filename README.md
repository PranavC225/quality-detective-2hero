# Quality Detective

Team 2Hero's entry to the Diggibyte x Databricks Business Value Hackathon (1 December 2026).

A plant's weekly report says the defect rate is about 1.6%, which looks fine. Quality Detective joins production batches, machine sensors, quality inspections and customer complaints, and shows what that rate hides: which recurring problems cost the most, why they happen, what they will cost if nothing changes, and whether fixing them pays back. It drafts the fix (an 8D or a lot quarantine), and a person approves or rejects it. The app never acts on its own.

The data is synthetic. A seeded generator builds a 120-day pump-housing plant (3 lines, 9 CNC machines, 4 suppliers, 25 customers) and plants three problems with known answers. The answers live in a separate evaluation schema that the app, the pipeline and the chat cannot read, so detection is checked instead of asserted.

Built by Pranav Chandode (data generator, pipeline, detection and ML, app) and Vinay Keswani (pitch deck, executive dashboard, demo script). The full product spec and acceptance criteria are in [SPEC.md](SPEC.md).

## Results

From the seed-42 build. Every number below is reproduced by the steps in the next section.

| Result | Value |
|---|---|
| Planted problems detected by the hidden evaluation | 3 of 3, ranked 1, 2 and 3 |
| Biggest issue: three supplier S3 lots, porosity | 34.1x baseline, SEK 572 620 excess cost in 90 days, 51 linked complaints |
| Excess cost of the three recurring issues, 90 days | SEK 888 110 of SEK 1 985 770 total cost of poor quality |
| Early warning on machine M04 (bearing drift) | flagged high on 22 Oct, 16 days before its 7-day defect rate crossed 5% (7 Nov) |
| Plant-wide MAE of the early-warning model | 0.0087, vs 0.0081 for a naive 7-day average |

The model is slightly worse than a trailing average plant-wide, because most machines are quiet and a flat average tracks them well. Its value is on the one machine that drifts, where it moved 16 days before the defect rate did.

### Plant risk

The three recurring issues ranked by excess cost, the machines drifting toward a quality escape, and the M04 risk trend with the day it was flagged.

![Plant risk view](docs/img/plant-risk.png)

### Issue RCA

The evidence for one issue (lift, weekly defect rate, sensor and calibration comparison, linked complaints), the other suspects from the lift analysis, and the proposed action waiting for a human decision.

![Issue RCA view](docs/img/issue-rca.png)

### Business case

Predicted saving and payback per fix, with a low case, and where the 90-day cost comes from.

![Business case view](docs/img/business-case.png)

### Ask

Questions mapped to fixed SQL over the gold tables.

![Ask view](docs/img/ask.png)

The screenshots are from the app running locally on the seed-42 build (`QD_LOCAL=1`, added on 7 December 2026, after the event, so the results can be reproduced without the hackathon workspace). The Plant risk and Issue RCA figures match the run on Databricks on 1 December. The Business case tab does not: the Databricks run showed SEK 2 846 867 predicted savings per year and an 8.1-month payback, the local build SEK 3 143 944 and 7.3 months. The likely cause is that on Databricks the tickets were classified by an LLM through `ai_query`, while the local build uses the keyword fallback. The Ask tab caption and Genie link describe the Databricks run, and the 8D drafts locally come from the rule fallback, not the LLM.

## Reproduce the results

Everything runs in the `dev` container; nothing is installed on the host. You need Docker.

1. Build the container:

   ```sh
   docker compose build dev
   ```

2. Run the tests. They encode the acceptance criteria from [SPEC.md](SPEC.md): deterministic generator, all three planted problems in the top 5, M04 flagged at least 7 days before 5%, costs that reconcile, and so on.

   ```sh
   docker compose run --rm dev python -m pytest -q
   ```

   Expected: `16 passed`.

3. Print the results table above:

   ```sh
   docker compose run --rm -e PYTHONPATH=src dev python -m qd.report
   ```

4. Run the app locally on an in-memory DuckDB copy of the gold tables:

   ```sh
   docker compose run --rm -e PYTHONPATH=src:app -e QD_LOCAL=1 dev \
     streamlit run app/app.py --server.headless true --server.port 8501
   ```

   Open http://localhost:8501. The compose service uses host networking, so the port is reachable directly. Approve and Reject write to the local copy and reset when the app restarts.

Local mode runs the same pandas build the Databricks job uses after bronze and silver (`src/qd/pipeline.py`), and translates the app's Databricks SQL to DuckDB with sqlglot (`app/local_db.py`). The evaluation schema is never loaded into the app, locally or on Databricks.

## Run it on Databricks

This is how it ran at the event. You need a workspace with Unity Catalog, a SQL warehouse and serverless jobs.

1. Point the bundle at your workspace: change `targets.dev.workspace.host` in `databricks.yml`, then log in with `databricks auth login` inside the container (`docker compose run --rm dev bash`).
2. Set the variables in `databricks.yml` (or pass `--var name=value`): `catalog`, `schema`, `eval_schema`, `experiment` (MLflow experiment path), `warehouse_id`, and optionally `llm_model` (a `system.ai.*` model) to turn on `ai_query` ticket extraction and LLM-written 8D drafts. An empty `llm_model` uses the keyword and rule fallbacks.
3. Build everything with one command:

   ```sh
   databricks bundle deploy && databricks bundle run qd_build
   ```

   The job runs bronze, silver (row-level quality rules, rejected rows to `silver_quarantine_rows`), gold, the lift analysis, the early-warning model logged to MLflow, the issue cards and the hidden evaluation (`eval_results` in the eval schema).
4. Deploy `app/` as a Databricks App (Streamlit). Set `QD_WAREHOUSE_ID` and `QD_SCHEMA` in `app/app.yaml`. Grant the app's service principal `USE CATALOG`, `USE SCHEMA` and `SELECT` on the solution schema, `MODIFY` on `action_proposals`, and `CAN_USE` on the warehouse. Give it no grant on the eval schema.
5. Optional: `resources/dashboards/qd_executive.lvdash.json` is the executive AI/BI dashboard (deployed by the bundle), and `genie/space.json` is the Genie space config over the gold tables.

## How it works

```
generator -> bronze -> silver -> gold (batch quality, daily KPI, cost of poor quality)
                                   |-> lift analysis -> issue cards (SEK per issue) -> app (approve / reject)
                                   |-> early-warning model (GBM + SHAP, MLflow) -> machine risk
                                   |-> ticket extraction (ai_query or keywords) -> linked complaints
eval schema (hidden answer key) -> eval job only
```

- **Lift analysis** (`src/qd/rca.py`): each machine, shift, line-shift, supplier, lot and product is compared with the plant baseline for each defect type. A finding is kept only with a lift of at least 2, p < 0.01 on a two-proportion z-test, at least 20 excess defects, and presence in at least 3 distinct weeks. Overlapping findings merge into one issue card, ranked by excess cost.
- **Cost of poor quality** (`src/qd/gold.py`, `config_copq`): scrap at unit cost, rework at 0.4 h x 650 SEK/h, 4 500 SEK per complaint plus 3x unit price for a field failure. The app and the deck use the same table.
- **Early warning** (`src/qd/risk.py`): `HistGradientBoostingRegressor` predicts next-day defect rate per machine from lagged sensor statistics, hours since calibration, lot and shift mix. SHAP top drivers are shown next to each risk band.
- **Business case** (`src/qd/impact.py`): predicted defect rate after each fix from the plant's own history, savings per year, payback, and a low case.

## Limitations

- Synthetic data with planted problems: detecting them checks the method, not performance on a real plant.
- One plant, batch processing, no streaming and no image-based inspection.
- Plant-wide, the early-warning model does not beat a naive average; see Results.
- Fix costs and the rollout cost in the business case are assumptions in `config_fix`, for plant finance to replace with quotes.
