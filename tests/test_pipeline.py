import json

import numpy as np
import pandas as pd
import pytest

from qd.pipeline import Build, run_local


@pytest.fixture(scope="module")
def build() -> Build:
    return run_local(seed=42)


def test_ac3_all_storylines_in_top5(build: Build) -> None:
    ev = build.eval_tables["eval_results"]
    assert len(ev) == 3
    assert ev.detected.all(), ev.to_string()
    assert (ev["rank"] <= 5).all()


def test_ac4_m04_flagged_a_week_before_5pct(build: Build) -> None:
    gbq = build.tables["gold_batch_quality"]
    m04 = gbq[gbq.machine_id == "M04"].groupby("prod_date")[["units_defective", "units_produced"]].sum()
    roll = m04.rolling(7).sum()
    crossing = (roll.units_defective / roll.units_produced > 0.05).idxmax()
    mr = build.tables["gold_machine_risk"]
    first_high = mr[(mr.machine_id == "M04") & (mr.risk_band == "high")].risk_date.min()
    assert first_high <= crossing - pd.Timedelta(days=7), (first_high, crossing)


def test_ac4_no_other_machine_high_in_st1_window(build: Build) -> None:
    mr = build.tables["gold_machine_risk"]
    window = mr[(mr.risk_date >= "2026-10-17") & (mr.risk_date <= "2026-11-07")]
    assert set(window[window.risk_band == "high"].machine_id) <= {"M04", "M05"}


def test_ac5_copq_on_cards_and_reconciles(build: Build) -> None:
    cards, gbq = build.tables["gold_issue_cards"], build.tables["gold_batch_quality"]
    kpi = build.tables["gold_daily_kpi"]
    assert cards.excess_copq_sek_90d.notna().all() and (cards.excess_copq_sek_90d > 0).all()
    assert np.isclose(kpi.copq_sek.sum(), gbq.copq_sek.sum())
    recent = gbq[gbq.prod_date > gbq.prod_date.max() - pd.Timedelta(days=90)]
    assert cards.excess_copq_sek_90d.sum() <= recent.copq_sek.sum()


def test_ac6_ticket_accuracy_reported(build: Build) -> None:
    acc = build.eval_tables["eval_results"].ticket_extraction_accuracy
    assert acc.notna().all() and (acc >= 0.8).all() and (acc <= 1).all()


def test_ac8_eval_tables_kept_apart(build: Build) -> None:
    assert not set(build.tables) & set(build.eval_tables)
    assert not any("truth" in k for k in build.tables)


def test_actions_need_human_approval(build: Build) -> None:
    ap = build.tables["action_proposals"]
    assert (ap.status == "proposed").all() and ap.decided_by.isna().all()


def test_8d_prompt_grounded_in_card(build: Build) -> None:
    from qd.rca import eight_d_prompt

    for _, card in build.tables["gold_issue_cards"].iterrows():
        p = eight_d_prompt(card)
        assert card.issue_id in p and card.recommended_text in p and "D8 Closure" in p
        assert f"SEK {card.excess_copq_sek_90d:,.0f}" in p


def test_risk_model_close_to_naive(build: Build) -> None:
    m = build.metrics
    assert m["mae"] <= 1.1 * m["mae_naive_7d"]
    drivers = json.loads(build.tables["gold_machine_risk"].top_drivers.iloc[-1])
    assert len(drivers) == 3


def test_fix_impact_predicted_per_issue(build: Build) -> None:
    fi = build.tables["gold_fix_impact"]
    cards = build.tables["gold_issue_cards"]
    assert set(fi.issue_id) == set(cards.issue_id)
    assert (fi.defect_rate_after < fi.defect_rate_now).all()
    assert fi.share_of_issue_removed.between(0, 1).all()
    assert (fi.savings_low_sek_year <= fi.savings_sek_year).all()
    assert (fi.savings_sek_year <= fi.savings_high_sek_year).all()
    m04 = fi[fi.issue_id.isin(cards[cards.factor_value == "M04"].issue_id)].iloc[0]
    assert "risk model counterfactual" in json.loads(m04.prediction_sources)
