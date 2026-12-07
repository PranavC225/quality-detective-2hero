"""Print the headline results of a local build: `python -m qd.report [seed]`."""

from __future__ import annotations

import sys

import pandas as pd

from qd.pipeline import run_local


def main(seed: int = 42) -> None:
    b = run_local(seed)
    gbq, cards, mr = b.tables["gold_batch_quality"], b.tables["gold_issue_cards"], b.tables["gold_machine_risk"]

    w = gbq[gbq.prod_date > gbq.prod_date.max() - pd.Timedelta(days=90)]
    rate = w.units_defective.sum() / w.units_produced.sum()
    print(f"Plant, last 90 days: COPQ SEK {w.copq_sek.sum():,.0f}, defect rate {rate:.2%}")

    print("\nHidden evaluation (planted storylines vs. issue cards):")
    ev = b.eval_tables["eval_results"][["storyline_id", "detected", "rank", "issue_id", "ticket_extraction_accuracy"]]
    print(ev.to_string(index=False))

    print("\nTop issue cards:")
    top = cards[["issue_id", "title", "lift", "excess_copq_sek_90d", "linked_ticket_count"]].head(3)
    print(top.to_string(index=False))
    print(f"Excess COPQ of the top 3 issues: SEK {top.excess_copq_sek_90d.sum():,.0f}")

    m04 = (
        gbq[gbq.machine_id == "M04"].groupby("prod_date")[["units_defective", "units_produced"]].sum().rolling(7).sum()
    )
    crossing = (m04.units_defective / m04.units_produced > 0.05).idxmax()
    first_high = mr[(mr.machine_id == "M04") & (mr.risk_band == "high")].risk_date.min()
    print(
        f"\nEarly warning: M04 first flagged high on {first_high.date()}, 7-day defect rate first above 5% on "
        f"{crossing.date()}, lead time {(crossing - first_high).days} days"
    )
    m = b.metrics
    print(
        f"Plant-wide MAE: model {m['mae']:.4f} vs naive 7-day average {m['mae_naive_7d']:.4f} "
        f"({m['n_scored']} machine-days)"
    )


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 42)
