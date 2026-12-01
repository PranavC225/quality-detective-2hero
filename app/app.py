"""Quality Detective: plant risk, issue RCA with human-approved actions, and a deterministic chat stub."""

from __future__ import annotations

import json
import os

import altair as alt
import pandas as pd
import streamlit as st
from databricks import sql
from databricks.sdk import WorkspaceClient
from databricks.sdk.core import Config

WAREHOUSE = os.getenv("QD_WAREHOUSE_ID", "b1b34299cac61bd9")
FQ = os.getenv("QD_SCHEMA", "team_2hero.quality_detective")
Z_CAP = 10.0
BLUE, LIME, NAVY, GREY = "#4361EE", "#C5F23A", "#0E1320", "#F5F6F8"

st.set_page_config(page_title="Quality Detective", layout="wide")
st.markdown(
    f"""
<style>
.stApp {{ background: {GREY}; }}
html, body, [class*="css"] {{ font-family: Inter, -apple-system, Segoe UI, sans-serif; }}
.eyebrow {{ color: {BLUE}; font-size: 0.75rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
  border-bottom: 1px solid #D9DCE3; padding-bottom: 6px; margin-bottom: 10px; }}
.tile {{ background: #fff; border: 1px solid #E4E7EC; border-radius: 10px; padding: 18px 20px; height: 100%; }}
.tile.dark {{ background: {NAVY}; border-color: {NAVY}; }}
.tile .num {{ color: {BLUE}; font-size: 2.1rem; font-weight: 700; line-height: 1.1; }}
.tile.dark .num {{ color: {LIME}; }}
.tile .lbl {{ color: #3A3F4B; font-size: 0.85rem; margin-top: 6px; }}
.tile.dark .lbl {{ color: #E6E8EE; }}
.sowhat {{ background: #EEF1FE; border-left: 4px solid {BLUE}; border-radius: 6px; padding: 12px 16px; margin: 8px 0 16px; }}
.sowhat b {{ color: {BLUE}; font-size: 0.75rem; letter-spacing: 0.08em; margin-right: 10px; }}
.stButton button[kind="primary"] {{ background: {BLUE}; border-color: {BLUE}; color: #fff; }}
.stButton button[kind="primary"]:hover {{ background: {NAVY}; border-color: {NAVY}; }}
.footer {{ color: #6B7280; font-size: 0.75rem; border-top: 1px solid #D9DCE3; margin-top: 32px; padding-top: 8px; }}
</style>""",
    unsafe_allow_html=True,
)


@st.cache_resource
def _conn():  # type: ignore[no-untyped-def]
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
    with _conn().cursor() as c:
        c.execute(query)
        return c.fetchall_arrow().to_pandas()


def execute(query: str, params: dict) -> None:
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
            f"SELECT date_trunc('week', prod_date) AS week, count(DISTINCT prod_date) AS days, sum(copq_sek) AS copq_sek, "
            f"sum(units_produced) AS units, sum(units_defective) AS defects FROM {FQ}.gold_daily_kpi GROUP BY 1 ORDER BY 1"
        ),
        "copq90": q(
            f"SELECT sum(copq_sek) AS copq FROM {FQ}.gold_batch_quality "
            f"WHERE prod_date > date_sub((SELECT max(prod_date) FROM {FQ}.gold_batch_quality), 90)"
        ),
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
        tile(sek(cards.excess_copq_sek_90d.sum()), "excess COPQ from recurring issues, 90 days", True),
        unsafe_allow_html=True,
    )
    cols[1].markdown(
        tile(sek(float(d["copq90"].copq.iloc[0])), "total cost of poor quality, 90 days"), unsafe_allow_html=True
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
    show = cards[
        ["issue_id", "title", "lift", "excess_copq_sek_90d", "projected_copq_sek_next_30d", "linked_ticket_count"]
    ].copy()
    show["excess_copq_sek_90d"] = show.excess_copq_sek_90d.map(lambda x: sek(x).removeprefix("SEK "))
    show["projected_copq_sek_next_30d"] = show.projected_copq_sek_next_30d.map(
        lambda x: "0 · contained" if x == 0 else sek(x).removeprefix("SEK ")
    )
    st.dataframe(
        show.rename(
            columns={
                "issue_id": "Issue",
                "title": "Finding",
                "lift": "Lift x",
                "excess_copq_sek_90d": "Excess COPQ 90d (SEK)",
                "projected_copq_sek_next_30d": "Next 30d (SEK)",
                "linked_ticket_count": "Complaints",
            }
        ),
        hide_index=True,
        use_container_width=True,
        column_config={
            "Finding": st.column_config.TextColumn(width="large"),
            "Lift x": st.column_config.NumberColumn(format="%.1f"),
        },
    )

    left, right = st.columns([3, 2])
    with left:
        eyebrow("Weekly cost of poor quality")
        st.altair_chart(
            alt.Chart(d["kpi"][d["kpi"].days == 7])
            .mark_bar(color=BLUE)
            .encode(x=alt.X("week:T", title=None), y=alt.Y("copq_sek:Q", title="SEK")),
            use_container_width=True,
        )
        st.caption("Full weeks only; the partial first and last weeks are left out.")
    with right:
        eyebrow("Machine early warning")
        today["drift"] = today.vib_drift_z.map(lambda z: f">{Z_CAP:.0f}σ" if z >= Z_CAP else f"{z:.1f}σ")
        today["driver"] = today.top_drivers.map(lambda s: json.loads(s)[0]["feature"])
        today["context"] = today.apply(linked_issue, axis=1, cards=cards)
        order = {"high": 0, "watch": 1, "low": 2}
        today = today.sort_values("risk_band", key=lambda s: s.map(order))
        st.dataframe(
            today[["machine_id", "line_id", "risk_band", "predicted_defect_rate", "drift", "driver", "context"]].rename(
                columns={
                    "machine_id": "Machine",
                    "line_id": "Line",
                    "risk_band": "Risk",
                    "predicted_defect_rate": "Pred. defect rate",
                    "drift": "Vibration drift",
                    "driver": "Top driver",
                    "context": "Linked issue",
                }
            ),
            hide_index=True,
            use_container_width=True,
            column_config={"Pred. defect rate": st.column_config.NumberColumn(format="%.3f")},
        )
        st.caption(
            "Risk = model prediction (next-day defect rate) or vibration drift vs the machine's own 30-day baseline."
        )
        pick = st.selectbox("Risk trend for machine", today.machine_id, index=0)
        trend = risk[risk.machine_id == pick].melt("risk_date", ["predicted_defect_rate", "actual_defect_rate"])
        st.altair_chart(
            alt.Chart(trend)
            .mark_line()
            .encode(
                x=alt.X("risk_date:T", title=None),
                y=alt.Y("value:Q", title="defect rate", axis=alt.Axis(format="%")),
                color=alt.Color(
                    "variable:N",
                    scale=alt.Scale(range=[BLUE, "#9AA3B5"]),
                    legend=alt.Legend(orient="bottom", title=None),
                ),
            ),
            use_container_width=True,
        )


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
        lift["excess_copq_sek"] = lift.excess_copq_sek.map(lambda x: sek(x).removeprefix("SEK "))
        # p-values from huge-n binomial tests underflow to 0; show a floor instead of "0.0e+0".
        lift["p_value"] = lift.p_value.map(lambda p: "< 1e-16" if p < 1e-16 else f"{p:.1e}")
        st.dataframe(
            lift,
            hide_index=True,
            use_container_width=True,
            column_config={
                "factor_value": "value",
                "lift": st.column_config.NumberColumn("lift x", format="%.1f"),
                "excess_copq_sek": "excess COPQ (SEK)",
                "p_value": "p-value",
                "weeks_present": "weeks",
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
            st.markdown(f"**{p.action_type}** · status `{p.status}`")
            by = p.get("drafted_by")
            if isinstance(by, str) and by != "rules":
                st.caption(f"8D draft written by {by.removeprefix('system.ai.')} (ai_query) from the evidence above.")
            st.markdown(p.draft_text)
            if p.status == "proposed":
                a, r = st.columns(2)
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
    for m in st.session_state.msgs:
        with st.chat_message(m["role"]):
            st.write(m["text"])
            if m.get("df") is not None:
                st.dataframe(m["df"], hide_index=True, use_container_width=True)
    if prompt := st.chat_input("e.g. Which machines are at risk? What costs us most?"):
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
    t1, t2, t3 = st.tabs(["Plant risk", "Issue RCA", "Ask"])
    with t1:
        plant_view(d)
    with t2:
        rca_view(d, user)
    with t3:
        chat()
    st.markdown(
        '<div class="footer">Prototype on synthetic data with planted storylines. Not validated on real plant data. '
        "Actions are proposals only; nothing executes without human approval.</div>",
        unsafe_allow_html=True,
    )


main()
