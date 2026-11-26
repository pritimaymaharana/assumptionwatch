"""Event-level evaluation against injected ground truth (evaluation-only; never feeds the detector)."""
from __future__ import annotations
import numpy as np
import pandas as pd
from detector import Rule, monitor_scenario


def truth_starts(bundle) -> dict:
    """(scenario, assumption) -> injected drift start week, or None if no drift."""
    out = {}
    for sc in bundle.scenarios.itertuples():
        for aid in bundle.assumptions.assumption_id:
            start = None
            if bundle.truth is not None:
                g = bundle.truth[(bundle.truth.scenario_id == sc.scenario_id) & (bundle.truth.assumption_id == aid)
                                 & (pd.to_numeric(bundle.truth.ground_truth_drift, errors="coerce") == 1)]
                start = int(g.study_week.min()) if len(g) else None
            elif str(sc.ground_truth_class).upper() == "DRIFT" and pd.notna(sc.injected_drift_week):
                start = int(sc.injected_drift_week)
            out[(sc.scenario_id, aid)] = start
    return out


def evaluate_all(bundle, rule: Rule):
    """Unit = scenario-assumption event. Pre-injection and no-drift alerts are false positives."""
    starts, rows = truth_starts(bundle), []
    for sc in bundle.scenarios.scenario_id:
        _, alerts = monitor_scenario(bundle, sc, rule)
        for aid in bundle.assumptions.assumption_id:
            weeks = sorted(alerts[alerts.assumption_id == aid].study_week.tolist())
            st = starts[(sc, aid)]
            if st is None:
                rows.append(dict(scenario_id=sc, assumption_id=aid, ground_truth="No drift", alert_weeks=weeks,
                                 false_positives=len(weeks), detected=False, delay=np.nan,
                                 outcome="FP" if weeks else "TN"))
            else:
                pre, post = [w for w in weeks if w < st], [w for w in weeks if w >= st]
                rows.append(dict(scenario_id=sc, assumption_id=aid, ground_truth=f"Drift from W{st}",
                                 alert_weeks=weeks, false_positives=len(pre), detected=bool(post),
                                 delay=(post[0] - st) if post else np.nan, outcome="TP" if post else "FN"))
    ev = pd.DataFrame(rows)
    tp, fn = int(ev.detected.sum()), int((ev.outcome == "FN").sum())
    fp = int(ev.false_positives.sum())
    drift_events = tp + fn
    summary = dict(
        tp=tp, fp=fp, fn=fn, drift_events=drift_events, events=len(ev),
        fp_pre=int(ev[ev.ground_truth != "No drift"].false_positives.sum()),
        fp_nodrift=int(ev[ev.ground_truth == "No drift"].false_positives.sum()),
        precision=tp / (tp + fp) if tp + fp else np.nan, recall=tp / drift_events if drift_events else np.nan,
        median_delay=float(ev.delay.median()) if ev.delay.notna().any() else np.nan)
    return ev, summary
