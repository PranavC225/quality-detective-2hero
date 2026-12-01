"""Gold + eval build in pandas. The Databricks job reuses this after bronze/silver; tests run it locally."""

from __future__ import annotations

from typing import NamedTuple

import pandas as pd

from qd import evaluate, gold, impact, rca, risk
from qd.generate import generate


class Build(NamedTuple):
    tables: dict[str, pd.DataFrame]  # quality_detective schema
    eval_tables: dict[str, pd.DataFrame]  # quality_detective_eval schema, never read by the app
    metrics: dict


def build_gold(t: dict[str, pd.DataFrame]) -> tuple[dict[str, pd.DataFrame], dict]:
    """t: cleaned source tables keyed without the bronze_ prefix."""
    signals = gold.keyword_signals(t["tickets"], t["shipments"], t["batches"])
    gbq = gold.batch_quality(t, signals)
    cards = rca.issue_cards(gbq, t["inspections"], t["products"], signals)
    mr, metrics = risk.machine_risk(t["sensor_readings"], gbq)
    tables = {
        "config_copq": gold.config_copq(),
        "gold_ticket_signals": signals,
        "gold_batch_quality": gbq,
        "gold_daily_kpi": gold.daily_kpi(gbq),
        "gold_root_cause_lift": rca.lift_table(gbq, t["inspections"], t["products"], signals),
        "gold_issue_cards": cards,
        "action_proposals": rca.action_proposals(cards),
        "gold_machine_risk": mr,
        "config_fix": impact.config_fix(),
        "gold_fix_impact": impact.fix_impact(
            cards, gbq, t["inspections"], t["products"], signals, t["sensor_readings"], metrics["model"]
        ),
    }
    return tables, metrics


def run_local(seed: int = 42) -> Build:
    d = generate(seed=seed)
    t = {k.removeprefix("bronze_"): v for k, v in d.items() if k.startswith("bronze_")}
    tables, metrics = build_gold(t)
    run_ts = pd.Timestamp.now(tz="UTC").tz_localize(None)
    ev = evaluate.eval_results(
        tables["gold_issue_cards"],
        d["eval_storyline_truth"],
        tables["gold_ticket_signals"],
        d["eval_ticket_truth"],
        run_ts,
    )
    eval_tables = {
        "storyline_truth": d["eval_storyline_truth"],
        "ticket_truth": d["eval_ticket_truth"],
        "eval_results": ev,
    }
    return Build({**{k: v for k, v in d.items() if k.startswith("bronze_")}, **tables}, eval_tables, metrics)
