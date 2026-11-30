# SPEC: Manufacturing Quality Detective (Team 2Hero)

Diggibyte x Databricks Business Value Hackathon, Hack Day 2026-12-01. Submission 15:45, build freeze 14:30.

Jury question: "If you were the general manager, would you invest in putting this into production?"
Everything below serves one answer: yes, because it finds the costly recurring quality problems, proves why, puts a SEK figure on each one, and drives a human-approved fix.

## 1. Product in one paragraph

A plant quality manager opens the app. Plant risk view: which recurring issues cost the most SEK in the last 90 days, which machines are drifting toward a quality escape right now, and the cost of poor quality (COPQ) trend. They click an issue. RCA view: the evidence (lift by machine, shift, supplier lot; sensor trend; linked customer complaints), a plain-language explanation, and a drafted 8D / quarantine proposal that a human approves or rejects. A chat box answers follow-up questions over the gold tables.

## 2. Non-negotiables (event guidelines)

- Data, compute, model hosting: Databricks only. Local container runs are for dev tests on tiny N; the real build runs as a Databricks serverless job.
- Models only via Unity Gateway, `system.ai.<model>` (e.g. `system.ai.databricks-claude-sonnet-4-5`). No OpenRouter or other external model in the solution.
- Only catalog `team_2hero`. Schemas: `team_2hero.quality_detective` (solution), `team_2hero.quality_detective_eval` (answer key, eval job only).
- No secrets in code, prompts or repo. Auth via Databricks CLI profile / app service principal.
- Human approval for consequential actions (quarantine, 8D). App writes proposals; never acts.
- Label prototype limitations in the app footer and the deck: synthetic data, planted storylines.

## 3. Synthetic plant

Seeded generator (`src/qd/generate.py`, `seed=42`), 120 days ending 2026-11-30.

| Entity | Shape |
|---|---|
| Lines | `L1`, `L2`, `L3`, 3 machines each: `M01`..`M09` (CNC machining, M04 is on L2) |
| Shifts | `day` 06-14, `evening` 14-22, `night` 22-06 |
| Products | 4 pump-housing variants `P100`..`P400` with unit cost / price in SEK |
| Suppliers | `S1`..`S4` (aluminium castings), lots `LOT-<supplier>-<nnn>` |
| Batches | about 1 per machine per shift per day, 40-120 units each |
| Sensors | hourly per machine: vibration_mm_s, spindle_temp_c, coolant_pressure_bar, torque_nm |
| Customers | 25 Nordic B2B customers |
| Tickets | complaint / support tickets, free text, some linked to a shipment |

### Planted storylines (ground truth lives only in the eval schema)

| ID | Storyline | Mechanism | Signature in data |
|---|---|---|---|
| ST1 | Bearing drift on M04 | Spindle bearing wears from day -45; vibration rises roughly linearly, ahead of defects | `surface_finish` defect rate on M04 climbs from about 1% to about 9%; tickets mention rough surface, noise, leaks at seal face |
| ST2 | Bad supplier lots | Three consecutive S3 lots received around day -60 have porosity | `porosity` defects on any machine using those lots (about 7%); part of it escapes inspection, shows up 10-25 days after shipment as "cracked housing / leaking" tickets |
| ST3 | Night-shift calibration gap on L2 | Calibration on L2 is skipped on most night shifts from day -30 | `dimensional` defects on L2 night batches rise with hours since calibration; few complaints (caught in-house), high rework cost |

Background noise: base defect rate about 1.2% spread over all defect types, random tickets about delivery, invoices, and unrelated issues.

## 4. Tables (contract; columns are fixed so dashboard and deck can be built against them)

Schema `team_2hero.quality_detective`.

### Bronze (raw, as generated)

- `bronze_machines(machine_id, line_id, machine_type, install_date)`
- `bronze_products(product_id, product_name, unit_cost_sek, unit_price_sek)`
- `bronze_suppliers(supplier_id, supplier_name, country)`
- `bronze_material_lots(lot_id, supplier_id, material, received_date)`
- `bronze_batches(batch_id, product_id, line_id, machine_id, shift, operator_id, lot_id, start_ts, end_ts, units_produced)`
- `bronze_sensor_readings(machine_id, ts, vibration_mm_s, spindle_temp_c, coolant_pressure_bar, torque_nm)`
- `bronze_calibrations(machine_id, ts, shift, technician_id)`
- `bronze_inspections(inspection_id, batch_id, ts, defect_type, units_defective, disposition)`; one row per batch x defect type found; disposition is `scrap` or `rework`
- `bronze_shipments(shipment_id, batch_id, customer_id, ship_date, units, escaped_defective_units)`; `escaped_defective_units` is hidden from the solution (moved to eval in silver)
- `bronze_customers(customer_id, customer_name, country, segment)`
- `bronze_tickets(ticket_id, customer_id, shipment_id, created_ts, channel, subject, body)`; `shipment_id` nullable

### Silver (typed, deduplicated, quality rules applied)

Same names with `silver_` prefix. Rules: non-null keys, `units_defective <= units_produced`, sensor values in physical range (out-of-range rows go to `silver_quarantine_rows` with a reason).

### Gold

| Table | Grain | Key columns |
|---|---|---|
| `gold_batch_quality` | batch | batch_id, prod_date, product_id, line_id, machine_id, shift, lot_id, supplier_id, units_produced, units_defective, defect_rate, scrap_units, rework_units, copq_sek, avg_vibration_mm_s, avg_spindle_temp_c, hours_since_calibration, complaint_count |
| `gold_daily_kpi` | date x line | prod_date, line_id, units_produced, units_defective, first_pass_yield, copq_sek, complaints |
| `gold_root_cause_lift` | factor value x defect type | factor (`machine_id`, `shift`, `line_shift`, `supplier_id`, `lot_id`, `product_id`), factor_value, defect_type, batches, units, defect_rate, baseline_rate, lift, excess_defects, excess_copq_sek, p_value, first_seen, weeks_present, rank |
| `gold_issue_cards` | detected recurring issue | issue_id, title, defect_type, factor, factor_value, lift, excess_copq_sek_90d, projected_copq_sek_next_30d, linked_ticket_count, evidence (JSON), explanation, recommended_action, status |
| `gold_machine_risk` | machine x day | machine_id, risk_date, predicted_defect_rate, actual_defect_rate, risk_band (`low`/`watch`/`high`), top_drivers (SHAP, JSON) |
| `gold_ticket_signals` | ticket | ticket_id, customer_id, created_ts, defect_type, product_hint, severity, linked_batch_id, linked_lot_id, linked_machine_id, method (`ai_query` or `keyword`) |
| `config_copq` | parameter | param, value, unit, note |
| `action_proposals` | proposal | proposal_id, issue_id, action_type (`8D`, `quarantine_lot`, `maintenance_order`, `calibration_rule`), draft_text, status (`proposed`/`approved`/`rejected`), decided_by, decided_ts |

Eval schema `team_2hero.quality_detective_eval`: `storyline_truth(storyline_id, factor, factor_value, defect_type, start_date)`, `ticket_truth(ticket_id, true_defect_type)`, `eval_results(run_ts, storyline_id, detected, rank, issue_id, ticket_extraction_accuracy)`. The app, agent and Genie get no grant on this schema.

## 5. COPQ model (in `config_copq`; deck and app use the same numbers)

| param | value | unit |
|---|---|---|
| scrap_cost | product unit_cost_sek | SEK / unit |
| rework_hours_per_unit | 0.4 | h |
| rework_rate | 650 | SEK / h |
| complaint_handling | 4 500 | SEK / ticket |
| field_failure_multiplier | 3 x unit_price_sek | SEK / complaint-linked unit |

`copq_sek = scrap_units * scrap_cost + rework_units * rework_hours_per_unit * rework_rate + complaints * (complaint_handling + field_failure_multiplier * unit_price_sek)`.

## 6. Detection and ML

1. Lift analysis: per factor value and defect type, defect rate vs plant baseline over 90 days; two-proportion z-test; keep lift >= 2, p < 0.01, excess defects >= 20; rank by excess COPQ. Recurring = present in >= 3 distinct weeks.
2. Issue cards: merge overlapping findings (a lot inside a supplier, a machine inside a line) by keeping the most specific factor with the highest excess COPQ.
3. Early warning: gradient-boosted model (sklearn `HistGradientBoostingRegressor`) predicting next-day defect rate per machine from lagged sensor stats, hours since calibration, lot, shift mix. Logged to MLflow (experiment under `/Workspace/Hackathon/Teams/team-2hero/`), SHAP top drivers written to `gold_machine_risk`. Time-based split; report MAE vs naive baseline.
4. Ticket extraction: `ai_query('system.ai.<model>', ...)` with a JSON response schema (defect_type, product_hint, severity). Fallback when `QD_LLM_ENABLED=false` or no model access: keyword rules. Linking: ticket -> shipment -> batch -> lot / machine.

## 7. Acceptance criteria

- [ ] AC1 One command builds everything on Databricks: `databricks bundle deploy && databricks bundle run qd_build`.
- [ ] AC2 Generator is deterministic for a seed; local pytest on small N passes in the container.
- [ ] AC3 All three storylines appear in `gold_issue_cards` top 5, each with the correct factor value (eval: 3 of 3).
- [ ] AC4 ST1 is flagged by `gold_machine_risk` (M04 `high`) at least 7 days before its defect rate passes 5%.
- [ ] AC5 Every issue card has a SEK figure; the plant 90-day COPQ total reconciles with `gold_batch_quality.copq_sek`.
- [ ] AC6 Ticket extraction accuracy vs ground truth is reported in `eval_results` (keyword baseline tonight, `ai_query` once access lands).
- [ ] AC7 App: 2 views (Plant risk, Issue RCA) + chat, loads in < 5 s against the warehouse, approve/reject writes to `action_proposals`.
- [ ] AC8 Nothing in the solution reads `quality_detective_eval`.
- [ ] AC9 Footer and deck label: synthetic data, prototype.

## 8. Plan and split

### Tonight (Claude, overnight)

1. Generator + local tests (AC2).
2. Asset bundle + job: bronze -> silver -> gold, lift RCA, issue cards, COPQ, GBM + SHAP in MLflow, eval (AC1, AC3-AC6 keyword path).
3. App skeleton: Streamlit, 2 views, approve/reject, chat stub with deterministic SQL answers; styled after the reference UI; deployed as `quality-detective-2hero`.
4. Grants for the app service principal: USE CATALOG / USE SCHEMA / SELECT on `quality_detective`, MODIFY on `action_proposals`, CAN_USE on the warehouse.

### Tomorrow: Pranav + Claude

- Switch ticket extraction to `ai_query` once model access lands; rerun eval.
- Chat: Genie space over gold (budget USD 50) or an agent tool-calling over the gold tables; LLM-written issue explanations and 8D drafts.
- End-to-end run, fix, build freeze 14:30, backup screen recording, submit by 15:45.

### Tomorrow: Teammate

- Pitch deck (5-6 slides): problem, live demo flow, SEK business case from `config_copq` + `gold_issue_cards`, architecture on one slide, "why this matters for all 16 logos" slide, rollout plan.
- Demo script (3 min) and executive dashboard (Databricks AI/BI dashboard over `gold_daily_kpi` and `gold_issue_cards`).
- Uses OpenRouter only as a personal coding assistant, never in the solution.

## 9. Out of scope

Real customer data, image-based defect detection, multi-plant, streaming ingestion, automatic actions without approval, Lakeflow Declarative Pipelines (stretch only, after gold is done).
