# Demo script — Manufacturing Quality Detective (3 minutes)

Run against the live app (`quality-detective-2hero`) and the published dashboard "Quality Detective — Plant Executive View". All numbers below are real, pulled from `gold_issue_cards` / `gold_daily_kpi` / `gold_machine_risk` on 2026-12-01 — if the job reruns before the pitch, re-check them, don't re-use these verbatim.

---

### 0:00–0:20 — The hook (stay on slide 1 or the Plant Risk view)

> "If you're the GM of this plant, your weekly report says defect rate is 1.57% — basically fine. But that 1.57% is costing you two million SEK every ninety days, and almost half of it comes from just three fixable problems nobody's looking at. That's what this app finds, automatically, every day."

### 0:20–0:50 — Plant risk view

Open the app's Plant Risk view.

> "Top line: 90-day cost of poor quality, defect rate, complaints. Below it, machines trending toward a quality escape right now — machine M04 is flagged **high risk**. The model caught this 22 days before the defect rate crossed 5% and stayed there — that's three weeks of lead time a weekly report would never give you."

Point at the COPQ trend and the M04 risk tile.

### 0:50–1:40 — Issue RCA: click into the biggest one

Click the top issue card (porosity on supplier lots).

> "This is the single biggest line item: three consecutive lots from supplier S3 are running 34 times the plant's baseline porosity rate. 572,000 SEK of excess cost, 51 linked customer tickets — cracked housings, leaks, showing up ten to twenty-five days after shipment, which is exactly the lag you'd expect from an in-transit defect that escapes inspection."

Scroll to the explanation and drafted action.

> "The app writes a plain-language explanation and drafts the action — here, a lot quarantine — but it doesn't execute anything. A human reviews the evidence and clicks approve or reject."

Click **Approve**.

> "That decision is now in `action_proposals`, with a timestamp and who approved it. Full audit trail, zero auto-pilot."

### 1:40–2:10 — Chat box

Type a follow-up question into the chat box, e.g. *"Which shift has the worst dimensional defect rate on L2?"*

> "The chat box answers straight off the same gold tables — no separate model to double-check, no hallucinated numbers. Ask it anything the dashboard doesn't already show."

### 2:10–2:40 — Zoom out: the executive dashboard

Switch to the published AI/BI dashboard.

> "Same story, exec view: weekly COPQ by line, the three recurring issues ranked by cost, and the full detail table underneath. This is what a plant manager keeps open, not what a data scientist opens once."

### 2:40–3:00 — Close

Return to slide 6 or just talk to camera.

> "Three issues, 888,000 SEK of avoidable cost in ninety days, caught without anyone running a Pareto analysis by hand — and every number here reconciles to one documented cost model. We validated this against three deliberately planted ground-truth problems and caught all three, correctly ranked, with a hidden eval harness the app itself can't see. Pilot ask: one plant, real data, four to six weeks, same governance — the system drafts, a person decides."

---

## Backup talking points (if there's time or a question)

- **Why trust the SEK number?** `config_copq` is one small table: scrap at unit cost, rework at 0.4h × 650 SEK/h, complaints at 4,500 SEK handling + 3× unit price for field failures. It's shown in the app footer — nothing hidden.
- **Why trust the detection?** Two-proportion z-test, lift ≥ 2×, p < 0.01, excess defects ≥ 20, and the issue has to recur across ≥ 3 distinct weeks — not a one-day blip.
- **What about the ML model's accuracy?** Its plant-wide MAE is roughly in line with a naive 7-day trailing average — because most machines are quiet and a trailing average tracks a flat line just fine. The value is on the machine that *isn't* flat: a trailing average is reactive by construction, so it only moves after the problem shows up in the data. The model moved three weeks earlier.
- **What's off the table today?** Real customer data, image-based defect detection, multiple plants, and any action the app takes without a human clicking approve.
