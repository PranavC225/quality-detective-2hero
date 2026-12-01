"""Databricks job entry: bronze -> silver -> gold. One script, one task per step (SPEC AC1)."""

from __future__ import annotations

import argparse
import sys

import pandas as pd
from pyspark.errors import PySparkException
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

SOURCES = [
    "machines",
    "products",
    "suppliers",
    "customers",
    "material_lots",
    "batches",
    "sensor_readings",
    "calibrations",
    "inspections",
    "shipments",
    "tickets",
]
KEYS = {
    "batches": ["batch_id"],
    "inspections": ["inspection_id"],
    "shipments": ["shipment_id"],
    "tickets": ["ticket_id"],
}
ACTION_DDL = (
    "proposal_id STRING, issue_id STRING, action_type STRING, draft_text STRING, "
    "status STRING, decided_by STRING, decided_ts TIMESTAMP, drafted_by STRING"
)


def to_sdf(spark: SparkSession, pdf: pd.DataFrame) -> DataFrame:
    """Arrow cannot infer nullable Int64, pandas str dtype, or all-null columns; normalise them first."""
    pdf = pdf.copy()
    casts: dict[str, str] = {}
    for c in pdf.columns:
        s = pdf[c]
        if str(s.dtype) == "Int64":
            pdf[c] = s.astype("float64")
            casts[c] = "bigint"
        elif s.isna().all():
            pdf[c] = pd.Series([None] * len(s), dtype="float64")
            casts[c] = "timestamp" if c.endswith("_ts") else "string"
        elif pd.api.types.is_string_dtype(s):
            pdf[c] = s.astype(object).where(s.notna(), None)
    sdf = spark.createDataFrame(pdf)
    for c, t in casts.items():
        sdf = sdf.withColumn(c, F.col(c).cast(t))
    return sdf


def write(sdf: DataFrame, name: str) -> None:
    sdf.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(name)


def bronze(spark: SparkSession, a: argparse.Namespace) -> None:
    from qd.generate import generate

    d = generate(seed=42)
    for k, v in d.items():
        if k.startswith("bronze_"):
            write(to_sdf(spark, v), f"{a.catalog}.{a.schema}.{k}")
    write(to_sdf(spark, d["eval_storyline_truth"]), f"{a.catalog}.{a.eval_schema}.storyline_truth")
    write(to_sdf(spark, d["eval_ticket_truth"]), f"{a.catalog}.{a.eval_schema}.ticket_truth")


def silver(spark: SparkSession, a: argparse.Namespace) -> None:
    from qd.gold import SENSOR_RANGE

    fq = f"{a.catalog}.{a.schema}"
    for name in SOURCES:
        df = spark.table(f"{fq}.bronze_{name}")
        df = df.dropDuplicates(KEYS[name]) if name in KEYS else df.dropDuplicates()
        if name == "sensor_readings":
            ok = F.lit(True)
            for col, (lo, hi) in SENSOR_RANGE.items():
                ok = ok & F.coalesce(F.col(col).between(lo, hi), F.lit(False))
            bad = df.filter(~ok).withColumn("reason", F.lit("sensor_out_of_range"))
            write(bad, f"{fq}.silver_quarantine_rows")
            df = df.filter(ok)
        write(df, f"{fq}.silver_{name}")


def gold(spark: SparkSession, a: argparse.Namespace) -> None:
    import mlflow

    from qd import evaluate
    from qd.pipeline import build_gold

    fq, ev = f"{a.catalog}.{a.schema}", f"{a.catalog}.{a.eval_schema}"
    t = {n: spark.table(f"{fq}.silver_{n}").toPandas() for n in SOURCES}
    tables, metrics = build_gold(t)

    proposals = tables.pop("action_proposals")
    for name, pdf in tables.items():
        write(to_sdf(spark, pdf), f"{fq}.{name}")

    if a.llm_model:
        proposals = llm_drafts(spark, a.llm_model, tables["gold_issue_cards"], proposals)

    # Approvals live in this table; refresh drafts still awaiting a decision, never touch a decided one.
    spark.sql(f"CREATE TABLE IF NOT EXISTS {fq}.action_proposals ({ACTION_DDL})")
    if "drafted_by" not in spark.table(f"{fq}.action_proposals").columns:
        spark.sql(f"ALTER TABLE {fq}.action_proposals ADD COLUMNS (drafted_by STRING)")
    to_sdf(spark, proposals).createOrReplaceTempView("new_proposals")
    spark.sql(
        f"MERGE INTO {fq}.action_proposals t USING new_proposals s ON t.proposal_id = s.proposal_id "
        "WHEN MATCHED AND t.status = 'proposed' THEN UPDATE SET "
        "action_type = s.action_type, draft_text = s.draft_text, drafted_by = s.drafted_by "
        "WHEN NOT MATCHED THEN INSERT *"
    )

    run_ts = pd.Timestamp.now(tz="UTC").tz_localize(None)
    res = evaluate.eval_results(
        tables["gold_issue_cards"],
        spark.table(f"{ev}.storyline_truth").toPandas(),
        tables["gold_ticket_signals"],
        spark.table(f"{ev}.ticket_truth").toPandas(),
        run_ts,
    )
    to_sdf(spark, res).write.mode("append").saveAsTable(f"{ev}.eval_results")
    if a.llm_model:
        shadow_llm(spark, a.llm_model, fq, ev, tables["gold_ticket_signals"], run_ts)

    mlflow.set_experiment(a.experiment)
    with mlflow.start_run(run_name="qd_build"):
        mlflow.log_params({"seed": 42, "features": 11, "retrain_every_days": 7})
        mlflow.log_metrics(
            {
                "mae": metrics["mae"],
                "mae_naive_7d": metrics["mae_naive_7d"],
                "storylines_detected": int(res.detected.sum()),
                "ticket_extraction_accuracy": float(res.ticket_extraction_accuracy.iloc[0]),
            }
        )
        mlflow.sklearn.log_model(metrics["model"], "machine_risk_model")

    parity(tables, res)


LLM_LABELS = ["porosity", "surface_finish", "dimensional", "burr", "assembly", "none"]


def ai_labels(spark: SparkSession, fq: str, model: str) -> pd.DataFrame:
    prompt = (
        "Classify this customer complaint about a manufactured pump or valve part. "
        f"Answer with exactly one label from: {', '.join(LLM_LABELS)}. Use none if it is not a quality defect."
    )
    pdf = spark.sql(
        f"SELECT ticket_id, ai_query('{model}', concat('{prompt}\\nSubject: ', coalesce(subject, ''), "
        f"'\\nBody: ', coalesce(body, ''))) AS raw FROM {fq}.silver_tickets"
    ).toPandas()
    norm = pdf.raw.fillna("").str.lower().str.replace(r"[\s-]+", "_", regex=True)
    pdf["defect_type"] = norm.map(lambda r: next((lb for lb in LLM_LABELS if lb in r), "none"))
    return pdf


def shadow_llm(spark: SparkSession, model: str, fq: str, ev: str, signals: pd.DataFrame, run_ts: pd.Timestamp) -> None:
    """Score ai_query labels next to the keyword labels. Gold tables keep the keyword path until the LLM wins."""
    from qd import evaluate

    truth = spark.table(f"{ev}.ticket_truth").toPandas()
    rows = [("keyword", "", evaluate.ticket_accuracy(signals, truth), "")]
    try:
        rows.append(("ai_query", model, evaluate.ticket_accuracy(ai_labels(spark, fq, model), truth), ""))
    except PySparkException as e:  # model access is granted per workspace; a denied call must not fail the build
        rows.append(("ai_query", model, float("nan"), str(e)[:500]))
    df = pd.DataFrame(rows, columns=["method", "model", "ticket_extraction_accuracy", "error"]).assign(run_ts=run_ts)
    print(df.drop(columns="error").to_string(index=False), df.error.iloc[-1][:200])
    to_sdf(spark, df).write.mode("append").saveAsTable(f"{ev}.extraction_eval")


def llm_drafts(spark: SparkSession, model: str, cards: pd.DataFrame, proposals: pd.DataFrame) -> pd.DataFrame:
    """LLM writes the 8D draft per issue card; any failed or empty answer keeps the rule-based text."""
    from qd.rca import eight_d_prompt

    prompts = pd.DataFrame({"issue_id": cards.issue_id, "prompt": cards.apply(eight_d_prompt, axis=1)})
    to_sdf(spark, prompts).createOrReplaceTempView("draft_prompts")
    try:
        out = spark.sql(f"SELECT issue_id, ai_query('{model}', prompt) AS draft FROM draft_prompts").toPandas()
    except PySparkException as e:
        print("llm_drafts skipped:", str(e)[:300])
        return proposals
    drafts = out.set_index("issue_id").draft.str.strip().dropna()
    drafts = drafts[drafts != ""]
    p = proposals.copy()
    hit = p.issue_id.isin(drafts.index)
    p.loc[hit, "draft_text"] = p.loc[hit, "issue_id"].map(drafts)
    p.loc[hit, "drafted_by"] = model
    print(f"llm_drafts: {hit.sum()}/{len(p)} drafted by {model}")
    return p


def parity(tables: dict[str, pd.DataFrame], res: pd.DataFrame) -> None:
    """Cloud run must reproduce the local test results, or the job fails."""
    gbq, mr = tables["gold_batch_quality"], tables["gold_machine_risk"]
    m04 = gbq[gbq.machine_id == "M04"].groupby("prod_date")[["units_defective", "units_produced"]].sum()
    roll = m04.rolling(7).sum()
    crossing = (roll.units_defective / roll.units_produced > 0.05).idxmax()
    first_high = mr[(mr.machine_id == "M04") & (mr.risk_band == "high")].risk_date.min()
    checks = {
        "3/3 storylines detected": bool(res.detected.all()) and len(res) == 3,
        "3 issue cards": len(tables["gold_issue_cards"]) == 3,
        "M04 high >= 7 days early": first_high <= crossing - pd.Timedelta(days=7),
    }
    print(checks, "first_high", first_high, "crossing", crossing)
    failed = [k for k, v in checks.items() if not v]
    if failed:
        raise RuntimeError(f"parity gate failed: {failed}")


def probe(spark: SparkSession, a: argparse.Namespace) -> None:
    import shap
    import sklearn

    import qd

    print("qd", qd.__file__, "pandas", pd.__version__, "sklearn", sklearn.__version__, "shap", shap.__version__)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--step", required=True, choices=["probe", "bronze", "silver", "gold"])
    p.add_argument("--root", required=True)
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--eval-schema", required=True)
    p.add_argument("--experiment", required=True)
    p.add_argument("--llm-model", default="")
    a = p.parse_args()
    sys.path.insert(0, f"{a.root}/src")
    spark = SparkSession.builder.getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    {"probe": probe, "bronze": bronze, "silver": silver, "gold": gold}[a.step](spark, a)


if __name__ == "__main__":
    main()
