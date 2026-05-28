"""AlphaForge Data Quality — PG-backed quality checks and issue management."""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from datetime import datetime
from typing import Optional
import logging
import uuid

from backend.core.db import query, execute

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/data/quality", tags=["data-quality"])

_SEVERITY_LEVELS = {"low", "medium", "high", "critical"}
_ISSUE_TYPES = {
    "missing_ohlcv", "price_anomaly", "date_gap", "duplicate_record",
    "volume_spike", "stale_data", "suspended_symbol",
}
_CATEGORY_MAP = {
    "missing_ohlcv": "completeness", "duplicate_record": "consistency",
    "price_anomaly": "accuracy", "volume_spike": "accuracy",
    "date_gap": "continuity", "stale_data": "continuity", "suspended_symbol": "continuity",
}
_VALID_STATUSES = {"open", "fixed", "ignored", "in_progress"}


def _make_timestamp() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


def _row_to_issue(r: dict) -> dict:
    import json
    details = r.get("details", "{}")
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except (json.JSONDecodeError, TypeError):
            details = {}
    return {
        "id": str(r["id"]),
        "symbol": r["symbol"],
        "issue_type": r["issue_type"],
        "category": r["category"],
        "severity": r["severity"],
        "description": r["description"],
        "detected_at": str(r["detected_at"]),
        "status": r["status"],
        "details": details,
    }


def _run_quality_checks(symbol: str = "") -> list[dict]:
    """Run real quality checks against PG data and persist new issues."""
    issues = []

    # Determine which symbols to check
    if symbol:
        symbols = query("SELECT DISTINCT symbol FROM daily_bars WHERE symbol = %s", (symbol,))
    else:
        symbols = query("SELECT DISTINCT symbol FROM daily_bars ORDER BY symbol LIMIT 100")

    for s in symbols:
        sym = s["symbol"]

        # 1. Missing OHLCV (null close price)
        rows = query(
            "SELECT date FROM daily_bars WHERE symbol = %s AND close IS NULL ORDER BY date DESC LIMIT 5",
            (sym,),
        )
        for r in rows:
            issues.append({
                "symbol": sym, "issue_type": "missing_ohlcv", "severity": "medium",
                "description": f"Missing close price for {r['date']}",
                "details": {"date": str(r["date"]), "field": "close"},
            })

        # 2. Price anomaly (daily change > 20%)
        rows = query(
            """SELECT date, close, LAG(close) OVER (ORDER BY date) as prev_close
               FROM daily_bars WHERE symbol = %s AND close IS NOT NULL""",
            (sym,),
        )
        for i in range(1, len(rows)):
            curr = rows[i]["close"]
            prev = rows[i].get("prev_close")
            if prev and prev > 0 and abs(curr - prev) / prev > 0.20:
                pct = round(abs(curr - prev) / prev * 100, 1)
                issues.append({
                    "symbol": sym, "issue_type": "price_anomaly", "severity": "critical",
                    "description": f"Daily price change of +{pct}% exceeds 20% threshold",
                    "details": {"date": str(rows[i]["date"]), "pct_change": pct},
                })

        # 3. Stale data (no data in last 5 trading days)
        rows = query("SELECT MAX(date) as last_date FROM daily_bars WHERE symbol = %s", (sym,))
        if rows and rows[0]["last_date"]:
            last = rows[0]["last_date"]
            today = datetime.utcnow().date()
            days = (today - last).days if hasattr(last, '__sub__') else 999
            if days > 30:
                issues.append({
                    "symbol": sym, "issue_type": "stale_data", "severity": "high",
                    "description": f"No data received since {last} ({days}+ days)",
                    "details": {"last_date": str(last), "days_stale": days},
                })

    # Persist new issues (dedup by symbol+issue_type+description)
    for issue in issues:
        existing = query(
            "SELECT id FROM data_quality_issues WHERE symbol = %s AND issue_type = %s AND description = %s AND status = 'open'",
            (issue["symbol"], issue["issue_type"], issue["description"]),
        )
        if not existing:
            import json
            execute(
                """INSERT INTO data_quality_issues (symbol, issue_type, category, severity, description, details)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (
                    issue["symbol"], issue["issue_type"],
                    _CATEGORY_MAP.get(issue["issue_type"], "unknown"),
                    issue["severity"], issue["description"],
                    json.dumps(issue["details"]),
                ),
            )

    return issues


# ── Pydantic models ──────────────────────────────────────────────────────

class QualityIssueResponse(BaseModel):
    id: str
    symbol: str
    issue_type: str
    category: str
    severity: str
    description: str
    detected_at: str
    status: str = "open"
    details: dict = {}


class QualityIssueListResponse(BaseModel):
    issues: list[QualityIssueResponse]
    total: int


class RunCheckRequest(BaseModel):
    symbol: Optional[str] = None
    check_types: list[str] = []


class RunCheckResponse(BaseModel):
    ok: bool
    symbol: str
    issues_found: int
    checked_at: str
    issues: list[QualityIssueResponse]


class HealthScoreResponse(BaseModel):
    overall: float
    categories: dict[str, float]
    total_issues: int
    critical_issues: int
    high_issues: int
    checked_at: str


# ── Endpoints ────────────────────────────────────────────────────────────

@router.get("/issues", response_model=QualityIssueListResponse)
async def list_issues(
    symbol: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    issue_type: Optional[str] = Query(None),
):
    """List quality issues from PostgreSQL."""
    sql = "SELECT * FROM data_quality_issues WHERE 1=1"
    params: list = []
    if symbol:
        sql += " AND symbol = %s"
        params.append(symbol)
    if severity:
        if severity not in _SEVERITY_LEVELS:
            raise HTTPException(status_code=400, detail=f"Invalid severity. Allowed: {sorted(_SEVERITY_LEVELS)}")
        sql += " AND severity = %s"
        params.append(severity)
    if status:
        if status not in _VALID_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid status. Allowed: {sorted(_VALID_STATUSES)}")
        sql += " AND status = %s"
        params.append(status)
    if issue_type:
        if issue_type not in _ISSUE_TYPES:
            raise HTTPException(status_code=400, detail=f"Invalid issue_type. Allowed: {sorted(_ISSUE_TYPES)}")
        sql += " AND issue_type = %s"
        params.append(issue_type)
    sql += " ORDER BY detected_at DESC"
    rows = query(sql, tuple(params))
    return QualityIssueListResponse(
        issues=[QualityIssueResponse(**_row_to_issue(r)) for r in rows],
        total=len(rows),
    )


@router.get("/issues/{issue_id}", response_model=QualityIssueResponse)
async def get_issue(issue_id: str):
    """Get a specific issue."""
    rows = query("SELECT * FROM data_quality_issues WHERE id = %s", (issue_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Issue not found")
    return QualityIssueResponse(**_row_to_issue(rows[0]))


@router.post("/issues/{issue_id}/fix", response_model=QualityIssueResponse)
async def fix_issue(issue_id: str):
    """Mark an issue as fixed."""
    rows = query("SELECT * FROM data_quality_issues WHERE id = %s", (issue_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Issue not found")
    r = rows[0]
    if r["status"] == "fixed":
        raise HTTPException(status_code=400, detail="Issue already fixed")
    if r["status"] == "ignored":
        raise HTTPException(status_code=400, detail="Cannot fix an ignored issue")
    execute(
        "UPDATE data_quality_issues SET status = 'fixed', resolved_at = NOW() WHERE id = %s",
        (issue_id,),
    )
    updated = query("SELECT * FROM data_quality_issues WHERE id = %s", (issue_id,))[0]
    return QualityIssueResponse(**_row_to_issue(updated))


@router.post("/issues/{issue_id}/ignore", response_model=QualityIssueResponse)
async def ignore_issue(issue_id: str):
    """Mark an issue as ignored."""
    rows = query("SELECT * FROM data_quality_issues WHERE id = %s", (issue_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Issue not found")
    execute(
        "UPDATE data_quality_issues SET status = 'ignored', resolved_at = NOW() WHERE id = %s",
        (issue_id,),
    )
    updated = query("SELECT * FROM data_quality_issues WHERE id = %s", (issue_id,))[0]
    return QualityIssueResponse(**_row_to_issue(updated))


@router.post("/run-check", response_model=RunCheckResponse, status_code=200)
async def run_check(payload: RunCheckRequest):
    """Run quality checks against PG data."""
    sym = payload.symbol or ""
    new_issues = _run_quality_checks(sym)

    # Record the check
    if sym:
        open_issues = query("SELECT * FROM data_quality_issues WHERE status = 'open' AND symbol = %s", (sym,))
    else:
        open_issues = query("SELECT * FROM data_quality_issues WHERE status = 'open'")
    execute(
        "INSERT INTO data_quality_checks (symbol, issues_found) VALUES (%s, %s)",
        (sym or "ALL", len(open_issues)),
    )

    return RunCheckResponse(
        ok=True, symbol=sym or "ALL", issues_found=len(new_issues),
        checked_at=_make_timestamp(),
        issues=[QualityIssueResponse(**_row_to_issue(r)) for r in open_issues],
    )


@router.get("/health-score", response_model=HealthScoreResponse)
async def get_health_score():
    """Compute health score from open issues."""
    open_issues = query("SELECT * FROM data_quality_issues WHERE status = 'open'")

    category_counts: dict[str, dict[str, int]] = {}
    for r in open_issues:
        cat = r["category"]
        sev = r["severity"]
        category_counts.setdefault(cat, {"low": 0, "medium": 0, "high": 0, "critical": 0})
        category_counts[cat][sev] += 1

    sev_penalty = {"critical": 15, "high": 8, "medium": 3, "low": 1}
    categories: dict[str, float] = {}
    for cat in {"completeness", "accuracy", "consistency", "continuity"}:
        counts = category_counts.get(cat, {"low": 0, "medium": 0, "high": 0, "critical": 0})
        penalty = sum(counts[s] * sev_penalty[s] for s in counts)
        categories[cat] = round(max(0, 100 - penalty), 1)

    total_penalty = sum(sev_penalty[r["severity"]] for r in open_issues)
    critical_count = sum(1 for r in open_issues if r["severity"] == "critical")
    high_count = sum(1 for r in open_issues if r["severity"] == "high")

    return HealthScoreResponse(
        overall=round(max(0, 100 - total_penalty), 1),
        categories=categories, total_issues=len(open_issues),
        critical_issues=critical_count, high_issues=high_count,
        checked_at=_make_timestamp(),
    )


@router.get("/checks")
async def list_checks(symbol: Optional[str] = None):
    """List quality check history."""
    if symbol:
        rows = query("SELECT * FROM data_quality_checks WHERE symbol = %s ORDER BY checked_at DESC", (symbol,))
    else:
        rows = query("SELECT * FROM data_quality_checks ORDER BY checked_at DESC")
    return [{
        "id": str(r["id"]), "symbol": r["symbol"],
        "issues_found": r["issues_found"], "checked_at": str(r["checked_at"]),
    } for r in rows]
