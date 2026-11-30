"""Ticket signals (keyword path), COPQ config, gold_batch_quality and gold_daily_kpi."""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

REWORK_HOURS_PER_UNIT = 0.4
REWORK_RATE_SEK = 650.0
COMPLAINT_HANDLING_SEK = 4500.0
FIELD_FAILURE_MULTIPLIER = 3.0

SENSOR_RANGE = {"vibration_mm_s": (0.0, 50.0), "spindle_temp_c": (-20.0, 150.0)}

KEYWORDS = [  # first match wins, so the most specific signals go first
    ("porosity", ["crack", "poros", "pore", "leaking through", "sprucken", "porer", "casting wall"]),
    ("surface_finish", ["rough", "chatter", "seal face", "seal-face", "ytfinish", "grov yta", "surface"]),
    ("dimensional", ["tolerance", "misalign", "dimension", "do not fit", "bore"]),
    ("burr", ["burr", "grad"]),
    ("assembly", ["o-ring", "missing"]),
]
PRODUCT_CODES = {"PH-100": "P100", "PH-200": "P200", "VB-300": "P300", "GC-400": "P400"}


def config_copq() -> pd.DataFrame:
    return pd.DataFrame(
        [
            ("scrap_cost", np.nan, "SEK/unit", "product unit_cost_sek"),
            ("rework_hours_per_unit", REWORK_HOURS_PER_UNIT, "h", "operator time per reworked unit"),
            ("rework_rate", REWORK_RATE_SEK, "SEK/h", "loaded labour rate"),
            ("complaint_handling", COMPLAINT_HANDLING_SEK, "SEK/ticket", "quality engineer + admin time"),
            (
                "field_failure_multiplier",
                FIELD_FAILURE_MULTIPLIER,
                "x unit_price_sek",
                "replacement, freight, goodwill",
            ),
        ],
        columns=["param", "value", "unit", "note"],
    )


def keyword_signals(tickets: pd.DataFrame, shipments: pd.DataFrame, batches: pd.DataFrame) -> pd.DataFrame:
    text = (tickets.subject.fillna("") + " " + tickets.body.fillna("")).str.lower()

    def classify(t: str) -> str:
        for dt, words in KEYWORDS:
            if any(w in t for w in words):
                return dt
        return "none"

    def product(t: str) -> str | None:
        m = re.search(r"(ph|vb|gc)-(\d00)", t)
        return PRODUCT_CODES.get(m.group(0).upper()) if m else None

    out = tickets[["ticket_id", "customer_id", "created_ts", "shipment_id"]].copy()
    out["defect_type"] = text.map(classify)
    out["product_hint"] = text.map(product)
    out["severity"] = np.select(
        [out.defect_type == "porosity", out.defect_type == "none"], ["high", "low"], default="medium"
    )
    return link_signals(out, shipments, batches, method="keyword")


def link_signals(sig: pd.DataFrame, shipments: pd.DataFrame, batches: pd.DataFrame, method: str) -> pd.DataFrame:
    s = sig.merge(shipments[["shipment_id", "batch_id"]], on="shipment_id", how="left")
    s = s.merge(batches[["batch_id", "lot_id", "machine_id"]], on="batch_id", how="left")
    s = s.rename(columns={"batch_id": "linked_batch_id", "lot_id": "linked_lot_id", "machine_id": "linked_machine_id"})
    s["method"] = method
    return s[
        [
            "ticket_id",
            "customer_id",
            "created_ts",
            "defect_type",
            "product_hint",
            "severity",
            "linked_batch_id",
            "linked_lot_id",
            "linked_machine_id",
            "method",
        ]
    ]


def _prod_key(ts: pd.Series) -> tuple[pd.Series, np.ndarray]:
    shifted = ts - pd.Timedelta(hours=6)  # night 22-06 belongs to the date it started
    h = shifted.dt.hour
    return shifted.dt.normalize(), np.where(h < 8, "day", np.where(h < 16, "evening", "night"))


def batch_quality(t: dict[str, pd.DataFrame], signals: pd.DataFrame) -> pd.DataFrame:
    b = t["batches"].copy()
    b["prod_date"] = b.start_ts.dt.normalize()
    b = b.merge(t["material_lots"][["lot_id", "supplier_id"]], on="lot_id", how="left")
    b = b.merge(t["products"][["product_id", "unit_cost_sek", "unit_price_sek"]], on="product_id", how="left")

    insp = t["inspections"]
    piv = insp.pivot_table(
        index="batch_id", columns="disposition", values="units_defective", aggfunc="sum", fill_value=0
    )
    b = b.merge(
        piv.reindex(columns=["scrap", "rework"], fill_value=0), left_on="batch_id", right_index=True, how="left"
    )
    b[["scrap", "rework"]] = b[["scrap", "rework"]].fillna(0).astype(int)
    b = b.rename(columns={"scrap": "scrap_units", "rework": "rework_units"})
    b["units_defective"] = b.scrap_units + b.rework_units
    b["defect_rate"] = b.units_defective / b.units_produced

    s = t["sensor_readings"]
    ok = np.ones(len(s), bool)
    for col, (lo, hi) in SENSOR_RANGE.items():
        ok &= s[col].between(lo, hi)
    s = s[ok].copy()
    s["prod_date"], s["shift"] = _prod_key(s.ts)
    sa = s.groupby(["machine_id", "prod_date", "shift"], as_index=False).agg(
        avg_vibration_mm_s=("vibration_mm_s", "mean"), avg_spindle_temp_c=("spindle_temp_c", "mean")
    )
    b = b.merge(sa, on=["machine_id", "prod_date", "shift"], how="left")

    b["mid_ts"] = b.start_ts + pd.Timedelta(hours=4)
    cal = t["calibrations"][["machine_id", "ts"]].sort_values("ts").rename(columns={"ts": "cal_ts"})
    b = pd.merge_asof(b.sort_values("mid_ts"), cal, left_on="mid_ts", right_on="cal_ts", by="machine_id")
    b["hours_since_calibration"] = (b.mid_ts - b.cal_ts).dt.total_seconds() / 3600

    comp = signals[signals.defect_type != "none"].groupby("linked_batch_id").size().rename("complaint_count")
    b = b.merge(comp, left_on="batch_id", right_index=True, how="left")
    b["complaint_count"] = b.complaint_count.fillna(0).astype(int)

    b["copq_sek"] = (
        b.scrap_units * b.unit_cost_sek
        + b.rework_units * REWORK_HOURS_PER_UNIT * REWORK_RATE_SEK
        + b.complaint_count * (COMPLAINT_HANDLING_SEK + FIELD_FAILURE_MULTIPLIER * b.unit_price_sek)
    )
    cols = [
        "batch_id",
        "prod_date",
        "product_id",
        "line_id",
        "machine_id",
        "shift",
        "lot_id",
        "supplier_id",
        "units_produced",
        "units_defective",
        "defect_rate",
        "scrap_units",
        "rework_units",
        "copq_sek",
        "avg_vibration_mm_s",
        "avg_spindle_temp_c",
        "hours_since_calibration",
        "complaint_count",
    ]
    return b.sort_values("batch_id")[cols].reset_index(drop=True)


def daily_kpi(gbq: pd.DataFrame) -> pd.DataFrame:
    k = gbq.groupby(["prod_date", "line_id"], as_index=False).agg(
        units_produced=("units_produced", "sum"),
        units_defective=("units_defective", "sum"),
        copq_sek=("copq_sek", "sum"),
        complaints=("complaint_count", "sum"),
    )
    k["first_pass_yield"] = 1 - k.units_defective / k.units_produced
    return k[
        ["prod_date", "line_id", "units_produced", "units_defective", "first_pass_yield", "copq_sek", "complaints"]
    ]
