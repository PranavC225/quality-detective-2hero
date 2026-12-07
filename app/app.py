"""Quality Detective: plant risk, issue RCA with human-approved actions, and a deterministic chat stub."""

from __future__ import annotations

import json
import os
import re

import altair as alt
import pandas as pd
import streamlit as st

LOCAL = os.getenv("QD_LOCAL") == "1"
if LOCAL:
    import local_db
else:
    from databricks import sql
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.core import Config

WAREHOUSE = os.getenv("QD_WAREHOUSE_ID", "b1b34299cac61bd9")
FQ = os.getenv("QD_SCHEMA", "team_2hero.quality_detective")
Z_CAP = 10.0
BLUE, LIME, NAVY, GREY = "#4361EE", "#C5F23A", "#0E1320", "#F5F6F8"
FACTOR_NAMES = {
    "supplier_id": "Supplier",
    "lot_id": "Material lot",
    "machine_id": "Machine",
    "line_id": "Line",
    "line_shift": "Line · shift",
    "shift": "Shift",
    "operator_id": "Operator",
    "product_id": "Product",
}

st.set_page_config(page_title="Quality Detective", layout="wide")
st.markdown(
    f"""
<style>
.stApp {{ background: {GREY}; }}
html, body, [class*="css"] {{ font-family: Inter, -apple-system, Segoe UI, sans-serif; }}
.eyebrow {{ color: {BLUE}; font-size: 0.75rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
  border-bottom: 1px solid #D9DCE3; padding-bottom: 6px; margin-bottom: 10px; }}
.tile {{ background: #fff; border: 1px solid #E4E7EC; border-radius: 10px; padding: 18px 20px; height: 100%; margin-bottom: 12px; }}
.tile.dark {{ background: {NAVY}; border-color: {NAVY}; }}
.tile .num {{ color: {BLUE}; font-size: 2.1rem; font-weight: 700; line-height: 1.1; }}
.tile.dark .num {{ color: {LIME}; }}
.tile .lbl {{ color: #3A3F4B; font-size: 0.85rem; margin-top: 6px; }}
.tile.dark .lbl {{ color: #E6E8EE; }}
.sowhat {{ background: #EEF1FE; border-left: 4px solid {BLUE}; border-radius: 6px; padding: 12px 16px; margin: 8px 0 16px; }}
.sowhat b {{ color: {BLUE}; font-size: 0.75rem; letter-spacing: 0.08em; margin-right: 10px; }}
.stButton button[kind="primary"] {{ background: {BLUE}; border-color: {BLUE}; color: #fff; }}
.stButton button[kind="primary"]:hover {{ background: {NAVY}; border-color: {NAVY}; }}
.icard {{ background: #fff; border: 1px solid #E4E7EC; border-radius: 10px; padding: 16px 18px; height: 100%; }}
.icard .id {{ color: {BLUE}; font-size: 0.75rem; font-weight: 700; letter-spacing: 0.06em; }}
.icard .t {{ color: {NAVY}; font-weight: 600; margin: 4px 0 10px; line-height: 1.3; }}
.icard .m {{ color: #3A3F4B; font-size: 0.85rem; line-height: 1.6; }}
.icard .m b {{ color: {NAVY}; }}
.pill {{ display: inline-block; border-radius: 999px; padding: 1px 10px; font-size: 0.75rem; font-weight: 600; }}
.pill.proposed {{ background: #FFF4E0; color: #9A5B00; }}
.pill.approved {{ background: #E3F7E8; color: #1E7A3A; }}
.pill.rejected {{ background: #FDE7E7; color: #A12020; }}
.pill.contained {{ background: #E3F7E8; color: #1E7A3A; }}
.pill.active {{ background: #FDE7E7; color: #A12020; }}
.footer {{ color: #6B7280; font-size: 0.75rem; border-top: 1px solid #D9DCE3; margin-top: 32px; padding-top: 8px; }}
</style>""",
    unsafe_allow_html=True,
)


@st.cache_resource
def _conn():  # type: ignore[no-untyped-def]
    if LOCAL:
        return local_db.connect()
    cfg = Config()
    # Vanity workspace host does not serve the SQL endpoint; use the warehouse's own host.
    odbc = WorkspaceClient(config=cfg).warehouses.get(WAREHOUSE).odbc_params
    return sql.connect(
        server_hostname=odbc.hostname,
        http_path=odbc.path,
        credentials_provider=lambda: cfg.authenticate,
    )


@st.cache_data(ttl=60, show_spinner=False)
def q(query: str) -> pd.DataFrame:
    if LOCAL:
        return local_db.query(_conn(), query)
    with _conn().cursor() as c:
        c.execute(query)
        return c.fetchall_arrow().to_pandas()


def execute(query: str, params: dict) -> None:
    if LOCAL:
        local_db.query(_conn(), query, params)
    else:
        with _conn().cursor() as c:
            c.execute(query, params)
    q.clear()


def sek(x: float) -> str:
    return f"SEK {x:,.0f}".replace(",", " ")


def tile(num: str, label: str, dark: bool = False) -> str:
    return (
        f'<div class="tile{" dark" if dark else ""}"><div class="num">{num}</div><div class="lbl">{label}</div></div>'
    )


def eyebrow(text: str) -> None:
    st.markdown(f'<div class="eyebrow">{text}</div>', unsafe_allow_html=True)


def sowhat(text: str) -> None:
    st.markdown(f'<div class="sowhat"><b>SO WHAT</b>{text}</div>', unsafe_allow_html=True)


def load() -> dict[str, pd.DataFrame]:
    return {
        "cards": q(f"SELECT * FROM {FQ}.gold_issue_cards ORDER BY excess_copq_sek_90d DESC"),
        "risk": q(
            f"SELECT r.*, m.line_id, m.machine_type FROM {FQ}.gold_machine_risk r "
            f"JOIN {FQ}.silver_machines m USING (machine_id) WHERE risk_date >= date_sub((SELECT max(risk_date) "
            f"FROM {FQ}.gold_machine_risk), 60)"
        ),
        "kpi": q(
            f"SELECT date_trunc('week', prod_date) AS week, line_id, count(DISTINCT prod_date) AS days, "
            f"sum(copq_sek) AS copq_sek FROM {FQ}.gold_daily_kpi GROUP BY 1, 2 ORDER BY 1, 2"
        ),
        "copq90": q(
            f"SELECT sum(copq_sek) AS copq FROM {FQ}.gold_batch_quality "
            f"WHERE prod_date > date_sub((SELECT max(prod_date) FROM {FQ}.gold_batch_quality), 90)"
        ),
        "lines": q(
            f"SELECT line_id, sum(copq_sek) AS copq, sum(units_defective) AS defects, sum(units_produced) AS units, "
            f"sum(complaint_count) AS complaints FROM {FQ}.gold_batch_quality "
            f"WHERE prod_date > date_sub((SELECT max(prod_date) FROM {FQ}.gold_batch_quality), 90) GROUP BY 1 ORDER BY 1"
        ),
        # Days from production to the customer complaint: the delay the plant data removes.
        "lag": q(
            f"SELECT percentile_approx(datediff(t.created_ts, b.prod_date), 0.5) AS days "
            f"FROM {FQ}.gold_ticket_signals t JOIN {FQ}.gold_batch_quality b ON t.linked_batch_id = b.batch_id "
            f"WHERE t.defect_type != 'none'"
        ),
        # 67 days so the 7-day rolling rate is defined across the whole 60-day risk window.
        "daily": q(
            f"SELECT machine_id, prod_date, sum(units_defective) AS defects, sum(units_produced) AS units "
            f"FROM {FQ}.gold_batch_quality WHERE prod_date > date_sub((SELECT max(prod_date) "
            f"FROM {FQ}.gold_batch_quality), 67) GROUP BY 1, 2"
        ),
        "impact": q(f"SELECT * FROM {FQ}.gold_fix_impact ORDER BY savings_sek_year DESC"),
        "fixcfg": q(f"SELECT param, value FROM {FQ}.config_fix"),
        "mach": q(
            f"SELECT line_id, machine_id, sum(copq_sek) AS copq FROM {FQ}.gold_batch_quality "
            f"WHERE prod_date > date_sub((SELECT max(prod_date) FROM {FQ}.gold_batch_quality), 90) GROUP BY 1, 2"
        ),
        "lift": q(f"SELECT * FROM {FQ}.gold_root_cause_lift WHERE excess_copq_sek > 0 ORDER BY excess_copq_sek DESC"),
    }


def linked_issue(machine: pd.Series, cards: pd.DataFrame) -> str:
    """A machine can be at risk because of a line/shift issue, not its own fault (M05 sits on L2)."""
    for _, c in cards.iterrows():
        if c.factor == "machine_id" and c.factor_value == machine.machine_id:
            return f"{c.issue_id}: own issue"
        if c.factor == "line_shift" and c.factor_value.split("|")[0] == machine.line_id:
            return f"{c.issue_id}: {c.factor_value.replace('|', ' ')} issue"
    return ""


def plant_view(d: dict[str, pd.DataFrame]) -> None:
    cards, risk = d["cards"], d["risk"]
    today = risk[risk.risk_date == risk.risk_date.max()].copy()
    high = today[today.risk_band == "high"]
    eyebrow("01 · Plant risk")
    st.markdown(f"### {len(cards)} recurring quality issues cost {sek(cards.excess_copq_sek_90d.sum())} in 90 days")
    cols = st.columns(4)
    cols[0].markdown(
        tile(sek(cards.excess_copq_sek_90d.sum()), "excess cost from recurring issues, 90 days", True),
        unsafe_allow_html=True,
    )
    cols[1].markdown(
        tile(sek(float(d["copq90"].copq.iloc[0])), "total cost, 90 days"), unsafe_allow_html=True
    )
    cols[2].markdown(
        tile(sek(cards.projected_copq_sek_next_30d.sum()), "projected next 30 days if nothing changes"),
        unsafe_allow_html=True,
    )
    cols[3].markdown(
        tile(
            str(len(high)),
            f"machine{'' if len(high) == 1 else 's'} at high risk for {pd.Timestamp(today.risk_date.max()):%d %b}",
        ),
        unsafe_allow_html=True,
    )
    # Past excess is sunk; the so-what must point at cost still to come.
    fwd = cards.sort_values("projected_copq_sek_next_30d", ascending=False).iloc[0]
    contained = cards[cards.projected_copq_sek_next_30d == 0].issue_id.tolist()
    msg = (
        f"{fwd.issue_id} is still active: it costs {sek(fwd.projected_copq_sek_next_30d)} "
        "in the next 30 days unless fixed now."
    )
    if contained:
        msg += f" {', '.join(contained)} is contained (affected lots used up), so no further cost."
    sowhat(msg)

    eyebrow("Recurring issues, ranked by excess cost")
    for col, (_, c) in zip(st.columns(len(cards)), cards.iterrows(), strict=True):
        nxt = c.projected_copq_sek_next_30d
        state = (
            '<span class="pill contained">contained</span>'
            if nxt == 0
            else f'<span class="pill active">active · {sek(nxt)} next 30 days</span>'
        )
        col.markdown(
            f'<div class="icard"><div class="id">{c.issue_id}</div><div class="t">{c.title}</div>'
            f'<div class="m">Excess cost, 90 days: <b>{sek(c.excess_copq_sek_90d)}</b><br>'
            f"Defect rate <b>{c.lift:.1f}x</b> baseline · <b>{int(c.linked_ticket_count)}</b> complaints<br>"
            f"{state}</div></div>",
            unsafe_allow_html=True,
        )
    st.caption("Open the Issue RCA tab for the evidence and the proposed action.")
    st.caption("Open the Business case tab for the predicted payback of fixing these issues.")

    eyebrow("Machine early warning")
    today["drift"] = today.vib_drift_z.map(lambda z: f">{Z_CAP:.0f}σ" if z >= Z_CAP else f"{z:.1f}σ")
    today["driver"] = today.top_drivers.map(lambda s: json.loads(s)[0]["feature"].replace("_", " "))
    today["context"] = today.apply(linked_issue, axis=1, cards=cards)
    today["band"] = today.risk_band.map(BADGE)
    today["pred"] = today.predicted_defect_rate * 100
    today["order"] = today.risk_band.map({"high": 0, "watch": 1, "low": 2})
    today = today.sort_values(["order", "predicted_defect_rate"], ascending=[True, False])
    st.dataframe(
        today[["machine_id", "line_id", "band", "pred", "drift", "driver", "context"]],
        hide_index=True,
        use_container_width=True,
        column_config={
            "machine_id": st.column_config.TextColumn("Machine", width="small"),
            "line_id": st.column_config.TextColumn("Line", width="small"),
            "band": st.column_config.TextColumn("Cost Risk", width="small"),
            "pred": st.column_config.NumberColumn("Predicted defect rate", format="%.1f%%"),
            "drift": st.column_config.TextColumn("Vibration drift", width="small"),
            "driver": st.column_config.TextColumn("Top driver"),
            "context": st.column_config.TextColumn("Linked issue"),
        },
    )
    st.caption(
        "Risk = model prediction (next-day defect rate) or vibration drift vs the machine's own 30-day baseline."
    )

    left, right = st.columns(2)
    with left:
        eyebrow("Risk trend")
        pick = st.selectbox("Machine", today.machine_id, index=0, label_visibility="collapsed")
        risk_trend(risk[risk.machine_id == pick], d["daily"][d["daily"].machine_id == pick])
    with right:
        eyebrow("Weekly cost of poor quality, by line")
        wk = d["kpi"][d["kpi"].days == 7].copy()
        wk["label"] = pd.to_datetime(wk.week).dt.strftime("%d %b")
        st.altair_chart(
            alt.Chart(wk)
            .mark_bar()
            .encode(
                x=alt.X(
                    "label:N",
                    sort=wk.sort_values("week").label.unique().tolist(),
                    title="Week starting",
                    axis=alt.Axis(labelAngle=-45),
                ),
                y=alt.Y("sum(copq_sek):Q", title="SEK per week", axis=alt.Axis(format="~s")),
                color=alt.Color(
                    "line_id:N",
                    title="Line",
                    scale=alt.Scale(domain=["L1", "L2", "L3"], range=["#8C9BF2", BLUE, "#C9D1FB"]),
                    legend=alt.Legend(orient="top"),
                ),
                order=alt.Order("line_id:N"),
                tooltip=[
                    alt.Tooltip("label:N", title="Week starting"),
                    alt.Tooltip("line_id:N", title="Line"),
                    alt.Tooltip("copq_sek:Q", title="SEK", format=",.0f"),
                ],
            )
            .properties(height=260),
            use_container_width=True,
        )
        ln = d["lines"].copy()
        ln["cost"] = ln.copq.map(sek)
        ln["year"] = (ln.copq * 365 / 90).map(sek)
        ln["share"] = ln.copq / ln.copq.sum() * 100
        ln["rate"] = ln.defects / ln.units * 100
        st.dataframe(
            ln[["line_id", "cost", "share", "year", "rate", "complaints"]],
            hide_index=True,
            use_container_width=True,
            column_config={
                "line_id": st.column_config.TextColumn("Line", width="small"),
                "cost": st.column_config.TextColumn("Cost, 90 days"),
                "share": st.column_config.NumberColumn("Share", format="%.0f%%"),
                "year": st.column_config.TextColumn("Per year (est.)"),
                "rate": st.column_config.NumberColumn("Defect rate", format="%.2f%%"),
                "complaints": st.column_config.NumberColumn("Complaints"),
            },
        )
        st.caption("One plant in the data, so the breakdown is by line. Chart shows full weeks only.")


def confidence(r) -> str:  # type: ignore[no-untyped-def]
    if r.status != "active":
        return "Low: repeat only"
    agree = r.savings_low_sek_year / r.savings_sek_year if r.savings_sek_year else 0.0
    one_source = len(json.loads(r.prediction_sources)) < 2
    if agree >= 0.7 and not one_source:
        return "High"
    return "Medium" if agree >= 0.4 and not one_source else "Low"


def cost_breakdown(d: dict[str, pd.DataFrame]) -> None:
    """Where the 90-day cost of poor quality comes from, one view at a time."""
    total = float(d["copq90"].copq.iloc[0])
    eyebrow(f"Where the {sek(total)} comes from · last 90 days")
    view = st.segmented_control(
        "Break down by", ["Issue", "Line", "Machine"], default="Issue", label_visibility="collapsed"
    )
    if view == "Line":
        t = d["lines"].rename(columns={"line_id": "Part", "copq": "Cost"})[["Part", "Cost"]]
    elif view == "Machine":
        m = d["mach"].sort_values("copq", ascending=False)
        t = pd.DataFrame({"Part": m.machine_id + " (" + m.line_id + ")", "Cost": m.copq})
    else:
        c = d["cards"]
        rest = total - float(c.excess_copq_sek_90d.sum())
        t = pd.DataFrame(
            {
                "Part": [*(c.issue_id + ": " + c.title), "Normal scrap, rework and complaints (no recurring cause)"],
                "Cost": [*c.excess_copq_sek_90d, rest],
            }
        )
    t = t.sort_values("Cost", ascending=False)
    t["Share"] = t.Cost / total
    t["Cost"] = t.Cost.map(sek)
    st.dataframe(
        t,
        hide_index=True,
        use_container_width=True,
        column_config={"Share": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1)},
    )


def other_problems(d: dict[str, pd.DataFrame]) -> None:
    """Elevated segments that are not issue cards: what fixing them could save, and why they are not proven yet."""
    cards, lift = d["cards"], d["lift"]
    line_of = dict(zip(d["mach"].machine_id, d["mach"].line_id))
    # A segment overlaps a card when it has the same defect type and contains or sits inside the card's segment.
    covered: dict[str, set[str]] = {}
    for c in cards.itertuples():
        vals = set(c.factor_value.split("|"))
        vals |= {v.split("-")[1] for v in vals if v.startswith("LOT-")} | {line_of[v] for v in vals if v in line_of}
        covered.setdefault(c.defect_type, set()).update(vals)
    over = lift.apply(
        lambda r: bool(
            {*r.factor_value.split("|"), line_of.get(r.factor_value, "")} & covered.get(r.defect_type, set())
        ),
        axis=1,
    )
    o = lift[~over & (lift.lift > 1.2)].head(6)
    eyebrow(f"Other problem areas · {len(o)} beyond the issues above")
    if o.empty:
        st.caption("No other segment runs above the plant baseline.")
        return

    def why(r) -> str:  # type: ignore[no-untyped-def]
        if r.lift < 2:
            return f"only {r.lift:.1f}× baseline"
        if r.p_value >= 0.01:
            return "could be chance"
        if r.excess_defects < 20:
            return "too few defects"
        return f"seen in {r.weeks_present} weeks only"

    st.dataframe(
        pd.DataFrame(
            {
                "Segment": o.factor.map(FACTOR_NAMES).fillna(o.factor) + " " + o.factor_value.str.replace("|", " · "),
                "Defect": o.defect_type.str.replace("_", " "),
                "Rate vs baseline": o.lift.map("{:.1f}×".format),
                "Excess cost, 90 days": o.excess_copq_sek.map(sek),
                "Max saving / year": (o.excess_copq_sek * 365 / 90).map(sek),
                "Not an issue yet because": o.apply(why, axis=1),
            }
        ),
        hide_index=True,
        use_container_width=True,
    )
    st.caption(
        "Max saving assumes the segment drops to the plant baseline: an upper bound with low confidence. Each one "
        "becomes an issue card with a fix and payback once it passes the same tests (≥2× baseline, p < 0.01, "
        "≥20 excess defects, ≥3 weeks)."
    )


def business_case(d: dict[str, pd.DataFrame]) -> None:
    """GM view: predicted effect of each fix, what it costs, and whether the investment pays back."""
    fi = d["impact"]
    cfg = dict(zip(d["fixcfg"].param, d["fixcfg"].value.astype(float)))
    rollout, run = cfg["platform_rollout"], cfg["platform_run"]
    invest = float(fi.fix_cost_sek.sum()) + rollout
    # Contained issues (ISS-001: lots used up) have no cost still to come, so the headline counts active issues
    # only; the repeat a contained issue's fix prevents counts in the high case alone.
    act = fi[fi.status == "active"]
    sav, low = float(act.savings_sek_year.sum()), float(act.savings_low_sek_year.sum())
    high = float(fi.savings_high_sek_year.sum())

    def payback(s: float) -> float:
        return invest / ((s - run) / 12) if s > run else float("inf")

    def months(x: float) -> str:
        return "never" if x == float("inf") or pd.isna(x) else f"{x:.1f} mo"

    pb, pb_low = payback(sav), payback(low)
    net3 = 3 * (sav - run) - invest
    copq_year = float(d["copq90"].copq.iloc[0]) * 365 / 90
    cut = float(act.defects_avoided_year.sum()) / (float(d["lines"].defects.sum()) * 365 / 90)
    lag = int(d["lag"].days.iloc[0])

    eyebrow("Business case · predicted from the plant's data, no inputs")
    r1 = st.columns(3)
    r1[0].markdown(
        tile(sek(invest), f"one-off: {sek(rollout)} rollout + fixes below, then {sek(run)}/year to run"),
        unsafe_allow_html=True,
    )
    r1[1].markdown(
        tile(sek(sav), f"predicted savings per year (range {sek(low)} to {sek(high)})", True), unsafe_allow_html=True
    )
    r1[2].markdown(tile(months(pb), f"payback, {months(pb_low)} in the low case"), unsafe_allow_html=True)
    r2 = st.columns(3)
    r2[0].markdown(tile(sek(net3), "net benefit over 3 years, after rollout and run cost"), unsafe_allow_html=True)
    r2[1].markdown(tile(f"−{cut:.0%}", "fewer defects per year, predicted"), unsafe_allow_html=True)
    r2[2].markdown(
        tile(f"~{lag} days", "earlier than the customer complaint: median time from production to complaint"),
        unsafe_allow_html=True,
    )

    def rate(x: float) -> str:
        return f"{x:.2%}"

    live = fi.status == "active"
    tbl = pd.DataFrame(
        {
            "Issue": fi.issue_id,
            "Fix": fi.fix,
            "Defect rate now → predicted": fi.defect_rate_now.map(rate) + " → " + fi.defect_rate_after.map(rate),
            "Issue removed": fi.share_of_issue_removed.map("{:.0%}".format),
            "Fix cost": fi.fix_cost_sek.map(sek),
            "Savings / year": [
                f"{m / 1e6:.2f} M ({lo / 1e6:.2f}–{hi / 1e6:.2f})" if a else f"0 now, {m / 1e6:.2f} M if it recurs"
                for m, lo, hi, a in zip(fi.savings_sek_year, fi.savings_low_sek_year, fi.savings_high_sek_year, live)
            ],
            "Payback": [months(p) if a else f"{months(p)} if it recurs" for p, a in zip(fi.payback_months, live)],
            "Confidence": [confidence(r) for r in fi.itertuples()],
            "Worth it": fi.worth_it.map({True: "yes", False: "no"}),
        }
    )
    st.dataframe(
        tbl,
        hide_index=True,
        use_container_width=True,
        column_config={
            "Confidence": st.column_config.TextColumn(
                help="High: the plant's own history and the risk model predict savings within 30% of each other. "
                "Medium: within 60%. Low: they disagree more, or only one source exists."
            )
        },
    )
    headroom = sav - run  # largest investment that still pays back in 12 months at the predicted savings
    st.markdown(
        f"**How far to trust it.** Measured from the plant's data: defect rates, volumes and the cost per defect "
        f"(config_copq). Assumed: the fix costs and the {sek(rollout)} rollout (config_fix), for plant finance to "
        f"replace with quotes. Payback stays within 12 months unless the investment exceeds {sek(headroom)} "
        f"({headroom / invest:.1f}× the estimate). If only the low case holds, payback is {months(pb_low)}."
    )
    with st.expander("How each predicted rate is built"):
        st.dataframe(
            pd.DataFrame(
                {
                    "Issue": fi.issue_id,
                    "Predicted from (defect rate after the fix)": fi.prediction_sources.map(
                        lambda s: "; ".join(f"{k}: {v:.2%}" for k, v in json.loads(s).items())
                    ),
                }
            ),
            hide_index=True,
            use_container_width=True,
        )

    if pb <= 12:
        verdict = (
            f"Invest. Predicted payback is {months(pb)} ({months(pb_low)} if only the low case holds), "
            f"{sek(net3)} net over 3 years."
        )
    elif pb <= 36:
        verdict = f"Marginal. Payback takes {months(pb)}. Start with the fix that pays back fastest."
    else:
        verdict = f"Do not invest. {sek(sav)} a year of predicted savings does not recover {sek(invest)}."
    verdict += (
        f" Quality still costs about {sek(max(copq_year - sav, 0))} a year after the fixes: normal scrap and rework,"
        " not these issues."
    )
    sowhat(verdict)
    st.caption(
        "Prototype, synthetic data. Predicted rate after the fix = mean of the plant's own history (machine before "
        "the issue, same line on the other shift, same supplier's other lots) and the risk model's counterfactual "
        "(the machine's healthy vibration and fresh calibration, no night share). Savings = rate drop × yearly "
        "volume × cost per defect from config_copq. Fix costs come from config_fix. Savings in SEK M, low–high "
        "from the spread between the prediction sources. Headline counts active issues only; a contained issue's "
        "repeat counts in the high case alone."
    )


BADGE = {"high": "🔴 high", "watch": "🟠 watch", "low": "🟢 low"}
THRESHOLD = 0.05


def risk_trend(r: pd.DataFrame, daily: pd.DataFrame) -> None:
    """Model prediction vs the 7-day rolling actual rate, with the 5% line the parity gate uses."""
    roll = daily.sort_values("prod_date").set_index("prod_date")[["defects", "units"]].rolling(7).sum()
    actual = (roll.defects / roll.units).rename("value").reset_index().rename(columns={"prod_date": "risk_date"})
    actual["series"] = "Actual, 7-day rolling"
    pred = r[["risk_date", "predicted_defect_rate"]].rename(columns={"predicted_defect_rate": "value"})
    pred["series"] = "Model prediction"
    start = r.risk_date.min()
    lines = pd.concat([pred, actual[actual.risk_date >= start]])
    lines["risk_date"] = pd.to_datetime(lines.risk_date)
    chart = (
        alt.Chart(lines)
        .mark_line(strokeWidth=2)
        .encode(
            x=alt.X("risk_date:T", title=None, axis=alt.Axis(format="%d %b")),
            y=alt.Y("value:Q", title="defect rate", axis=alt.Axis(format="%")),
            color=alt.Color(
                "series:N",
                scale=alt.Scale(domain=["Model prediction", "Actual, 7-day rolling"], range=[BLUE, "#9AA3B5"]),
                legend=alt.Legend(orient="bottom", title=None),
            ),
            tooltip=["series:N", alt.Tooltip("risk_date:T", format="%d %b"), alt.Tooltip("value:Q", format=".1%")],
        )
    )
    thr = alt.Chart(pd.DataFrame({"y": [THRESHOLD]})).mark_rule(color="#D64545", strokeDash=[4, 4]).encode(y="y:Q")
    layers = [chart, thr]
    first_high = r[r.risk_band == "high"].risk_date.min()
    over = actual[(actual.risk_date >= start) & (actual.value > THRESHOLD)].risk_date.min()
    if pd.notna(first_high):
        mark = pd.DataFrame({"x": [pd.Timestamp(first_high)], "label": ["flagged high"]})
        layers.append(alt.Chart(mark).mark_rule(color=NAVY, strokeWidth=2).encode(x="x:T"))
        layers.append(
            alt.Chart(mark)
            .mark_text(align="left", dx=4, color=NAVY, fontWeight="bold")
            .encode(x="x:T", y=alt.value(12), text="label:N")
        )
    st.altair_chart(alt.layer(*layers).properties(height=300), use_container_width=True)
    if pd.notna(first_high) and pd.notna(over) and pd.Timestamp(over) > pd.Timestamp(first_high):
        lead = (pd.Timestamp(over) - pd.Timestamp(first_high)).days
        sowhat(
            f"Model flagged high on {pd.Timestamp(first_high):%d %b}, <strong>{lead} days</strong> "
            f"before the 7-day defect rate crossed 5% ({pd.Timestamp(over):%d %b})."
        )
    else:
        st.caption("Red dashed line: 5% defect rate.")


def rca_view(d: dict[str, pd.DataFrame], user: str) -> None:
    cards = d["cards"]
    eyebrow("02 · Issue root cause")
    titles = cards.set_index("issue_id").title
    iid = st.selectbox("Issue", cards.issue_id, format_func=lambda i: f"{i} · {titles[i]}")
    c = cards.set_index("issue_id").loc[iid]
    ev = json.loads(c.evidence)
    st.markdown(f"### {c.title}")
    cols = st.columns(4)
    cols[0].markdown(tile(sek(c.excess_copq_sek_90d), "excess cost, 90 days", True), unsafe_allow_html=True)
    cols[1].markdown(
        tile(f"{c.lift:.1f}x", f"defect rate {ev['defect_rate']:.1%} vs {ev['baseline_rate']:.2%} baseline"),
        unsafe_allow_html=True,
    )
    cols[2].markdown(
        tile(str(ev["weeks_present"]), f"weeks recurring since {ev['first_seen']}"), unsafe_allow_html=True
    )
    cols[3].markdown(
        tile(str(int(c.linked_ticket_count)), "customer complaints traced to these batches"), unsafe_allow_html=True
    )
    sowhat(c.explanation)

    left, right = st.columns([3, 2])
    with left:
        eyebrow("Weekly defect rate in the affected batches")
        wk = pd.DataFrame(ev["weekly"])
        base = (
            alt.Chart(wk)
            .mark_line(point=True, color=BLUE)
            .encode(
                x=alt.X("week:T", title=None),
                y=alt.Y("rate:Q", title=c.defect_type, axis=alt.Axis(format="%"), scale=alt.Scale(zero=False)),
            )
        )
        rule = (
            alt.Chart(pd.DataFrame({"y": [ev["baseline_rate"]]}))
            .mark_rule(color="#9AA3B5", strokeDash=[4, 4])
            .encode(y="y:Q")
        )
        st.altair_chart(base + rule, use_container_width=True)
        eyebrow("Other suspects for this defect type (lift analysis)")
        lift = q(
            f"SELECT factor, factor_value, lift, excess_copq_sek, p_value, weeks_present FROM {FQ}.gold_root_cause_lift "
            f"WHERE defect_type = '{c.defect_type}' ORDER BY excess_copq_sek DESC LIMIT 8"
        )
        lift["factor"] = lift.factor.map(lambda f: FACTOR_NAMES.get(f, f.replace("_", " ")))
        lift["factor_value"] = lift.factor_value.str.replace("|", " · ", regex=False)
        lift["excess_copq_sek"] = lift.excess_copq_sek.map(lambda x: sek(x).removeprefix("SEK "))
        # p-values from huge-n binomial tests underflow to 0; show a floor instead of "0.0e+0".
        lift["p_value"] = lift.p_value.map(lambda p: "< 1e-16" if p < 1e-16 else f"{p:.1e}")
        st.dataframe(
            lift,
            hide_index=True,
            use_container_width=True,
            column_config={
                "factor": "Factor",
                "factor_value": "Value",
                "lift": st.column_config.NumberColumn("Lift vs baseline", format="%.1fx"),
                "excess_copq_sek": "Excess COPQ (SEK)",
                "p_value": "p-value",
                "weeks_present": "Weeks seen",
            },
        )
    with right:
        eyebrow("Evidence")
        st.markdown(
            f"- Vibration in/out: **{ev['avg_vibration_in']} / {ev['avg_vibration_out']} mm/s**\n"
            f"- Batches > 8 h since calibration in/out: **{ev['pct_calibration_overdue_in']:.0%} / "
            f"{ev['pct_calibration_overdue_out']:.0%}**\n"
            f"- Batches / units affected: **{ev['batches']} / {ev['units']}**\n"
            f"- Sample complaints: {', '.join(ev['ticket_ids'][:5]) or 'none'}"
        )
        eyebrow("Proposed action · needs human approval")
        props = q(f"SELECT * FROM {FQ}.action_proposals WHERE issue_id = '{iid}' ORDER BY proposal_id")
        for _, p in props.iterrows():
            st.markdown(
                f'**{p.action_type.replace("_", " ").capitalize()}** &nbsp;<span class="pill {p.status}">{p.status}</span>',
                unsafe_allow_html=True,
            )
            by = p.get("drafted_by")
            if isinstance(by, str) and by != "rules":
                st.caption(f"8D draft written by {by.removeprefix('system.ai.')} (ai_query) from the evidence above.")
            with st.container(border=True):
                # One paragraph per 8D step; the LLM draft arrives as one run-on block.
                st.markdown(re.sub(r"\s*(\**D[1-8]\b)", r"\n\n\1", p.draft_text).strip())
            if p.status == "proposed":
                a, r, _ = st.columns([1, 1, 2])
                for col, label, status in ((a, "Approve", "approved"), (r, "Reject", "rejected")):
                    if col.button(
                        label, key=f"{p.proposal_id}-{status}", type="primary" if status == "approved" else "secondary"
                    ):
                        execute(
                            f"UPDATE {FQ}.action_proposals SET status = :status, decided_by = :user, "
                            "decided_ts = current_timestamp() WHERE proposal_id = :pid AND status = 'proposed'",
                            {"status": status, "user": user, "pid": p.proposal_id},
                        )
                        st.rerun()
            else:
                st.caption(f"Decided by {p.decided_by} at {p.decided_ts}")


INTENTS = [
    (
        ("cost", "copq", "expensive", "sek", "money"),
        "Top issues by excess cost",
        "SELECT issue_id, title, excess_copq_sek_90d FROM {fq}.gold_issue_cards ORDER BY excess_copq_sek_90d DESC",
    ),
    (
        ("risk", "machine", "drift", "warning"),
        "Machines at high or watch risk on the latest day",
        (
            "SELECT machine_id, risk_band, round(predicted_defect_rate, 4) AS predicted_defect_rate "
            "FROM {fq}.gold_machine_risk WHERE risk_date = (SELECT max(risk_date) FROM {fq}.gold_machine_risk) "
            "AND risk_band <> 'low' ORDER BY predicted_defect_rate DESC"
        ),
    ),
    (
        ("complain", "ticket", "customer"),
        "Complaints by defect type, last 90 days",
        (
            "SELECT defect_type, count(*) AS tickets FROM {fq}.gold_ticket_signals "
            "WHERE created_ts > date_sub((SELECT max(created_ts) FROM {fq}.gold_ticket_signals), 90) "
            "GROUP BY 1 ORDER BY 2 DESC"
        ),
    ),
    (
        ("supplier", "lot", "material"),
        "Supplier and lot findings",
        (
            "SELECT factor, factor_value, defect_type, round(lift, 1) AS lift, excess_copq_sek "
            "FROM {fq}.gold_root_cause_lift "
            "WHERE factor IN ('supplier_id', 'lot_id') ORDER BY excess_copq_sek DESC LIMIT 5"
        ),
    ),
    (
        ("action", "approve", "proposal", "8d", "quarantine"),
        "Action proposals and their status",
        "SELECT proposal_id, issue_id, action_type, status, decided_by FROM {fq}.action_proposals ORDER BY proposal_id",
    ),
    (
        ("yield", "trend", "line"),
        "First-pass yield by line, last 30 days",
        (
            "SELECT line_id, round(sum(units_produced - units_defective) / sum(units_produced), 4) AS first_pass_yield "
            "FROM {fq}.gold_daily_kpi WHERE prod_date > date_sub((SELECT max(prod_date) FROM {fq}.gold_daily_kpi), 30) "
            "GROUP BY 1 ORDER BY 1"
        ),
    ),
]


EXAMPLES = [
    "What costs us most?",
    "Which machines are at risk?",
    "Which suppliers or lots are suspect?",
    "What actions are waiting for approval?",
]


def chat() -> None:
    eyebrow("03 · Ask the data")
    st.caption(
        "Prototype: questions map to fixed SQL over the gold tables. "
        "The build runs Claude Haiku (system.ai) on tickets: about 98% correct vs ground truth. "
        "Free-form questions: the [Genie space](https://diggibyte.databricks.com/genie/rooms/"
        "01f1ed6e4ffd1ac3ad141a8a7fbce42f) answers over the same gold tables."
    )
    if "msgs" not in st.session_state:
        st.session_state.msgs = []
    clicked = None
    if not st.session_state.msgs:
        st.markdown("**Try one of these:**")
        for col, ex in zip(st.columns(len(EXAMPLES)), EXAMPLES, strict=True):
            if col.button(ex, use_container_width=True):
                clicked = ex
    for m in st.session_state.msgs:
        with st.chat_message(m["role"]):
            st.write(m["text"])
            if m.get("df") is not None:
                st.dataframe(m["df"], hide_index=True, use_container_width=True)
    if prompt := (st.chat_input("e.g. Which machines are at risk? What costs us most?") or clicked):
        st.session_state.msgs.append({"role": "user", "text": prompt})
        hit = next((i for i in INTENTS if any(k in prompt.lower() for k in i[0])), None)
        if hit:
            msg = {"role": "assistant", "text": hit[1], "df": q(hit[2].format(fq=FQ))}
        else:
            msg = {
                "role": "assistant",
                "text": "I can answer about cost, machine risk, complaints, suppliers/lots, actions and yield.",
            }
        st.session_state.msgs.append(msg)
        st.rerun()


def main() -> None:
    user = st.context.headers.get("X-Forwarded-Email") or os.getenv("QD_LOCAL_USER", "local-dev")
    st.markdown(
        f'<div class="eyebrow">Quality Detective · Plant 1<span style="float:right;color:#6B7280">{user.split("@")[0]}</span></div>',
        unsafe_allow_html=True,
    )
    d = load()
    t1, t2, t3, t4 = st.tabs(["Plant risk", "Business case", "Issue RCA", "Ask"])
    with t1:
        plant_view(d)
    with t2:
        business_case(d)
        cost_breakdown(d)
        other_problems(d)
    with t3:
        rca_view(d, user)
    with t4:
        chat()
    st.markdown(
        '<div class="footer">Prototype on synthetic data with planted storylines. Not validated on real plant data. '
        "Actions are proposals only; nothing executes without human approval.</div>",
        unsafe_allow_html=True,
    )


main()
