"""AssumptionWatch dashboard.  Run:  streamlit run app.py     SYNTHETIC DATA ONLY."""
from __future__ import annotations
import html
import io
from pathlib import Path
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import audit as au
import data_loader as dl
from detector import Rule, monitor_scenario, is_breach
from aggregation import series_for
from evaluation import evaluate_all, truth_starts

BASE = Path(__file__).resolve().parent
DEFAULT_XLSX = BASE / "data" / "EPAM_SCDM_Synthetic_Data.xlsx"
AUDIT_PATH = BASE / "outputs" / "audit_log.csv"
NAVY, GREEN, AMBER, RED, GREY = "#14213D", "#1B7F5C", "#B7791F", "#B42318", "#667085"
STATUS_STYLE = {"Within tolerance": (GREEN, "●"), "Approaching limit": (AMBER, "▲"), "Not evaluable": (GREY, "○"),
                "Alert: sustained breach": (RED, "■")}
FMT = {"ENROLLMENT": (1, 3, "per site-week"), "DROPOUT": (100, 3, "% per week"), "VISIT_COMPLIANCE": (100, 1, "%"),
       "EVENT_RATE": (100, 3, "% per participant-week"), "MISSING_DATA": (100, 1, "%")}

st.set_page_config(page_title="AssumptionWatch", page_icon="📡", layout="wide")
st.markdown(f"""<style>
.block-container{{padding-top:1.4rem;max-width:1250px}}
h1,h2,h3{{color:{NAVY}}}
.aw-banner{{background:#FFF8E6;border:1px solid #F0D58A;color:#6B4E00;padding:.45rem .8rem;border-radius:6px;font-size:.85rem}}
.aw-card{{border:1px solid #E4E7EC;border-radius:8px;padding:.7rem .8rem;background:#fff;height:100%}}
.aw-card .t{{font-size:.78rem;color:{GREY};text-transform:uppercase;letter-spacing:.04em}}
.aw-card .v{{font-size:1.5rem;font-weight:600;color:{NAVY};margin:.1rem 0}}
.aw-card .s{{font-size:.78rem;color:{GREY}}}
.aw-badge{{display:inline-block;font-size:.78rem;font-weight:600;padding:.1rem .5rem;border-radius:999px;margin-top:.3rem}}
</style>""", unsafe_allow_html=True)


def fmt(aid, v, unit=True):
    if v is None or pd.isna(v):
        return "n/a"
    k, d, u = FMT[aid]
    return f"{v * k:.{d}f}" + (f" {u}" if unit else "")


@st.cache_data(show_spinner="Loading workbook…")
def load_cached(data: bytes | None, path: str, mtime: float):
    return dl.load_workbook(io.BytesIO(data) if data else path)


@st.cache_data(show_spinner=False)
def monitor_cached(_b, key, scenario, rule):
    return monitor_scenario(_b, scenario, rule)


@st.cache_data(show_spinner=False)
def evaluate_cached(_b, key, rule):
    return evaluate_all(_b, rule)


# ------------------------------------------------------------------ header + data
st.title("AssumptionWatch")
st.caption("Protocol assumption drift radar: planned vs observed, explained signals, accountable human decisions")
st.markdown('<div class="aw-banner"><b>Synthetic data only.</b> Educational prototype. Not a validated clinical-trial '
            'system and not a source of clinical decisions.</div>', unsafe_allow_html=True)
sb = st.sidebar
sb.header("Controls")
up = sb.file_uploader("Workbook (optional)", type=["xlsx"], help="Leave empty to use data/EPAM_SCDM_Synthetic_Data.xlsx")
path = str(DEFAULT_XLSX)
if up is None and not DEFAULT_XLSX.exists():
    st.error(f"Workbook not found at {DEFAULT_XLSX}. Place it in the data folder or upload it in the sidebar.")
    st.stop()
bundle = load_cached(up.getvalue() if up else None, path, DEFAULT_XLSX.stat().st_mtime if DEFAULT_XLSX.exists() else 0)
if bundle.errors:
    st.error("The workbook failed validation:")
    for e in bundle.errors:
        st.write(f"• {e}")
    st.stop()
data_key = f"{up.name if up else DEFAULT_XLSX.name}:{len(bundle.site)}"

scen = bundle.scenarios.set_index("scenario_id").scenario_name.to_dict()
scenario = sb.selectbox("Scenario", list(scen), format_func=lambda s: f"{s}: {scen[s]}")
max_wk = int(bundle.study[bundle.study.scenario_id == scenario].study_week.max())
week = sb.slider("Study week (replay)", 1, max_wk, min(30, max_wk), key=f"week_{scenario}")
role = sb.selectbox("Your role", au.ROLES, help="Only the primary owner of an alert can record a decision.")

cfg = bundle.config
DEFAULTS = dict(window=1, consec=cfg["consecutive_breach_weeks"], minwk=cfg["minimum_study_week"],
                minsite=cfg["minimum_reporting_sites"])


def reset_settings():
    for k, v in DEFAULTS.items():
        st.session_state[f"set_{k}"] = v


for k, v in DEFAULTS.items():
    st.session_state.setdefault(f"set_{k}", v)
with sb.expander("Detector settings", expanded=False):
    max_sites = int(bundle.study.reporting_sites.max())
    window = st.slider("Smoothing window (weeks)", 1, 8, key="set_window", help="1 = raw weekly value (workbook rule)")
    consec = st.slider("Consecutive breach weeks", 1, 6, key="set_consec")
    minwk = st.slider("Minimum study week", 1, 12, key="set_minwk")
    minsite = st.slider("Minimum reporting sites", 1, max(max_sites, 1), key="set_minsite")
    st.button("Reset to workbook defaults", on_click=reset_settings)
rule = Rule(consecutive=consec, min_week=minwk, min_sites=minsite, window=window)
runs, alerts_all = monitor_cached(bundle, data_key, scenario, rule)
alerts = alerts_all[alerts_all.study_week <= week].reset_index(drop=True)
flash = st.session_state.pop("flash", None)
if flash:
    st.success(flash)

tab_mon, tab_alert, tab_eval, tab_data = st.tabs(["Monitor", "Alerts and decisions", "Evaluation", "Data and audit"])

# ------------------------------------------------------------------ monitor
with tab_mon:
    st.subheader(f"Radar: week {week}")
    cols = st.columns(5)
    for col, a in zip(cols, bundle.assumptions.itertuples()):
        r = runs[a.assumption_id].query("week == @week").iloc[0]
        colr, sym = STATUS_STYLE.get(r.status, (AMBER, "▲"))
        if r.status.startswith("Breach"):
            colr, sym = AMBER, "▲"
        col.markdown(
            f'<div class="aw-card"><div class="t">{html.escape(a.assumption_name)}</div>'
            f'<div class="v">{fmt(a.assumption_id, r.value, unit=False)}</div>'
            f'<div class="s">Plan {fmt(a.assumption_id, a.planned_value, unit=False)} · '
            f'Band {fmt(a.assumption_id, a.tolerance_lower, False)} to {fmt(a.assumption_id, a.tolerance_upper, False)}'
            f'<br>{FMT[a.assumption_id][2]} · Owner: {html.escape(a.primary_owner)}</div>'
            f'<span class="aw-badge" style="background:{colr}1A;color:{colr}">{sym} {html.escape(r.status)}</span></div>',
            unsafe_allow_html=True)
    st.caption("● Within tolerance  ▲ Approaching a limit or first breach  ■ Sustained-breach alert  ○ Not evaluable "
               "(minimum-data rule). Status is always shown as text and numbers, not colour alone.")

    st.subheader("Trend")
    c1, c2 = st.columns([3, 1])
    names = bundle.assumptions.set_index("assumption_id").assumption_name.to_dict()
    pick = c1.selectbox("Assumption", list(names), format_func=names.get, label_visibility="collapsed")
    show_truth = c2.checkbox("Show injected-drift week", False, help="Evaluation view only; ground truth is never used by the detector.")
    a = bundle.assumptions.set_index("assumption_id").loc[pick]
    k = FMT[pick][0]
    run = runs[pick][runs[pick].week <= week]
    fig = go.Figure()
    fig.add_hrect(y0=a.tolerance_lower * k, y1=a.tolerance_upper * k, fillcolor=GREEN, opacity=0.08, line_width=0)
    fig.add_hline(y=a.planned_value * k, line_dash="dash", line_color=GREY, annotation_text="Plan")
    for lim, nm in ((a.tolerance_lower, "Lower limit"), (a.tolerance_upper, "Upper limit")):
        fig.add_hline(y=lim * k, line_dash="dot", line_color=AMBER, line_width=1, annotation_text=nm,
                      annotation_position="top left")
    fig.add_trace(go.Scatter(x=run.week, y=run.value * k, mode="lines+markers", name="Observed",
                             line=dict(color=NAVY, width=2), marker=dict(size=4),
                             hovertemplate="Week %{x}<br>%{y:.3f}<extra></extra>"))
    br = run[run.breach]
    fig.add_trace(go.Scatter(x=br.week, y=br.value * k, mode="markers", name="Weekly breach",
                             marker=dict(color=AMBER, size=8, symbol="triangle-up")))
    al = alerts[alerts.assumption_id == pick]
    fig.add_trace(go.Scatter(x=al.study_week, y=al.observed_value * k, mode="markers", name="Alert",
                             marker=dict(color=RED, size=11, symbol="square")))
    ts = truth_starts(bundle).get((scenario, pick))
    if show_truth and ts:
        fig.add_vline(x=ts, line_dash="dash", line_color=GREEN, annotation_text=f"Injected drift W{ts}")
    fig.update_layout(height=360, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="white", legend=dict(orientation="h", y=1.12),
                      xaxis=dict(title="Study week", range=[0.5, max_wk + 0.5], gridcolor="#EEF0F3"),
                      yaxis=dict(title=FMT[pick][2], gridcolor="#EEF0F3"))
    st.plotly_chart(fig)
    st.caption(f"Rule {rule.version}. A breach is a value strictly outside the band; a value exactly at a limit is in band. "
               "Weeks that fail the minimum-data rule are not evaluated and do not reset a breach streak.")

# ------------------------------------------------------------------ alerts
with tab_alert:
    st.subheader(f"Alerts up to week {week}")
    hist = au.read_audit(AUDIT_PATH)
    if alerts.empty:
        st.info("No sustained-breach alerts yet. Move the study-week slider forward.")
    else:
        latest = hist.drop_duplicates("alert_id", keep="last").set_index("alert_id").decision.to_dict() if len(hist) else {}
        tbl = pd.DataFrame({"Alert": alerts.alert_id, "Week": alerts.study_week, "Assumption": alerts.assumption,
                            "Observed": [fmt(r.assumption_id, r.observed_value) for r in alerts.itertuples()],
                            "vs plan": alerts.deviation_pct.map(lambda x: f"{x:+.1f}%"), "Owner": alerts.primary_owner,
                            "Tier": alerts.tier, "Decision": alerts.alert_id.map(lambda i: latest.get(i, "Pending"))})
        st.dataframe(tbl.iloc[::-1], hide_index=True, height=min(300, 38 + 35 * len(tbl)))
        sel = st.selectbox("Open alert", alerts.alert_id.tolist()[::-1], key=f"sel_{scenario}")
        al = alerts[alerts.alert_id == sel].iloc[0].to_dict()
        left, right = st.columns([3, 2])
        with left:
            dur = al["study_week"] - al["first_breach_week"] + 1
            st.markdown(f"#### {al['assumption']} · week {al['study_week']}")
            st.write(f"Observed **{fmt(al['assumption_id'], al['observed_value'])}** against a plan of "
                     f"{fmt(al['assumption_id'], al['planned_value'])} ({al['deviation_pct']:+.1f}%). It is {al['side']} "
                     f"({fmt(al['assumption_id'], al['tolerance_lower'], False)} to {fmt(al['assumption_id'], al['tolerance_upper'], False)}). "
                     f"Breach began in week {al['first_breach_week']} and has lasted {dur} week(s).")
            st.markdown("**Potential impact**")
            for o, t in al["impacts"]:
                st.write(f"- {o}: {t}")
            st.markdown(f"**Recommendation:** {al['recommendation']}")
            st.caption(f"Evidence to check: {al['evidence']}")
        with right:
            st.markdown(f"**Governance**  \n{au.TIER_LABELS.get(al['tier'], 'Tier ' + str(al['tier']))}  \n"
                        f"Primary owner: **{al['primary_owner']}**")
            options = au.permitted_decisions(al["tier"])
            can_act = role == al["primary_owner"]
            if al["tier"] == 4:
                st.info("Specialist notification only. No approval or automated action is available for this alert.")
            if not can_act:
                st.warning(f"Your role is {role}. Switch to {al['primary_owner']} to record a decision.")
            with st.form(f"form_{sel}", clear_on_submit=True):
                choice = st.radio("Decision", options, horizontal=True, disabled=not can_act)
                note = st.text_area("Comment", max_chars=500, height=80, disabled=not can_act,
                                    help="Required (min 5 characters) for Reject and Defer.")
                if st.form_submit_button("Record decision", disabled=not can_act, type="primary"):
                    try:
                        rec = au.append_audit(AUDIT_PATH, al, role, choice, note)
                        st.session_state["flash"] = f"Recorded {rec['audit_id']}: {choice} for {sel}. No system action was triggered."
                        st.rerun()
                    except ValueError as e:
                        st.error(str(e))
            mine = hist[hist.alert_id == sel]
            if len(mine):
                st.markdown("**Decision history**")
                st.dataframe(mine[["timestamp_utc", "actor_role", "decision", "comment"]], hide_index=True)

# ------------------------------------------------------------------ evaluation
with tab_eval:
    st.subheader("Evaluation against injected ground truth")
    st.caption("SIMULATED results on synthetic data. Ground truth is used only here, never by the detector.")
    ev, s = evaluate_cached(bundle, data_key, rule)
    m = st.columns(5)
    m[0].metric("Recall", "n/a" if pd.isna(s["recall"]) else f"{s['recall']:.0%}", f"{s['tp']} of {s['drift_events']} drift events")
    m[1].metric("Precision", "n/a" if pd.isna(s["precision"]) else f"{s['precision']:.0%}", f"{s['tp']} TP / {s['tp'] + s['fp']} flagged")
    m[2].metric("False positives", s["fp"], f"{s['fp_pre']} pre-injection, {s['fp_nodrift']} no-drift")
    m[3].metric("Missed (FN)", s["fn"])
    m[4].metric("Median delay", "n/a" if pd.isna(s["median_delay"]) else f"{s['median_delay']:.1f} wk")
    st.caption("Unit: scenario-assumption event (20 events). TP = injected drift followed by a qualifying alert on or after the "
               "injection week. FP = each alert episode before injection or in a no-drift scenario. Precision = TP/(TP+FP), "
               "recall = TP/(TP+FN). Delay = first qualifying alert week minus injection week, TP events only. "
               "Repeat alerts after a TP are not counted again.")
    show = ev.assign(alert_weeks=ev.alert_weeks.map(lambda w: ", ".join(map(str, w)) or "none"),
                     assumption_id=ev.assumption_id.map(names.get))
    st.dataframe(show.rename(columns={"scenario_id": "Scenario", "assumption_id": "Assumption", "ground_truth": "Ground truth",
                                      "alert_weeks": "Alert weeks", "false_positives": "False positives", "detected": "Detected",
                                      "delay": "Delay (wk)", "outcome": "Outcome"}), hide_index=True)

# ------------------------------------------------------------------ data + audit
with tab_data:
    st.subheader("Data checks")
    st.write(f"{len(bundle.site):,} site-week rows · {bundle.site.site_id.nunique()} sites · {len(scen)} scenarios. "
             "Study-level rates are recomputed from site rows by summing numerators and denominators.")
    st.caption(bundle.reconciliation)
    for w in bundle.warnings:
        st.warning(w)
    st.markdown("**Scenario quality review** (weekly values outside tolerance, computed from the loaded workbook)")
    starts, rows = truth_starts(bundle), []
    for sid in scen:
        for a2 in bundle.assumptions.itertuples():
            sr = series_for(bundle.study, sid, a2.assumption_id, 1)
            ok = (sr.week >= cfg["minimum_study_week"]) & (sr.reporting_sites >= cfg["minimum_reporting_sites"])
            br = [is_breach(v, a2.tolerance_lower, a2.tolerance_upper, a2.breach_direction) and o for v, o in zip(sr.value, ok)]
            st0 = starts.get((sid, a2.assumption_id))
            rows.append(dict(Scenario=sid, Assumption=a2.assumption_name, Truth="No drift" if st0 is None else f"Drift W{st0}",
                             **{"Breach weeks before injection / all": f"{sum(b for b, w in zip(br, sr.week) if st0 is None or w < st0)}"}))
    qa = pd.DataFrame(rows)
    nd = qa[(qa.Truth == "No drift") & (qa["Breach weeks before injection / all"] != "0")]
    if len(nd):
        st.warning(f"{len(nd)} no-drift scenario-assumption series contain weekly values outside tolerance, so false alerts are "
                   "expected. Review the generator or tolerance bands before quoting performance.")
    st.dataframe(qa, hide_index=True, height=260)
    st.subheader("Audit log")
    ok, msg = au.verify_audit(AUDIT_PATH)
    (st.success if ok else st.error)(msg)
    hist = au.read_audit(AUDIT_PATH)
    st.dataframe(hist, hide_index=True)
    d1, d2 = st.columns(2)
    d1.download_button("Download audit log (CSV)", hist.to_csv(index=False).encode(), "audit_log.csv", disabled=hist.empty)
    if not ok and d2.button("Archive damaged log and start a new one"):
        st.session_state["flash"] = f"Archived as {au.archive_audit(AUDIT_PATH)}. A new log will start with the next decision."
        st.rerun()
