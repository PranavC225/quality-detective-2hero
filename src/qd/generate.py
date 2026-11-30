"""Seeded synthetic plant with three planted quality storylines (see SPEC.md section 3)."""

from __future__ import annotations

import numpy as np
import pandas as pd

LINES = {
    "L1": ["M01", "M02", "M03"],
    "L2": ["M04", "M05", "M06"],
    "L3": ["M07", "M08", "M09"],
}
MACHINE_LINE = {m: line for line, ms in LINES.items() for m in ms}
SHIFT_START = {"day": 6, "evening": 14, "night": 22}
PRODUCTS = [
    ("P100", "Pump housing PH-100", 420.0, 1150.0),
    ("P200", "Pump housing PH-200", 560.0, 1490.0),
    ("P300", "Valve body VB-300", 380.0, 990.0),
    ("P400", "Gear cover GC-400", 290.0, 760.0),
]
SUPPLIERS = [
    ("S1", "Nordic Castings AB", "SE", 0.35),
    ("S2", "Baltic Alloy Oy", "FI", 0.25),
    ("S3", "Rheinguss GmbH", "DE", 0.20),
    ("S4", "Polcast Sp. z o.o.", "PL", 0.20),
]
DEFECT_TYPES = ["surface_finish", "porosity", "dimensional", "burr", "assembly"]
BASE_RATE = 0.0025  # per defect type, about 1.25% total
DETECTION = {
    "surface_finish": 0.85,
    "porosity": 0.6,
    "dimensional": 0.95,
    "burr": 0.97,
    "assembly": 0.97,
}
SCRAP_SHARE = {
    "surface_finish": 0.3,
    "porosity": 1.0,
    "dimensional": 0.2,
    "burr": 0.05,
    "assembly": 0.1,
}
COMPLAINT_LAG = {
    "surface_finish": (3, 12),
    "porosity": (10, 25),
    "dimensional": (3, 10),
    "burr": (4, 14),
    "assembly": (4, 14),
}

# Storyline anchors, in days before end_date.
ST1_START = 45  # M04 bearing drift
ST2_FIRST_LOT = 62  # first bad S3 lot received on/after this
ST3_START = 30  # L2 night calibration skipped

CUSTOMERS = [
    ("Scania Pumps", "SE"),
    ("Volvo Components", "SE"),
    ("Atlas Fluid", "SE"),
    ("Sandvik Flow", "SE"),
    ("ABB Motion", "SE"),
    ("Husqvarna Parts", "SE"),
    ("Alfa Process", "SE"),
    ("Xylem Nordic", "SE"),
    ("Grundfos DK", "DK"),
    ("Wartsila Service", "FI"),
    ("Kone Drives", "FI"),
    ("Metso Systems", "FI"),
    ("Valmet Fluid", "FI"),
    ("Danfoss Hydraulics", "DK"),
    ("Nibe Heating", "SE"),
    ("Electrolux Pro", "SE"),
    ("Epiroc Mining", "SE"),
    ("SSAB Plant", "SE"),
    ("Ponsse Hydraulics", "FI"),
    ("Hiab Cranes", "SE"),
    ("Cargotec Parts", "FI"),
    ("Trelleborg Seals", "SE"),
    ("Munters Air", "SE"),
    ("Systemair", "SE"),
    ("Lindab Vent", "SE"),
]

COMPLAINT_TEMPLATES = {
    "surface_finish": [
        (
            "Rough surface on {p}",
            "Received parts with rough machined surface on the seal face. Some units leak at the gasket.",
        ),
        (
            "Noise and leakage",
            "Our assembly line reports seal-face leakage on {p}. Surface looks chattered, like vibration marks.",
        ),
        (
            "Ytfinish ej godkand",
            "Hej, flera {p} har grov yta pa tatningsytan och lacker vid provtryckning.",
        ),
    ],
    "porosity": [
        (
            "Cracked housing in field",
            "Two {p} units cracked after pressure test at our site. Visible pores in the casting wall.",
        ),
        (
            "Leaking casting",
            "Customer returned {p}: leaking through the housing wall, looks like porosity in the material.",
        ),
        (
            "Sprucken kapa",
            "{p} har spruckit vid montering, porer syns i godset. Kan ni kontrollera charge?",
        ),
    ],
    "dimensional": [
        (
            "Bore out of tolerance",
            "Bearing bore on {p} measures out of tolerance, parts do not fit our shaft.",
        ),
        (
            "Fit issue",
            "Mounting holes misaligned on several {p}. Dimensions off by a few tenths.",
        ),
    ],
    "burr": [
        (
            "Burrs on edges",
            "Sharp burrs left on {p} edges, operators cut themselves. Please deburr properly.",
        )
    ],
    "assembly": [("Missing O-ring", "Some {p} delivered without O-ring installed.")],
}
NOISE_TEMPLATES = [
    (
        "Delivery delayed",
        "Order was promised last week but has not arrived. Please give an updated ETA.",
    ),
    (
        "Invoice question",
        "The invoice amount does not match the order confirmation. Please send a corrected invoice.",
    ),
    (
        "Certificate request",
        "Please send material certificates (3.1) for the latest delivery.",
    ),
    (
        "Change order quantity",
        "We would like to increase the quantity on our open order by 200 units.",
    ),
    (
        "Leveransfraga",
        "Nar kan vi forvanta oss nasta leverans? Vi har brist pa lagret.",
    ),
    (
        "Packaging damaged",
        "Pallet arrived with damaged wrapping, parts look fine but please improve packaging.",
    ),
]


def generate(
    seed: int = 42, days: int = 120, end_date: str = "2026-11-30"
) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    end = pd.Timestamp(end_date)
    start = end - pd.Timedelta(days=days - 1)
    dates = pd.date_range(start, end, freq="D")
    st1_day = days - ST1_START
    st3_day = days - ST3_START

    machines = pd.DataFrame(
        [
            (
                m,
                line,
                "CNC 5-axis" if m in ("M04", "M05") else "CNC 3-axis",
                end - pd.Timedelta(days=int(rng.integers(900, 3000))),
            )
            for m, line in MACHINE_LINE.items()
        ],
        columns=["machine_id", "line_id", "machine_type", "install_date"],
    )
    products = pd.DataFrame(
        PRODUCTS,
        columns=["product_id", "product_name", "unit_cost_sek", "unit_price_sek"],
    )
    suppliers = pd.DataFrame(
        [s[:3] for s in SUPPLIERS], columns=["supplier_id", "supplier_name", "country"]
    )
    customers = pd.DataFrame(
        {
            "customer_id": [f"C{i + 1:03d}" for i in range(len(CUSTOMERS))],
            "customer_name": [c[0] for c in CUSTOMERS],
            "country": [c[1] for c in CUSTOMERS],
            "segment": rng.choice(
                ["OEM", "Aftermarket", "Distributor"],
                len(CUSTOMERS),
                p=[0.6, 0.25, 0.15],
            ),
        }
    )

    # Material lots: each supplier delivers every 5-8 days, starting before the window.
    lots = []
    for sid, *_ in SUPPLIERS:
        t, n = start - pd.Timedelta(days=14), 0
        while t <= end:
            n += 1
            lots.append((f"LOT-{sid}-{n:03d}", sid, "AlSi10Mg casting", t))
            t += pd.Timedelta(days=int(rng.integers(5, 9)))
    material_lots = pd.DataFrame(
        lots, columns=["lot_id", "supplier_id", "material", "received_date"]
    )
    s3 = material_lots[
        (material_lots.supplier_id == "S3")
        & (material_lots.received_date >= end - pd.Timedelta(days=ST2_FIRST_LOT))
    ]
    bad_lots = sorted(s3.sort_values("received_date").lot_id.head(3))
    lots_by_sup = {
        sid: g.sort_values("received_date")
        for sid, g in material_lots.groupby("supplier_id")
    }

    # Sensors: hourly; M04 vibration drifts upward from st1_day.
    hours = pd.date_range(start, end + pd.Timedelta(hours=23), freq="h")
    hour_day = ((hours.normalize() - start).days).to_numpy()
    sens = []
    for m in MACHINE_LINE:
        base_vib = rng.uniform(1.8, 2.3)
        vib = base_vib + rng.normal(0, 0.22, len(hours))
        if m == "M04":
            vib += np.clip((hour_day - st1_day) / ST1_START, 0, None) * 3.6
        temp = 38 + 0.9 * (vib - base_vib) + rng.normal(0, 1.2, len(hours))
        sens.append(
            pd.DataFrame(
                {
                    "machine_id": m,
                    "ts": hours,
                    "vibration_mm_s": vib.round(3),
                    "spindle_temp_c": temp.round(2),
                    "coolant_pressure_bar": (
                        6.0 + rng.normal(0, 0.15, len(hours))
                    ).round(3),
                    "torque_nm": (45 + rng.normal(0, 2.5, len(hours))).round(2),
                }
            )
        )
    sensor_readings = pd.concat(sens, ignore_index=True)
    bad_idx = rng.choice(len(sensor_readings), 40, replace=False)
    sensor_readings.loc[bad_idx[:20], "vibration_mm_s"] = -1.0
    sensor_readings.loc[bad_idx[20:], "spindle_temp_c"] = 999.0
    vib_by_shift = shift_mean_vibration(sensor_readings)

    cal_rows: list[tuple] = []
    last_cal: dict[str, pd.Timestamp] = {}
    batches: list[tuple] = []
    inspections: list[tuple] = []
    shipments: list[tuple] = []
    tickets: list[tuple] = []
    sup_ids = [s[0] for s in SUPPLIERS]
    sup_p = [s[3] for s in SUPPLIERS]
    b = ins = sh = 0
    for di, d in enumerate(dates):
        for shift, h0 in SHIFT_START.items():
            shift_ts = d + pd.Timedelta(hours=h0)
            for m, line in MACHINE_LINE.items():
                # Calibration at shift start; L2 night skipped 85% of the time from st3_day.
                skip = (
                    line == "L2"
                    and shift == "night"
                    and di >= st3_day
                    and rng.random() < 0.85
                )
                if not skip:
                    cal_rows.append(
                        (m, shift_ts, shift, f"TECH-{line}-{rng.integers(1, 4)}")
                    )
                    last_cal[m] = shift_ts
                b += 1
                batch_id = f"B-{b:06d}"
                units = int(rng.integers(40, 121))
                product = str(
                    rng.choice(products.product_id, p=[0.35, 0.25, 0.25, 0.15])
                )
                sup = str(rng.choice(sup_ids, p=sup_p))
                sl = lots_by_sup[sup]
                lot = sl.lot_id[sl.received_date <= d].iloc[-1]
                mid = shift_ts + pd.Timedelta(hours=4)
                hsc = (mid - last_cal.get(m, shift_ts)).total_seconds() / 3600
                vib = vib_by_shift.get((m, d, shift), 2.0)
                operator = f"OP-{line}-{shift[0].upper()}{rng.integers(1, 4)}"
                batches.append(
                    (
                        batch_id,
                        product,
                        line,
                        m,
                        shift,
                        operator,
                        lot,
                        shift_ts,
                        shift_ts + pd.Timedelta(hours=7, minutes=30),
                        units,
                    )
                )

                rates = dict.fromkeys(DEFECT_TYPES, BASE_RATE)
                rates["surface_finish"] += max(0.0, vib - 2.6) * 0.025
                if lot in bad_lots:
                    rates["porosity"] += 0.07
                rates["dimensional"] += max(0.0, hsc - 6) * 0.008
                escaped_total, scrap_total, worst_esc, escaped_type = 0, 0, 0, None
                for dt, r in rates.items():
                    true_def = int(rng.binomial(units, min(r, 0.5)))
                    if true_def == 0:
                        continue
                    caught = int(rng.binomial(true_def, DETECTION[dt]))
                    esc = true_def - caught
                    escaped_total += esc
                    if esc > worst_esc:
                        worst_esc, escaped_type = esc, dt
                    if caught:
                        scrap = round(caught * SCRAP_SHARE[dt])
                        scrap_total += scrap
                        for disp, n in (("scrap", scrap), ("rework", caught - scrap)):
                            if n:
                                ins += 1
                                inspections.append(
                                    (
                                        f"I-{ins:07d}",
                                        batch_id,
                                        shift_ts + pd.Timedelta(hours=8),
                                        dt,
                                        n,
                                        disp,
                                    )
                                )

                ship_date = d + pd.Timedelta(days=int(rng.integers(1, 5)))
                if ship_date > end:
                    continue
                sh += 1
                shipment_id = f"SH-{sh:06d}"
                cust = customers.customer_id.iloc[int(rng.integers(0, len(customers)))]
                shipments.append(
                    (
                        shipment_id,
                        batch_id,
                        cust,
                        ship_date,
                        units - scrap_total,
                        escaped_total,
                    )
                )
                if escaped_type and rng.random() < min(0.9, 0.3 * escaped_total):
                    lo, hi = COMPLAINT_LAG[escaped_type]
                    created = ship_date + pd.Timedelta(
                        days=int(rng.integers(lo, hi + 1)),
                        hours=int(rng.integers(7, 17)),
                    )
                    if created <= end + pd.Timedelta(hours=23):
                        tickets.append(
                            (cust, shipment_id, created, escaped_type, product)
                        )

    # Noise tickets, unrelated to quality.
    for d in dates:
        for _ in range(int(rng.poisson(1.2))):
            cust = customers.customer_id.iloc[int(rng.integers(0, len(customers)))]
            tickets.append(
                (
                    cust,
                    None,
                    d + pd.Timedelta(hours=int(rng.integers(7, 18))),
                    "none",
                    None,
                )
            )
    tickets.sort(key=lambda t: t[2])
    pname = dict(zip(products.product_id, products.product_name, strict=True))
    trows, truth_tickets = [], []
    for i, (cust, shid, created, dt, prod) in enumerate(tickets):
        tid = f"T-{i + 1:05d}"
        if dt == "none":
            subj, body = NOISE_TEMPLATES[int(rng.integers(0, len(NOISE_TEMPLATES)))]
        else:
            opts = COMPLAINT_TEMPLATES[dt]
            subj, body = opts[int(rng.integers(0, len(opts)))]
            subj, body = subj.format(p=pname[prod]), body.format(p=pname[prod])
        if (
            shid and rng.random() < 0.15
        ):  # some customers do not quote the shipment reference
            shid = None
        channel = str(rng.choice(["email", "portal", "phone"], p=[0.6, 0.3, 0.1]))
        trows.append((tid, cust, shid, created, channel, subj, body))
        truth_tickets.append((tid, dt))

    lot_received = material_lots.set_index("lot_id").received_date
    storyline_truth = pd.DataFrame(
        [
            ("ST1", "machine_id", "M04", "surface_finish", dates[st1_day]),
            (
                "ST2",
                "lot_id",
                "|".join(bad_lots),
                "porosity",
                lot_received[bad_lots[0]],
            ),
            ("ST3", "line_shift", "L2|night", "dimensional", dates[st3_day]),
        ],
        columns=["storyline_id", "factor", "factor_value", "defect_type", "start_date"],
    )

    return {
        "bronze_machines": machines,
        "bronze_products": products,
        "bronze_suppliers": suppliers,
        "bronze_customers": customers,
        "bronze_material_lots": material_lots,
        "bronze_batches": pd.DataFrame(
            batches,
            columns=[
                "batch_id",
                "product_id",
                "line_id",
                "machine_id",
                "shift",
                "operator_id",
                "lot_id",
                "start_ts",
                "end_ts",
                "units_produced",
            ],
        ),
        "bronze_sensor_readings": sensor_readings,
        "bronze_calibrations": pd.DataFrame(
            cal_rows, columns=["machine_id", "ts", "shift", "technician_id"]
        ),
        "bronze_inspections": pd.DataFrame(
            inspections,
            columns=[
                "inspection_id",
                "batch_id",
                "ts",
                "defect_type",
                "units_defective",
                "disposition",
            ],
        ),
        "bronze_shipments": pd.DataFrame(
            shipments,
            columns=[
                "shipment_id",
                "batch_id",
                "customer_id",
                "ship_date",
                "units",
                "escaped_defective_units",
            ],
        ),
        "bronze_tickets": pd.DataFrame(
            trows,
            columns=[
                "ticket_id",
                "customer_id",
                "shipment_id",
                "created_ts",
                "channel",
                "subject",
                "body",
            ],
        ),
        "eval_storyline_truth": storyline_truth,
        "eval_ticket_truth": pd.DataFrame(
            truth_tickets, columns=["ticket_id", "true_defect_type"]
        ),
    }


def shift_mean_vibration(
    sensors: pd.DataFrame,
) -> dict[tuple[str, pd.Timestamp, str], float]:
    """Mean in-range vibration per (machine, production date, shift). Night 22-06 belongs to its start date."""
    s = sensors[(sensors.vibration_mm_s > 0) & (sensors.vibration_mm_s < 50)].copy()
    shifted = s.ts - pd.Timedelta(hours=6)
    s["prod_date"] = shifted.dt.normalize()
    h = shifted.dt.hour
    s["shift"] = np.where(h < 8, "day", np.where(h < 16, "evening", "night"))
    g = s.groupby(["machine_id", "prod_date", "shift"]).vibration_mm_s.mean()
    return {k: float(v) for k, v in g.items()}
