"""Lift-based root cause analysis, issue cards and action proposals (SPEC section 6.1-6.2)."""

from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd

from qd.gold import COMPLAINT_HANDLING_SEK, FIELD_FAILURE_MULTIPLIER, REWORK_HOURS_PER_UNIT, REWORK_RATE_SEK

FACTORS = ["machine_id", "shift", "line_shift", "supplier_id", "lot_id", "product_id"]
MIN_LIFT, MAX_P, MIN_EXCESS, MIN_WEEKS = 2.0, 0.01, 20.0, 3
OVERLAP_DROP = 0.5
OVERDUE_H = 8.0  # hours since calibration beyond one shift
LABEL = {
    "surface_finish": "Surface finish",
    "porosity": "Porosity",
    "dimensional": "Dimensional",
    "burr": "Burr",
    "assembly": "Assembly",
}
FACTOR_LABEL = {
    "machine_id": "machine",
    "shift": "shift",
    "line_shift": "line/shift",
    "supplier_id": "supplier",
    "lot_id": "material lots",
    "product_id": "product",
}


class _Frame:
    """Per-batch arrays for one analysis window, so any batch subset can be scored quickly."""

    def __init__(
        self,
        gbq: pd.DataFrame,
        inspections: pd.DataFrame,
        products: pd.DataFrame,
        signals: pd.DataFrame,
        window_days: int,
    ):
        end = gbq.prod_date.max()
        g = gbq[gbq.prod_date > end - pd.Timedelta(days=window_days)].copy()
        g["line_shift"] = g.line_id + "|" + g["shift"]
        g["week"] = g.prod_date - pd.to_timedelta(g.prod_date.dt.day_of_week, unit="D")
        self.g = g.reset_index(drop=True)
        self.end = end
        insp = inspections[inspections.batch_id.isin(g.batch_id)]
        comp = signals[(signals.defect_type != "none") & signals.linked_batch_id.notna()]
        idx = pd.Index(self.g.batch_id)
        price = self.g[["batch_id", "product_id"]].merge(products, on="product_id", how="left").set_index("batch_id")
        self.defects: dict[str, np.ndarray] = {}
        self.copq: dict[str, np.ndarray] = {}
        self.tickets: dict[str, pd.DataFrame] = {}
        for dt in LABEL:
            i = insp[insp.defect_type == dt]
            sc = i[i.disposition == "scrap"].groupby("batch_id").units_defective.sum().reindex(idx, fill_value=0)
            rw = i[i.disposition == "rework"].groupby("batch_id").units_defective.sum().reindex(idx, fill_value=0)
            tk = comp[comp.defect_type == dt]
            nc = tk.groupby("linked_batch_id").size().reindex(idx, fill_value=0)
            self.defects[dt] = (sc + rw).to_numpy(float)
            cost = (
                sc * price.unit_cost_sek
                + rw * REWORK_HOURS_PER_UNIT * REWORK_RATE_SEK
                + nc * (COMPLAINT_HANDLING_SEK + FIELD_FAILURE_MULTIPLIER * price.unit_price_sek)
            )
            self.copq[dt] = cost.to_numpy(float)
            self.tickets[dt] = tk
        self.units = self.g.units_produced.to_numpy(float)

    def stats(self, mask: np.ndarray, dt: str) -> dict:
        u, d = self.units, self.defects[dt]
        uv, dv, ur, dr = u[mask].sum(), d[mask].sum(), u[~mask].sum(), d[~mask].sum()
        rv = dv / uv if uv else 0.0
        base = dr / ur if ur else 0.0
        pool = (dv + dr) / (uv + ur)
        se = math.sqrt(pool * (1 - pool) * (1 / max(uv, 1) + 1 / max(ur, 1))) if 0 < pool < 1 else 0.0
        z = (rv - base) / se if se else 0.0
        excess = dv - base * uv
        cv = self.copq[dt][mask].sum()
        wk = pd.DataFrame({"week": self.g.week[mask], "u": u[mask], "d": d[mask]}).groupby("week").sum()
        hot = wk[(wk.d > 0) & (wk.d / wk.u > 2 * base)]
        recent = mask & (self.g.prod_date > self.end - pd.Timedelta(days=28)).to_numpy()
        ur28, dv28 = u[recent].sum(), d[recent].sum()
        exc28 = max(dv28 - base * ur28, 0.0)
        cost_per_def = cv / dv if dv else 0.0
        return {
            "batches": int(mask.sum()),
            "units": int(uv),
            "defects": int(dv),
            "defect_rate": rv,
            "baseline_rate": base,
            "lift": rv / base if base else float("inf"),
            "excess_defects": excess,
            "excess_copq_sek": max(excess, 0.0) * cost_per_def,
            "p_value": 0.5 * math.erfc(z / math.sqrt(2)),
            "first_seen": _streak_start(wk.index, set(hot.index)),
            "weeks_present": len(hot),
            "projected_copq_sek_next_30d": exc28 * cost_per_def * 30 / 28,
            "weekly": [{"week": str(w.date()), "rate": round(float(r.d / r.u), 4)} for w, r in wk.iterrows() if r.u],
        }

    def mask(self, factor: str, values: list[str]) -> np.ndarray:
        return self.g[factor].isin(values).to_numpy()


def lift_table(
    gbq: pd.DataFrame, inspections: pd.DataFrame, products: pd.DataFrame, signals: pd.DataFrame, window_days: int = 90
) -> pd.DataFrame:
    f = _Frame(gbq, inspections, products, signals, window_days)
    rows = []
    for factor in FACTORS:
        for v in sorted(f.g[factor].dropna().unique()):
            m = f.mask(factor, [v])
            for dt in LABEL:
                s = f.stats(m, dt)
                s.pop("weekly")
                s.pop("projected_copq_sek_next_30d")
                rows.append({"factor": factor, "factor_value": v, "defect_type": dt, **s})
    lt = pd.DataFrame(rows)
    lt["rank"] = lt.excess_copq_sek.rank(ascending=False, method="first").astype(int)
    cols = [
        "factor",
        "factor_value",
        "defect_type",
        "batches",
        "units",
        "defect_rate",
        "baseline_rate",
        "lift",
        "excess_defects",
        "excess_copq_sek",
        "p_value",
        "first_seen",
        "weeks_present",
        "rank",
    ]
    return lt.sort_values("rank")[cols].reset_index(drop=True)


def _streak_start(weeks: pd.Index, hot: set) -> pd.Timestamp:
    """Start of the most recent run of hot weeks, tolerating one quiet week inside the run."""
    start, quiet = pd.NaT, 0
    for w in sorted(weeks, reverse=True):
        if w in hot:
            start, quiet = w, 0
        elif pd.notna(start):
            quiet += 1
            if quiet > 1:
                break
    return start


def _significant(s: dict) -> bool:
    return s["lift"] >= MIN_LIFT and s["p_value"] < MAX_P and s["excess_defects"] >= MIN_EXCESS


def issue_cards(
    gbq: pd.DataFrame, inspections: pd.DataFrame, products: pd.DataFrame, signals: pd.DataFrame, window_days: int = 90
) -> pd.DataFrame:
    f = _Frame(gbq, inspections, products, signals, window_days)
    cands = []
    for factor in FACTORS:
        if factor == "lot_id":
            continue
        for v in f.g[factor].dropna().unique():
            for dt in LABEL:
                s = f.stats(f.mask(factor, [v]), dt)
                if _significant(s) and s["weeks_present"] >= MIN_WEEKS:
                    cands.append((factor, [v], dt, s))
    # Lots: merge significant lots of one supplier into a single finding (a bad batch of deliveries).
    lot_sup = f.g.drop_duplicates("lot_id").set_index("lot_id").supplier_id
    for dt in LABEL:
        sig = [v for v in f.g.lot_id.unique() if _significant(f.stats(f.mask("lot_id", [v]), dt))]
        for _, lots in pd.Series(sig, dtype=object).groupby(lot_sup.reindex(sig).to_numpy()):
            vals = sorted(lots)
            s = f.stats(f.mask("lot_id", vals), dt)
            if _significant(s) and (len(vals) >= 2 or s["weeks_present"] >= MIN_WEEKS):
                cands.append(("lot_id", vals, dt, s))

    # Keep the most specific explanation: highest lift first, drop findings mostly covered by an accepted one.
    cands.sort(key=lambda c: -c[3]["lift"])
    accepted: list[tuple] = []
    for c in cands:
        factor, vals, dt, s = c
        m = f.mask(factor, vals)
        d = f.defects[dt]
        covered = any(a[2] == dt and d[m & f.mask(a[0], a[1])].sum() >= OVERLAP_DROP * d[m].sum() for a in accepted)
        if not covered:
            accepted.append(c)

    accepted.sort(key=lambda c: -c[3]["excess_copq_sek"])
    rows = []
    for i, (factor, vals, dt, s) in enumerate(accepted, start=1):
        m = f.mask(factor, vals)
        inside, outside = f.g[m], f.g[~m]
        tk = f.tickets[dt]
        linked = tk[tk.linked_batch_id.isin(inside.batch_id)]
        ev = {
            "batches": s["batches"],
            "units": s["units"],
            "defects": s["defects"],
            "defect_rate": round(s["defect_rate"], 4),
            "baseline_rate": round(s["baseline_rate"], 4),
            "weeks_present": s["weeks_present"],
            "first_seen": str(s["first_seen"].date()) if pd.notna(s["first_seen"]) else None,
            "avg_vibration_in": round(float(inside.avg_vibration_mm_s.mean()), 2),
            "avg_vibration_out": round(float(outside.avg_vibration_mm_s.mean()), 2),
            "pct_calibration_overdue_in": round(float((inside.hours_since_calibration > OVERDUE_H).mean()), 3),
            "pct_calibration_overdue_out": round(float((outside.hours_since_calibration > OVERDUE_H).mean()), 3),
            "weekly": s["weekly"],
            "ticket_ids": linked.ticket_id.head(10).tolist(),
        }
        value = "|".join(vals)
        action, text = _recommend(factor, vals, dt, ev)
        rows.append(
            {
                "issue_id": f"ISS-{i:03d}",
                "title": f"{LABEL[dt]} defects concentrated on {FACTOR_LABEL[factor]} {value.replace('|', ', ')}",
                "defect_type": dt,
                "factor": factor,
                "factor_value": value,
                "lift": round(s["lift"], 2),
                "excess_copq_sek_90d": round(s["excess_copq_sek"], 0),
                "projected_copq_sek_next_30d": round(s["projected_copq_sek_next_30d"], 0),
                "linked_ticket_count": len(linked),
                "evidence": json.dumps(ev),
                "explanation": _explain(factor, value, dt, s, ev, len(linked)),
                "recommended_action": action,
                "recommended_text": text,
                "status": "open",
            }
        )
    return pd.DataFrame(rows)


def _explain(factor: str, value: str, dt: str, s: dict, ev: dict, n_tickets: int) -> str:
    txt = (
        f"{LABEL[dt]} defect rate on {FACTOR_LABEL[factor]} {value.replace('|', ', ')} is "
        f"{s['defect_rate']:.1%} versus {s['baseline_rate']:.2%} elsewhere ({s['lift']:.1f}x), "
        f"present in {s['weeks_present']} weeks since {ev['first_seen']}. "
        f"About {s['excess_defects']:.0f} excess defects cost SEK {s['excess_copq_sek']:,.0f} over 90 days."
    )
    if ev["avg_vibration_in"] > 1.3 * ev["avg_vibration_out"]:
        txt += f" Vibration is elevated: {ev['avg_vibration_in']} mm/s versus {ev['avg_vibration_out']} mm/s."
    if _calibration_gap(ev):
        txt += (
            f" {ev['pct_calibration_overdue_in']:.0%} of these batches ran more than {OVERDUE_H} h after the last "
            f"calibration, versus {ev['pct_calibration_overdue_out']:.0%} elsewhere."
        )
    if n_tickets:
        txt += f" {n_tickets} customer complaints trace back to these batches."
    return txt


def _calibration_gap(ev: dict) -> bool:
    return (
        ev["pct_calibration_overdue_in"] >= 0.1
        and ev["pct_calibration_overdue_in"] > 3 * ev["pct_calibration_overdue_out"]
    )


def _recommend(factor: str, vals: list[str], dt: str, ev: dict) -> tuple[str, str]:
    v = ", ".join(vals)
    if factor == "lot_id":
        return "quarantine_lot", (
            f"Quarantine remaining stock and WIP from lots {v}. Open an 8D with the supplier on {LABEL[dt].lower()}. "
            "Contain shipped units: notify affected customers and offer inspection of delivered parts."
        )
    if factor == "machine_id" and ev["avg_vibration_in"] > 1.3 * ev["avg_vibration_out"]:
        return "maintenance_order", (
            f"Raise a maintenance order for {v}: inspect spindle and bearings (vibration "
            f"{ev['avg_vibration_in']} vs {ev['avg_vibration_out']} mm/s). Add 100% surface inspection until fixed."
        )
    if _calibration_gap(ev):
        return "calibration_rule", (
            f"Enforce calibration at every shift start for {v}; block batch start when last calibration is older "
            "than 8 h. Audit the night-shift checklist."
        )
    return "8D", f"Open an 8D on {LABEL[dt].lower()} defects for {FACTOR_LABEL[factor]} {v}."


def eight_d_prompt(card: pd.Series) -> str:
    """Grounded prompt: the model may only restate numbers from the card, never invent new ones."""
    return (
        "You are a quality engineer at a pump and valve plant. Write a concise 8D report draft for the issue "
        "below, for a plant manager to approve. Use exactly eight lines, D1 to D8, each starting with "
        "'**D1 Team:**', '**D2 Problem:**', '**D3 Containment:**', '**D4 Root cause:**', "
        "'**D5 Corrective action:**', '**D6 Verification:**', '**D7 Prevention:**', '**D8 Closure:**'. "
        "At most 180 words. Use only facts and numbers given here; do not invent names, dates or figures. "
        "Plain text, no preamble.\n\n"
        f"Issue {card.issue_id}: {card.title}\n"
        f"Evidence: {card.explanation}\n"
        f"Excess cost last 90 days: SEK {card.excess_copq_sek_90d:,.0f}. "
        f"Projected cost next 30 days if not fixed: SEK {card.projected_copq_sek_next_30d:,.0f}.\n"
        f"Recommended action ({card.recommended_action}): {card.recommended_text}"
    )


def action_proposals(cards: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "proposal_id": [f"PRP-{i:03d}" for i in range(1, len(cards) + 1)],
            "issue_id": cards.issue_id,
            "action_type": cards.recommended_action,
            "draft_text": cards.recommended_text,
            "status": "proposed",
            "decided_by": None,
            "decided_ts": pd.NaT,
            "drafted_by": "rules",
        }
    )
