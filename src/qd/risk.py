"""Early warning: next-day defect rate per machine, walk-forward GBM plus vibration drift (SPEC section 6.3)."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import shap
from sklearn.ensemble import HistGradientBoostingRegressor

from qd.gold import SENSOR_RANGE

FEATURES = [
    "vib_mean",
    "vib_std",
    "vib_max",
    "vib_mean_7d",
    "vib_drift_z",
    "temp_mean",
    "torque_mean",
    "coolant_mean",
    "hours_since_cal",
    "night_share",
    "defect_rate_7d",
]
BASELINE_DAYS = 30
MIN_TRAIN_DAYS = 45
RETRAIN_EVERY = 7
HIGH_RATE, WATCH_RATE = 0.03, 0.02
# Trees cannot extrapolate past the training range, so a drift score backs up the model for new failure modes.
HIGH_Z, WATCH_Z = 3.0, 2.0


def machine_days(sensors: pd.DataFrame, gbq: pd.DataFrame) -> pd.DataFrame:
    s = sensors.copy()
    ok = np.ones(len(s), bool)
    for col, (lo, hi) in SENSOR_RANGE.items():
        ok &= s[col].between(lo, hi)
    s = s[ok]
    s["day"] = s.ts.dt.normalize()
    sd = s.groupby(["machine_id", "day"], as_index=False).agg(
        vib_mean=("vibration_mm_s", "mean"),
        vib_std=("vibration_mm_s", "std"),
        vib_max=("vibration_mm_s", "max"),
        temp_mean=("spindle_temp_c", "mean"),
        torque_mean=("torque_nm", "mean"),
        coolant_mean=("coolant_pressure_bar", "mean"),
    )
    b = gbq.assign(night=(gbq["shift"] == "night").astype(float))
    bd = (
        b.groupby(["machine_id", "prod_date"], as_index=False)
        .agg(
            units=("units_produced", "sum"),
            defects=("units_defective", "sum"),
            hours_since_cal=("hours_since_calibration", "mean"),
            night_share=("night", "mean"),
        )
        .rename(columns={"prod_date": "day"})
    )
    m = sd.merge(bd, on=["machine_id", "day"], how="left").sort_values(["machine_id", "day"])
    m[["units", "defects"]] = m[["units", "defects"]].fillna(0)
    m["defect_rate"] = np.where(m.units > 0, m.defects / m.units.where(m.units > 0, 1), np.nan)

    g = m.groupby("machine_id", group_keys=False)
    m["vib_mean_7d"] = g.vib_mean.transform(lambda x: x.rolling(7, min_periods=3).mean())
    first = m.day.min() + pd.Timedelta(days=BASELINE_DAYS)
    base = m[m.day < first].groupby("machine_id").vib_mean.agg(["mean", "std"])
    m = m.join(base, on="machine_id")
    m["vib_drift_z"] = (m.vib_mean_7d - m["mean"]) / m["std"]
    m["defect_rate_7d"] = g.defects.transform(lambda x: x.rolling(7, min_periods=3).sum()) / g.units.transform(
        lambda x: x.rolling(7, min_periods=3).sum()
    )
    m["target"] = g.defect_rate.shift(-1)
    m["target_date"] = m.day + pd.Timedelta(days=1)
    return m.drop(columns=["mean", "std"]).reset_index(drop=True)


def machine_risk(sensors: pd.DataFrame, gbq: pd.DataFrame, seed: int = 42) -> tuple[pd.DataFrame, dict]:
    """Walk-forward: retrain weekly on targets known before the cut, predict the following week."""
    m = machine_days(sensors, gbq)
    cut = m.day.min() + pd.Timedelta(days=MIN_TRAIN_DAYS)
    end = m.day.max()
    out, model = [], None
    while cut <= end:
        train = m[(m.target_date <= cut) & m.target.notna()].dropna(subset=["vib_mean_7d"])
        model = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, max_depth=3, random_state=seed)
        model.fit(train[FEATURES], train.target)
        pred = m[(m.day >= cut) & (m.day < cut + pd.Timedelta(days=RETRAIN_EVERY))].copy()
        if len(pred):
            pred["predicted_defect_rate"] = np.clip(model.predict(pred[FEATURES]), 0, None)
            sv = np.asarray(shap.TreeExplainer(model).shap_values(pred[FEATURES]))
            pred["top_drivers"] = [_drivers(row, vals) for (_, row), vals in zip(pred[FEATURES].iterrows(), sv)]
            out.append(pred)
        cut += pd.Timedelta(days=RETRAIN_EVERY)
    r = pd.concat(out, ignore_index=True)
    r["risk_band"] = np.select(
        [
            (r.predicted_defect_rate >= HIGH_RATE) | (r.vib_drift_z >= HIGH_Z),
            (r.predicted_defect_rate >= WATCH_RATE) | (r.vib_drift_z >= WATCH_Z),
        ],
        ["high", "watch"],
        default="low",
    )
    scored = r.dropna(subset=["target", "defect_rate_7d"])
    metrics = {
        "mae": float((scored.predicted_defect_rate - scored.target).abs().mean()),
        "mae_naive_7d": float((scored.defect_rate_7d - scored.target).abs().mean()),
        "n_scored": len(scored),
        "model": model,
    }
    r = r.rename(columns={"target_date": "risk_date", "target": "actual_defect_rate"})
    cols = [
        "machine_id",
        "risk_date",
        "predicted_defect_rate",
        "actual_defect_rate",
        "risk_band",
        "vib_drift_z",
        "top_drivers",
    ]
    return r[cols].sort_values(["risk_date", "machine_id"]).reset_index(drop=True), metrics


def _drivers(row: pd.Series, vals: np.ndarray, k: int = 3) -> str:
    idx = np.argsort(-np.abs(vals))[:k]
    return json.dumps(
        [{"feature": FEATURES[i], "value": round(float(row.iloc[i]), 3), "shap": round(float(vals[i]), 5)} for i in idx]
    )
