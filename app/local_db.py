"""Local backend for the app (QD_LOCAL=1): the seed-42 pandas build in an in-memory DuckDB.

Lets anyone run the app and reproduce the results without a Databricks workspace. The app's
Databricks SQL is transpiled to DuckDB with sqlglot. The eval schema is never loaded, so the app
still cannot see the answer key.
"""

from __future__ import annotations

import re

import duckdb
import pandas as pd
import sqlglot

from qd.pipeline import run_local

CATALOG, SCHEMA = "team_2hero", "quality_detective"


def connect(seed: int = 42) -> duckdb.DuckDBPyConnection:
    tables = run_local(seed).tables
    con = duckdb.connect()
    con.execute(f"ATTACH ':memory:' AS {CATALOG}")
    con.execute(f"CREATE SCHEMA {CATALOG}.{SCHEMA}")
    for name, df in tables.items():
        # On Databricks the job writes silver_* from bronze_* after row-level quality rules; the
        # synthetic bronze rows pass those rules, so locally silver_* is the bronze frame.
        target = "silver_" + name.removeprefix("bronze_") if name.startswith("bronze_") else name
        # All-null columns (decided_by, decided_ts before any approval) would get DuckDB's NULL type.
        empty = [c for c in df.columns if df[c].isna().all()]
        df = df.astype({c: "datetime64[ns]" if c.endswith("_ts") else "string" for c in empty})
        con.register("_src", df)
        con.execute(f"CREATE TABLE {CATALOG}.{SCHEMA}.{target} AS SELECT * FROM _src")
        con.unregister("_src")
    return con


def to_duckdb(query: str) -> str:
    sql = sqlglot.transpile(query, read="databricks", write="duckdb")[0]
    # Named parameters: Databricks uses :name, DuckDB uses $name. Skip :: casts.
    return re.sub(r"(?<![:\w]):(\w+)", r"$\1", sql)


def query(con: duckdb.DuckDBPyConnection, q: str, params: dict | None = None) -> pd.DataFrame:
    cur = con.cursor()
    cur.execute(to_duckdb(q), params or {})
    return cur.fetchdf() if cur.description else pd.DataFrame()
