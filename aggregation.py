"""Denominator-weighted study-level rates. Never average site percentages."""
import pandas as pd

# assumption_id -> (numerator column, denominator column)
DEFS = {
    "ENROLLMENT": ("new_enrollments", "reporting_sites"),
    "DROPOUT": ("dropouts", "active_participants"),
    "VISIT_COMPLIANCE": ("completed_visits", "expected_visits"),
    "EVENT_RATE": ("new_events", "participant_weeks_at_risk"),
    "MISSING_DATA": ("missing_data_fields", "expected_data_fields"),
}
SUM_COLS = ["active_participants", "new_enrollments", "dropouts", "expected_visits", "completed_visits",
            "participant_weeks_at_risk", "new_events", "expected_data_fields", "missing_data_fields"]


def aggregate_study(site: pd.DataFrame) -> pd.DataFrame:
    """Sum numerators and denominators across sites for each scenario-week."""
    g = site.groupby(["scenario_id", "study_week"], as_index=False).agg(
        reporting_sites=("site_id", "nunique"), **{c: (c, "sum") for c in SUM_COLS})
    return g.sort_values(["scenario_id", "study_week"]).reset_index(drop=True)


def series_for(study: pd.DataFrame, scenario: str, aid: str, window: int = 1) -> pd.DataFrame:
    """Weekly value = trailing-window sum(numerator) / sum(denominator)."""
    d = study[study.scenario_id == scenario].sort_values("study_week").reset_index(drop=True)
    num_c, den_c = DEFS[aid]
    num = d[num_c].rolling(window, min_periods=1).sum()
    den = d[den_c].rolling(window, min_periods=1).sum()
    return pd.DataFrame({"week": d.study_week.astype(int), "value": (num / den.where(den > 0)),
                         "num": num, "den": den, "den_current": d[den_c], "reporting_sites": d.reporting_sites})
