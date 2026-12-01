# Quality Detective: demo video script (Team 2Hero)

Target length: about 3 minutes. Screen 1920x1080.

The jury question is: "If you were the general manager, would you invest in putting this into production?" Every scene builds toward "yes, start with a pilot".

## Assets

| Asset | Path / URL |
|---|---|
| Frame of reference image | `resources/deck/video/01_problem.png` |
| Data model image | `resources/deck/video/02_schema.png` |
| Live app (Databricks SSO) | https://quality-detective-2hero-7474658283989058.aws.databricksapps.com |
| Local fallback | http://localhost:8501 |

The app tabs are: **Plant risk**, **Business case**, **Issue RCA** and **Ask**.

## Recording rules for Claude in Chrome

- Before recording, open the app once and wait for the tiles to load. Close the Streamlit sidebar if it is open.
- Show each image full screen, for example by opening the PNG in a new tab with zoom set to fit.
- Move the mouse slowly. Hover over each number while the voiceover says it.
- Do not scroll faster than the voiceover.
- Narrate the voiceover lines word for word. The numbers come from the live app, so do not round them in other ways.

---

## Scene 1: Frame of reference (0:00 to 0:25)

**Screen:** `01_problem.png`. First hover over the five-step journey, then over the SEK 1.99M figure, then over the red bar.

**Voiceover:**
> Picture yourself as the general manager of this plant. You have 3 lines, 9 CNC machines and 3 shifts, and you make pump housings, valve bodies and gear covers from 4 suppliers' castings. Your weekly report says 1.57% defects, which looks fine.
> But a defect crosses five systems: the supplier lot sits in the ERP, the machine and shift in the MES, scrap in the QMS, escapes in logistics, and the customer complaint arrives in support tickets 10 to 25 days later. No single system shows the whole path.
> Add up scrap, rework, complaint handling and field failures, and the plant lost 1.99 million kronor in 90 days. 45% of that comes from 3 hidden root causes that can be fixed. The question is which ones, and whether fixing them is worth the money.

## Scene 2: Where the defects come from (0:25 to 0:50)

**Screen:** `02_schema.png`. Hover over the left column first, then the centre box, then the right column.

**Voiceover:**
> This is the data behind it, all in Unity Catalog on Databricks. On the left are the raw plant systems: what made each batch (supplier lots, machines, sensor readings, calibrations), and where the defect shows up (inspections, shipments and customer tickets).
> The batch is the grain. One Databricks job joins everything into one row per batch, with its cost of poor quality. An LLM served on Databricks reads every free-text complaint and tags its defect type.
> On the right are the gold tables that power each tab of the app you are about to see.

## Scene 3: Plant risk (0:50 to 1:15)

**Screen:** Open the app URL. Click the **Plant risk** tab. Hover over the KPI tiles. Then hover over machine **M04** in the risk table or chart.

**Voiceover:**
> First, which machine needs attention. An ML model trained on sensor drift and calibration history scores each machine. M04, a 5-axis CNC on line 2, is flagged high risk. In this data the model catches its drift about 16 days before the defects spike, which leaves time to recalibrate instead of scrapping parts.

## Scene 4: Business case (1:15 to 1:55)

**Screen:** Click the **Business case** tab. Hover over the headline tiles in this order: invest, savings, payback, 3-year net. Then scroll to the per-issue table and hover over the Confidence column. Click the **Machine** option in the Issue / Line / Machine toggle. Scroll to "other problem areas", then to the trust note.

**Voiceover:**
> Now the question the general manager cares about: is it worth it? Rolling this out and fixing the three issues costs about 1.76 million kronor, including 240 thousand a year to run it. We predict savings of 2.85 million a year, with a payback of 8.1 months and a 3-year net of about 6.06 million kronor. Defects go down by 42%.
> These are predictions, so each issue shows its confidence. The M04 surface-finish fix is high confidence: it saves about 2.1 million a year and pays back in under a month. The night-shift dimensional issue is low confidence, so we say so.
> Switch to the machine view, and M04 alone carries 22% of the cost. Below that are smaller problem areas to watch, such as evening porosity. The trust note shows how the baseline is computed, so nobody has to take the numbers on faith.

## Scene 5: Issue RCA (1:55 to 2:25)

**Screen:** Click the **Issue RCA** tab. Select **ISS-001** (porosity, supplier S3). Hover over the lift, the lots and the ticket count. Then click the **Approve** button on the drafted action and wait for the confirmation.

**Voiceover:**
> Each detected issue gets a root-cause card. ISS-001 is porosity traced to three lots from supplier S3. The defect rate is 34 times the baseline, and 51 customer tickets confirm it. It cost 572 thousand kronor.
> The system drafts the corrective action, but it does not act alone. A quality engineer reviews the proposal and approves it. A human stays in the loop.

## Scene 6: Ask (2:25 to 2:45)

**Screen:** Click the **Ask** tab. Type `Which shift has the worst dimensional defect rate on L2?` and press Enter. Wait for the answer, then hover over it.

**Voiceover:**
> And for questions nobody built a dashboard for, the plant manager just asks in plain language. The answer comes straight from the same governed gold tables, using a model served on Databricks.

## Scene 7: Close (2:45 to 3:05)

**Screen:** Go back to the **Business case** tab and show the headline tiles. You can also show `01_problem.png` again.

**Voiceover:**
> So, would we invest? Yes, but in steps. On this data the payback is 8.1 months, and even the low case pays back in about 14 months. This prototype runs on synthetic data from one simulated plant, with three planted issues, and it found all three. Our ask is a pilot: one real plant, real data, 4 to 6 weeks, to confirm the savings before a full rollout.
> Quality Detective, by Team 2Hero.

---

## Backup facts (if a juror asks)

- **Cost of poor quality:** scrap at unit cost, plus rework at 0.4 hours × 650 SEK/hour, plus complaints at 4,500 SEK + 3× unit price.
- **Detection rule:** lift ≥ 2 vs the 90-day baseline, p < 0.01, ≥ 20 excess defects, recurring ≥ 3 weeks.
- **Baseline:** the defect rate outside the segment over the last 90 days.
- **ISS-001 savings:** 0 now, because the bad lots are already used up. About 2.32M a year if the problem recurs.
- **Synthetic data:** 120 days, 3,240 batches, seed 42. The evaluation set is kept separate and the app never reads it.
