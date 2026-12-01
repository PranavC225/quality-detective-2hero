"""Predicted business impact of fixing each issue card: post-fix defect rate, fix cost, savings, payback."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from qd import rca, risk
from qd.gold import REWORK_RATE_SEK

# Fix cost assumptions, shown in config_fix. Labour at the same loaded rate as config_copq.
DOWNTIME_H = 8.0  # machine stop for spindle and bearing repair plus recalibration
TECH_H = 16.0
SPARE_PARTS_SEK = 40_000.0
SCAR_H = 40.0  # supplier corrective action (8D): quality engineer time
INCOMING_INSPECTION_SEK = 30_000.0  # tightened incoming inspection on the next lots
TRAINING_OPERATORS = 12
TRAINING_H = 8.0
AUDIT_H = 16.0  # supervisor audits over four weeks
SHIFT_HOURS_PER_DAY = 16.0  # two shifts
PLATFORM_ROLLOUT_SEK = 1_500_000.0  # one plant: MES/QMS integration, pipelines, training
PLATFORM_RUN_SEK_YEAR = 240_000.0  # compute, licences, support
PAYBACK_OK_MONTHS = 12.0


def config_fix() -> pd.DataFrame:
    return pd.DataFrame(
        [
            ("machine_downtime", DOWNTIME_H, "h", "lost margin at the machine's own throughput"),
            ("machine_technician", TECH_H, "h", f"at {REWORK_RATE_SEK:.0f} SEK/h"),
            ("machine_spare_parts", SPARE_PARTS_SEK, "SEK", "spindle bearings, seals"),
            ("supplier_8d", SCAR_H, "h", "corrective action with the supplier, quality engineer"),
            ("incoming_inspection", INCOMING_INSPECTION_SEK, "SEK", "tightened inspection on the next lots"),
            (
                "shift_training",
                TRAINING_OPERATORS * TRAINING_H,
                "h",
                f"{TRAINING_OPERATORS} operators x {TRAINING_H:.0f} h",
            ),
            ("shift_audit", AUDIT_H, "h", "supervisor checklist audits, four weeks"),
            ("platform_rollout", PLATFORM_ROLLOUT_SEK, "SEK one-off", "one plant: integration, pipelines, training"),
            ("platform_run", PLATFORM_RUN_SEK_YEAR, "SEK/year", "compute, licences, support"),
        ],
        columns=["param", "value", "unit", "note"],
    )


def _model_ratio(md: pd.DataFrame, model, machines: list[str], changes: dict) -> float | None:
    """Risk model counterfactual on each machine's latest day: predicted defect rate with the fix / as is."""
    if model is None:
        return None
    last = md[md.machine_id.isin(machines)].dropna(subset=risk.FEATURES).groupby("machine_id").tail(1)
    if last.empty:
        return None
    now = np.clip(model.predict(last[risk.FEATURES]), 1e-6, None)
    fixed = last.copy()
    for col, val in changes.items():
        fixed[col] = fixed.machine_id.map(val) if isinstance(val, dict) else val
    after = np.clip(model.predict(fixed[risk.FEATURES]), 0, None)
    return float(min(after.sum() / now.sum(), 1.0))


def fix_impact(
    cards: pd.DataFrame,
    gbq: pd.DataFrame,
    inspections: pd.DataFrame,
    products: pd.DataFrame,
    signals: pd.DataFrame,
    sensors: pd.DataFrame,
    model,
) -> pd.DataFrame:
    f = rca._Frame(gbq, inspections, products, signals, 90)
    g = f.g
    md = risk.machine_days(sensors, gbq)
    healthy = md[md.day < md.day.min() + pd.Timedelta(days=risk.BASELINE_DAYS)]
    base_feat = healthy.groupby("machine_id")[["vib_mean", "vib_std", "vib_max", "defect_rate_7d"]].median()
    cal_ok = float(md.hours_since_cal.quantile(0.25))
    margin = float((products.unit_price_sek - products.unit_cost_sek).mean())
    recent = (g.prod_date > f.end - pd.Timedelta(days=28)).to_numpy()
    u = f.units

    rows = []
    for c in cards.itertuples():
        dt = c.defect_type
        vals = [c.factor_value] if c.factor == "line_shift" else c.factor_value.split("|")
        m = f.mask(c.factor, vals)
        d = f.defects[dt]
        ev = json.loads(c.evidence)
        base = float(ev["baseline_rate"])
        cost_per_def = d[m].sum() and f.copq[dt][m].sum() / d[m].sum()
        # Forward volume: last 28 days. A lot issue has no current volume (the lots are used up),
        # so its saving is the repeat it prevents, at the 90-day frequency.
        win = m & recent if c.factor != "lot_id" else m
        days = 28 if c.factor != "lot_id" else 90
        rate_now = d[win].sum() / u[win].sum() if u[win].sum() else 0.0
        units_year = u[win].sum() * 365 / days
        preds: dict[str, float] = {}
        ratio = None

        if c.factor == "machine_id":
            first = pd.Timestamp(ev["first_seen"]) if ev["first_seen"] else f.end
            pre = m & (g.prod_date < first).to_numpy()
            if u[pre].sum():
                preds["machine's own rate before the issue"] = d[pre].sum() / u[pre].sum()
            # Back to the machine's healthy first-30-day state: median vibration, no drift, fresh calibration.
            healthy = {c2: base_feat[c2].to_dict() for c2 in ["vib_mean", "vib_std", "vib_max", "defect_rate_7d"]}
            ratio = _model_ratio(
                md,
                model,
                vals,
                {
                    "vib_mean": healthy["vib_mean"],
                    "vib_mean_7d": healthy["vib_mean"],
                    "vib_std": healthy["vib_std"],
                    "vib_max": healthy["vib_max"],
                    "vib_drift_z": 0.0,
                    "hours_since_cal": cal_ok,
                    "defect_rate_7d": healthy["defect_rate_7d"],
                },
            )
            units_per_h = u[m].sum() / (90 * SHIFT_HOURS_PER_DAY)
            fix = "Spindle and bearing repair, recalibration"
            cost = DOWNTIME_H * units_per_h * margin + TECH_H * REWORK_RATE_SEK + SPARE_PARTS_SEK
        elif c.factor == "line_shift":
            line, shift = c.factor_value.split("|")
            other = ((g.line_id == line) & (g["shift"] != shift)).to_numpy()
            if u[other].sum():
                preds["same line, other shift"] = d[other].sum() / u[other].sum()
            machines = g.loc[g.line_id == line, "machine_id"].unique().tolist()
            ratio = _model_ratio(md, model, machines, {"night_share": 0.0, "hours_since_cal": cal_ok})
            fix = "Shift-start calibration rule, operator retraining"
            cost = (TRAINING_OPERATORS * TRAINING_H + AUDIT_H) * REWORK_RATE_SEK
        elif c.factor == "lot_id":
            sup = g.loc[m, "supplier_id"].iloc[0]
            peer = ((g.supplier_id == sup) & ~g.lot_id.isin(vals)).to_numpy()
            if u[peer].sum():
                preds["same supplier, other lots"] = d[peer].sum() / u[peer].sum()
            fix = f"Supplier 8D with {sup}, tightened incoming inspection"
            cost = SCAR_H * REWORK_RATE_SEK + INCOMING_INSPECTION_SEK
        else:
            fix = "8D on the segment"
            cost = SCAR_H * REWORK_RATE_SEK

        if ratio is not None and rate_now:
            preds["risk model counterfactual"] = rate_now * ratio
        if not preds:
            preds["plant baseline"] = base
        after = float(np.mean(list(preds.values())))

        per_rate = units_year * cost_per_def  # SEK per year per point of defect rate removed
        sav = max(rate_now - after, 0.0) * per_rate
        sav_low = 0.0 if c.factor == "lot_id" else max(rate_now - max(preds.values()), 0.0) * per_rate
        sav_high = max(rate_now - min(preds.values()), 0.0) * per_rate
        gap = rate_now - base
        payback = cost / (sav / 12) if sav > 0 else None
        rows.append(
            {
                "issue_id": c.issue_id,
                "title": c.title,
                "fix": fix,
                "status": "contained, prevents repeat" if c.factor == "lot_id" else "active",
                "defect_rate_now": round(rate_now, 4),
                "defect_rate_after": round(after, 4),
                "baseline_rate": round(base, 4),
                "share_of_issue_removed": round(min(max((rate_now - after) / gap, 0.0), 1.0), 3) if gap > 0 else 0.0,
                "prediction_sources": json.dumps({k: round(float(v), 4) for k, v in preds.items()}),
                "fix_cost_sek": round(cost, 0),
                "defects_avoided_year": round(max(rate_now - after, 0.0) * units_year, 0),
                "savings_sek_year": round(sav, 0),
                "savings_low_sek_year": round(sav_low, 0),
                "savings_high_sek_year": round(sav_high, 0),
                "payback_months": round(payback, 2) if payback is not None else None,
                "worth_it": bool(payback is not None and payback <= PAYBACK_OK_MONTHS),
            }
        )
    return pd.DataFrame(rows)
