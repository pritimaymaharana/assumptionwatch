"""Rule-based sustained-breach detector. Causal: week t uses only data up to week t."""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
import pandas as pd
from aggregation import series_for

APPROACH_FRACTION = 0.8  # amber when 80% of the way from plan to a limit


@dataclass(frozen=True)
class Rule:
    consecutive: int = 2
    min_week: int = 4
    min_sites: int = 10
    window: int = 1

    @property
    def version(self) -> str:
        return f"v1 w{self.window} n{self.consecutive} wk{self.min_week} s{self.min_sites}"


def is_breach(v, lo, hi, direction) -> bool:
    """Strict: a value exactly AT a limit is within tolerance."""
    if v is None or pd.isna(v):
        return False
    if direction == "LOW":
        return v < lo
    if direction == "HIGH":
        return v > hi
    return v < lo or v > hi


def is_approaching(v, planned, lo, hi, direction) -> bool:
    if v is None or pd.isna(v):
        return False
    low_edge, high_edge = planned - APPROACH_FRACTION * (planned - lo), planned + APPROACH_FRACTION * (hi - planned)
    if direction == "LOW":
        return v < low_edge
    if direction == "HIGH":
        return v > high_edge
    return v < low_edge or v > high_edge


def run_detector(s: pd.DataFrame, a, rule: Rule) -> pd.DataFrame:
    """Weekly status. Not-evaluable weeks pause the streak (they are never treated as in-band)."""
    rows, streak, start = [], 0, None
    for r in s.itertuples():
        ok = (r.week >= rule.min_week and r.reporting_sites >= rule.min_sites and r.den_current > 0
              and pd.notna(r.value))
        fired, status, breach, appr = False, "Not evaluable", False, False
        if ok:
            breach = is_breach(r.value, a.tolerance_lower, a.tolerance_upper, a.breach_direction)
            if breach:
                streak += 1
                start = r.week if streak == 1 else start
                fired = streak == rule.consecutive
                status = "Alert: sustained breach" if streak >= rule.consecutive else f"Breach ({streak} of {rule.consecutive})"
            else:
                streak, start = 0, None
                appr = is_approaching(r.value, a.planned_value, a.tolerance_lower, a.tolerance_upper, a.breach_direction)
                status = "Approaching limit" if appr else "Within tolerance"
        rows.append(dict(week=r.week, value=r.value, evaluable=ok, breach=breach, approaching=appr, streak=streak,
                         first_breach_week=start if streak else None, alert_fired=fired, status=status))
    return pd.DataFrame(rows)


def monitor_scenario(bundle, scenario: str, rule: Rule):
    """Returns (runs {assumption_id: weekly status df}, alerts df of alert episodes)."""
    runs, alerts = {}, []
    for a in bundle.assumptions.itertuples():
        s = series_for(bundle.study, scenario, a.assumption_id, rule.window)
        run = run_detector(s, a, rule)
        runs[a.assumption_id] = run
        rec = bundle.recs[bundle.recs.assumption_id == a.assumption_id]
        imp = bundle.impact[bundle.impact.assumption_id == a.assumption_id]
        for r in run[run.alert_fired].itertuples():
            alerts.append(dict(
                alert_id=f"{scenario}-{a.assumption_id}-W{r.week:02d}", scenario_id=scenario, study_week=int(r.week),
                assumption_id=a.assumption_id, assumption=a.assumption_name, observed_value=r.value,
                planned_value=a.planned_value, tolerance_lower=a.tolerance_lower, tolerance_upper=a.tolerance_upper,
                side="below lower limit" if r.value < a.tolerance_lower else "above upper limit",
                deviation_pct=100 * (r.value - a.planned_value) / a.planned_value,
                first_breach_week=int(r.first_breach_week), primary_owner=a.primary_owner, tier=int(a.autonomy_tier),
                recommendation=rec.recommended_action.iloc[0] if len(rec) else "Review with the accountable owner.",
                evidence=rec.evidence_reference.iloc[0] if len(rec) else "Review source counts and denominators.",
                impacts=[(i.impacted_owner, i.potential_impact) for i in imp.itertuples()],
                rule_version=rule.version))
    cols = ["alert_id", "scenario_id", "study_week", "assumption_id", "assumption", "observed_value", "planned_value",
            "tolerance_lower", "tolerance_upper", "side", "deviation_pct", "first_breach_week", "primary_owner",
            "tier", "recommendation", "evidence", "impacts", "rule_version"]
    df = pd.DataFrame(alerts, columns=cols).sort_values(["study_week", "assumption_id"]).reset_index(drop=True)
    return runs, df
