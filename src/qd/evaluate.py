"""Score the pipeline against the generator's ground truth. Writes only to the eval schema."""

from __future__ import annotations

import pandas as pd

TOP_K = 5
LOT_JACCARD = 2 / 3


def _matches(card: pd.Series, truth: pd.Series) -> bool:
    if card.factor != truth.factor or card.defect_type != truth.defect_type:
        return False
    if truth.factor == "lot_id":
        a, b = set(card.factor_value.split("|")), set(truth.factor_value.split("|"))
        return len(a & b) / len(a | b) >= LOT_JACCARD
    return bool(card.factor_value == truth.factor_value)


def ticket_accuracy(signals: pd.DataFrame, ticket_truth: pd.DataFrame) -> float:
    j = ticket_truth.merge(signals[["ticket_id", "defect_type"]], on="ticket_id", how="left")
    return float((j.defect_type == j.true_defect_type).mean())


def eval_results(
    cards: pd.DataFrame,
    storyline_truth: pd.DataFrame,
    signals: pd.DataFrame,
    ticket_truth: pd.DataFrame,
    run_ts: pd.Timestamp,
) -> pd.DataFrame:
    acc = ticket_accuracy(signals, ticket_truth)
    top = cards.head(TOP_K).reset_index(drop=True)
    rows = []
    for _, t in storyline_truth.iterrows():
        hit = next(((i, c) for i, c in top.iterrows() if _matches(c, t)), None)
        rows.append(
            {
                "run_ts": run_ts,
                "storyline_id": t.storyline_id,
                "detected": hit is not None,
                "rank": hit[0] + 1 if hit else None,
                "issue_id": hit[1].issue_id if hit else None,
                "ticket_extraction_accuracy": round(acc, 4),
            }
        )
    return pd.DataFrame(rows).astype({"rank": "Int64"})
