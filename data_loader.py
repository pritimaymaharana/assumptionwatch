"""Load and validate the synthetic workbook. Never raises on bad input: errors are returned."""
from __future__ import annotations
from dataclasses import dataclass, field
import numpy as np
import pandas as pd
from aggregation import DEFS, aggregate_study

REQUIRED = {
    "Study_Assumptions": ["assumption_id", "assumption_name", "planned_value", "tolerance_lower", "tolerance_upper",
                          "breach_direction", "primary_owner", "autonomy_tier"],
    "Scenario_Catalog": ["scenario_id", "scenario_name", "ground_truth_class", "injected_drift_week"],
    "Site_Week_Metrics": ["scenario_id", "study_week", "site_id", "active_participants", "new_enrollments", "dropouts",
                          "expected_visits", "completed_visits", "participant_weeks_at_risk", "new_events",
                          "expected_data_fields", "missing_data_fields"],
    "Impact_Mapping": ["assumption_id", "impacted_owner", "potential_impact"],
    "Recommendations": ["assumption_id", "recommended_action", "evidence_reference"],
    "Detection_Config": ["config_key", "config_value"],
}
DEFAULT_CONFIG = {"minimum_reporting_sites": 10, "minimum_study_week": 4, "consecutive_breach_weeks": 2,
                  "event_rate_autonomy_tier": 4}
COUNT_COLS = ["active_participants", "new_enrollments", "dropouts", "expected_visits", "completed_visits",
              "participant_weeks_at_risk", "new_events", "expected_data_fields", "missing_data_fields"]
RATE_CHECK = {"ENROLLMENT": "enrollment_per_site_week", "DROPOUT": "dropout_rate", "VISIT_COMPLIANCE": "visit_compliance",
              "EVENT_RATE": "event_rate", "MISSING_DATA": "missing_data_rate"}


@dataclass
class Bundle:
    assumptions: pd.DataFrame = field(default_factory=pd.DataFrame)
    scenarios: pd.DataFrame = field(default_factory=pd.DataFrame)
    site: pd.DataFrame = field(default_factory=pd.DataFrame)
    study: pd.DataFrame = field(default_factory=pd.DataFrame)
    impact: pd.DataFrame = field(default_factory=pd.DataFrame)
    recs: pd.DataFrame = field(default_factory=pd.DataFrame)
    truth: pd.DataFrame | None = None
    config: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    reconciliation: str = ""


def _clean(df, cols):
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    df = df.dropna(how="all")
    for c in df.columns:
        if df[c].dtype == object:
            df[c] = df[c].astype(str).str.strip().replace({"nan": np.nan, "None": np.nan, "": np.nan})
    return df


def load_workbook(source) -> Bundle:
    b = Bundle()
    try:
        sheets = pd.read_excel(source, sheet_name=None, engine="openpyxl")
    except FileNotFoundError:
        b.errors.append("Workbook not found.")
        return b
    except Exception as e:  # corrupt file, wrong format, permission
        b.errors.append(f"Could not read the workbook ({type(e).__name__}). Use the provided .xlsx file.")
        return b
    for name, cols in REQUIRED.items():
        if name not in sheets:
            b.errors.append(f"Missing sheet: {name}")
            continue
        df = _clean(sheets[name], cols)
        miss = [c for c in cols if c not in df.columns]
        if miss:
            b.errors.append(f"{name}: missing columns {miss}")
        sheets[name] = df
    if b.errors:
        return b

    a = sheets["Study_Assumptions"].copy()
    for c in ["planned_value", "tolerance_lower", "tolerance_upper", "autonomy_tier"]:
        a[c] = pd.to_numeric(a[c], errors="coerce")
    a["breach_direction"] = a.breach_direction.str.upper()
    if a.assumption_id.duplicated().any():
        b.errors.append("Study_Assumptions: duplicate assumption_id")
    missing_ids = set(DEFS) - set(a.assumption_id)
    unknown_ids = set(a.assumption_id) - set(DEFS)
    if missing_ids:
        b.errors.append(f"Study_Assumptions: missing {sorted(missing_ids)}")
    if unknown_ids:
        b.errors.append(f"Study_Assumptions: unsupported ids {sorted(unknown_ids)}")
    if a[["planned_value", "tolerance_lower", "tolerance_upper", "autonomy_tier"]].isna().any().any():
        b.errors.append("Study_Assumptions: missing or non-numeric values")
    else:
        if not ((a.tolerance_lower <= a.planned_value) & (a.planned_value <= a.tolerance_upper)).all():
            b.errors.append("Study_Assumptions: need tolerance_lower <= planned_value <= tolerance_upper")
        if not a.breach_direction.isin(["LOW", "HIGH", "TWO_SIDED"]).all():
            b.errors.append("Study_Assumptions: breach_direction must be LOW, HIGH or TWO_SIDED")
        if not a.autonomy_tier.isin([1, 2, 3, 4]).all():
            b.errors.append("Study_Assumptions: autonomy_tier must be 1-4")

    sc = sheets["Scenario_Catalog"].dropna(subset=["scenario_id"]).copy()
    sc["injected_drift_week"] = pd.to_numeric(sc.injected_drift_week, errors="coerce")
    if sc.empty:
        b.errors.append("Scenario_Catalog is empty")

    s = sheets["Site_Week_Metrics"].dropna(subset=["scenario_id", "site_id"]).copy()
    s["study_week"] = pd.to_numeric(s.study_week, errors="coerce")
    for c in COUNT_COLS:
        s[c] = pd.to_numeric(s[c], errors="coerce")
    bad = s[["study_week"] + COUNT_COLS].isna().any(axis=1).sum()
    if bad:
        b.errors.append(f"Site_Week_Metrics: {bad} rows with missing or non-numeric values")
    if s.empty:
        b.errors.append("Site_Week_Metrics is empty")
    if b.errors:
        return b
    if (s[COUNT_COLS] < 0).any().any():
        b.errors.append("Site_Week_Metrics: negative counts")
    if (s.completed_visits > s.expected_visits).any():
        b.errors.append("Site_Week_Metrics: completed_visits exceeds expected_visits")
    if (s.missing_data_fields > s.expected_data_fields).any():
        b.errors.append("Site_Week_Metrics: missing_data_fields exceeds expected_data_fields")
    if s.duplicated(["scenario_id", "study_week", "site_id"]).any():
        b.errors.append("Site_Week_Metrics: duplicate scenario/week/site rows")
    if set(s.scenario_id) - set(sc.scenario_id):
        b.errors.append("Site_Week_Metrics: scenario_id not in Scenario_Catalog")
    s["study_week"] = s.study_week.astype(int)
    for scn, g in s.groupby("scenario_id"):
        wk = sorted(g.study_week.unique())
        if wk != list(range(1, len(wk) + 1)):
            b.errors.append(f"{scn}: study weeks must be contiguous from 1")
    cfg = dict(DEFAULT_CONFIG)
    for k, v in zip(sheets["Detection_Config"].config_key, sheets["Detection_Config"].config_value):
        v = pd.to_numeric(v, errors="coerce")
        if pd.notna(k) and pd.notna(v):
            cfg[str(k).strip()] = int(v)
    for k in DEFAULT_CONFIG:
        if k not in set(sheets["Detection_Config"].config_key.astype(str)):
            b.warnings.append(f"Detection_Config: '{k}' missing, default {DEFAULT_CONFIG[k]} used")
    if cfg["consecutive_breach_weeks"] < 1 or cfg["minimum_study_week"] < 1 or cfg["minimum_reporting_sites"] < 1:
        b.errors.append("Detection_Config: values must be >= 1")
    if b.errors:
        return b

    if cfg["event_rate_autonomy_tier"] in (1, 2, 4):
        a.loc[a.assumption_id == "EVENT_RATE", "autonomy_tier"] = cfg["event_rate_autonomy_tier"]
    if (a.autonomy_tier == 3).any():
        a.loc[a.autonomy_tier == 3, "autonomy_tier"] = 2
        b.warnings.append("Tier 3 is disabled in this prototype; those assumptions are treated as Tier 2.")
    a["autonomy_tier"] = a.autonomy_tier.astype(int)

    b.assumptions, b.scenarios, b.site, b.config = a.reset_index(drop=True), sc.reset_index(drop=True), s, cfg
    b.impact, b.recs = sheets["Impact_Mapping"], sheets["Recommendations"]
    b.study = aggregate_study(s)
    gt = sheets.get("Ground_Truth")
    if gt is not None and {"scenario_id", "assumption_id", "study_week", "ground_truth_drift"} <= set(gt.columns):
        b.truth = gt
    # reconcile against the workbook's own Study_Week_Metrics (if provided)
    sw = sheets.get("Study_Week_Metrics")
    if sw is not None and "scenario_id" in sw.columns:
        m = b.study.merge(sw, on=["scenario_id", "study_week"], suffixes=("", "_x"))
        worst = 0.0
        from aggregation import series_for
        for aid, col in RATE_CHECK.items():
            if col in m.columns:
                mine = pd.concat([series_for(b.study, sid, aid)[["week", "value"]].assign(scenario_id=sid)
                                  for sid in b.study.scenario_id.unique()])
                j = m[["scenario_id", "study_week", col]].merge(mine, left_on=["scenario_id", "study_week"],
                                                                right_on=["scenario_id", "week"])
                worst = max(worst, float((j[col] - j.value).abs().max()))
        b.reconciliation = f"Recomputed study-level rates vs Study_Week_Metrics: max absolute difference {worst:.2e}"
        if worst > 1e-9:
            b.warnings.append(b.reconciliation)
    return b
