"""Governance policy and tamper-evident audit log (hash chain, append-only CSV)."""
from __future__ import annotations
import hashlib, json, os, re, tempfile
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd

COLS = ["audit_id", "timestamp_utc", "alert_id", "scenario_id", "study_week", "assumption_id", "actor_role",
        "decision", "comment", "rule_version", "prev_hash", "hash"]
HASHED = COLS[:-2]
ROLES = ["ClinOps", "RBQM", "Biostat", "CDM", "Viewer"]
TIER_LABELS = {1: "Tier 1: display and explain only", 2: "Tier 2: recommendation, owner decides",
               4: "Tier 4: specialist notification only"}


def permitted_decisions(tier: int) -> list[str]:
    """Tier 4 exposes ONLY specialist notification. No automatic approval or action exists at any tier."""
    return {2: ["Approve", "Reject", "Defer"], 4: ["Notify specialist"]}.get(int(tier), [])


def _digest(rec: dict, prev: str) -> str:
    return hashlib.sha256((json.dumps({k: rec[k] for k in HASHED}, sort_keys=True) + prev).encode()).hexdigest()


def read_audit(path) -> pd.DataFrame:
    p = Path(path)
    if not p.exists() or p.stat().st_size == 0:
        return pd.DataFrame(columns=COLS)
    try:
        df = pd.read_csv(p, dtype=str, keep_default_na=False)
    except Exception:
        return pd.DataFrame(columns=COLS)
    return df if list(df.columns) == COLS else pd.DataFrame(columns=COLS)


def verify_audit(path) -> tuple[bool, str]:
    p = Path(path)
    if p.exists() and p.stat().st_size and read_audit(p).empty:
        return False, "Audit file is unreadable or has unexpected columns."
    prev = "GENESIS"
    for i, r in enumerate(read_audit(p).to_dict("records"), 1):
        if r["prev_hash"] != prev or r["hash"] != _digest(r, prev):
            return False, f"Chain broken at row {i}."
        prev = r["hash"]
    return True, "Chain intact."


def _safe(text: str) -> str:
    t = re.sub(r"\s+", " ", (text or "")).strip()[:500]
    return "'" + t if t and t[0] in "=+-@" else t   # blocks spreadsheet formula injection


def append_audit(path, alert: dict, role: str, decision: str, comment: str = "") -> dict:
    """Validates permission, tier policy and comment rules, then appends. Raises ValueError otherwise."""
    if role == "Viewer" or role != alert["primary_owner"]:
        raise ValueError(f"Only the primary owner ({alert['primary_owner']}) can record a decision.")
    if decision not in permitted_decisions(alert["tier"]):
        raise ValueError(f"Tier {alert['tier']} permits only: {', '.join(permitted_decisions(alert['tier']))}.")
    comment = _safe(comment)
    if decision in ("Reject", "Defer") and len(comment) < 5:
        raise ValueError(f"A comment (min 5 characters) is required to {decision.lower()}.")
    ok, msg = verify_audit(path)
    if not ok:
        raise ValueError(f"Audit log integrity check failed ({msg}) Decision NOT recorded.")
    old = read_audit(path)
    prev = old.hash.iloc[-1] if len(old) else "GENESIS"
    rec = dict(audit_id=f"AUD{len(old) + 1:04d}", timestamp_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
               alert_id=alert["alert_id"], scenario_id=alert["scenario_id"], study_week=str(alert["study_week"]),
               assumption_id=alert["assumption_id"], actor_role=role, decision=decision, comment=comment,
               rule_version=alert["rule_version"], prev_hash=prev)
    rec["hash"] = _digest(rec, prev)
    new = pd.concat([old, pd.DataFrame([rec])], ignore_index=True)[COLS]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=Path(path).parent, suffix=".tmp")
    os.close(fd)
    new.to_csv(tmp, index=False)
    os.replace(tmp, path)   # atomic: never leaves a half-written log
    return rec


def archive_audit(path) -> str:
    p = Path(path)
    if not p.exists():
        return ""
    dest = p.with_name(f"{p.stem}_archived_{datetime.now().strftime('%Y%m%d_%H%M%S')}{p.suffix}")
    p.rename(dest)
    return dest.name
