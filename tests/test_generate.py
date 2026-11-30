import pandas as pd
import pytest

from qd.generate import generate


@pytest.fixture(scope="module")
def data() -> dict[str, pd.DataFrame]:
    return generate(seed=42)


def _rate(batches: pd.DataFrame, insp: pd.DataFrame, defect: str) -> float:
    d = insp[(insp.defect_type == defect) & insp.batch_id.isin(batches.batch_id)].units_defective.sum()
    return float(d / batches.units_produced.sum())


def test_deterministic(data: dict[str, pd.DataFrame]) -> None:
    again = generate(seed=42)
    for name in ("bronze_batches", "bronze_inspections", "bronze_tickets"):
        pd.testing.assert_frame_equal(data[name], again[name])


def test_keys_not_null(data: dict[str, pd.DataFrame]) -> None:
    assert data["bronze_batches"][["batch_id", "machine_id", "lot_id"]].notna().all().all()
    assert data["bronze_inspections"].batch_id.notna().all()
    assert data["bronze_batches"].batch_id.is_unique


def test_st1_m04_surface_finish_drift(data: dict[str, pd.DataFrame]) -> None:
    b, insp = data["bronze_batches"], data["bronze_inspections"]
    m04 = b[b.machine_id == "M04"]
    end = b.start_ts.max()
    late = m04[m04.start_ts > end - pd.Timedelta(days=14)]
    early = m04[m04.start_ts < end - pd.Timedelta(days=60)]
    assert _rate(late, insp, "surface_finish") > 0.05
    assert _rate(early, insp, "surface_finish") < 0.02


def test_st2_bad_lots_porosity(data: dict[str, pd.DataFrame]) -> None:
    b, insp = data["bronze_batches"], data["bronze_inspections"]
    bad = data["eval_storyline_truth"].set_index("storyline_id").loc["ST2", "factor_value"].split("|")
    assert len(bad) == 3
    assert _rate(b[b.lot_id.isin(bad)], insp, "porosity") > 5 * _rate(b[~b.lot_id.isin(bad)], insp, "porosity")


def test_st3_l2_night_dimensional(data: dict[str, pd.DataFrame]) -> None:
    b, insp = data["bronze_batches"], data["bronze_inspections"]
    recent = b[(b.line_id == "L2") & (b.start_ts > b.start_ts.max() - pd.Timedelta(days=28))]
    night = _rate(recent[recent["shift"] == "night"], insp, "dimensional")
    day = _rate(recent[recent["shift"] == "day"], insp, "dimensional")
    assert night > 4 * day


def test_complaint_tickets_exist(data: dict[str, pd.DataFrame]) -> None:
    truth = data["eval_ticket_truth"].true_defect_type.value_counts()
    assert truth.get("porosity", 0) >= 10
    assert truth.get("surface_finish", 0) >= 10
    assert truth.get("none", 0) >= 100
