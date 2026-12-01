"""Mining runs — read-only view over factors pushed by external miners.

Mining itself lives in Qlib / AlphaGPT / AlphaGen; AlphaForge receives their
factors through ``POST /api/factor/batch``. A run is the shared ``batch_id``
those factors carry, so the registry can show what a miner produced, how much
of it has IC, and how good the batch looks without owning the search loop.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from backend.auth_tokens import SCOPE_READ, require_scope
from backend.core.db import query

router = APIRouter()


@router.get("/mining/runs", dependencies=[Depends(require_scope(SCOPE_READ))])
def list_mining_runs(
    market: str = "",
    universe: str = "",
    interval: str = "1d",
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    params: list = [market, market, universe, universe, interval, interval]
    rows = query(
        "WITH base AS ("
        "  SELECT factor_name, "
        "         COALESCE(NULLIF(batch_id, ''), 'source:' || source) AS run_key, "
        "         batch_id, source, mined_by, "
        "         COALESCE(mined_at, created_at) AS at "
        "  FROM factor_registry "
        "  WHERE deleted_at IS NULL "
        "    AND (batch_id <> '' OR (source <> '' AND source <> 'manual'))"
        "), runs AS ("
        "  SELECT run_key, batch_id, source, mined_by, count(*) AS factor_count, "
        "         min(at) AS first_at, max(at) AS last_at "
        "  FROM base GROUP BY run_key, batch_id, source, mined_by"
        "), metrics AS ("
        "  SELECT b.run_key, b.batch_id, b.source, b.mined_by, "
        "         count(DISTINCT m.factor_name) AS computed_count, "
        "         avg(m.ic_mean) AS mean_ic, max(m.ic_mean) AS best_ic, "
        "         avg(m.ic_ir) AS mean_ic_ir "
        "  FROM base b "
        "  JOIN factor_ic_metrics m ON m.factor_name = b.factor_name "
        "  WHERE (%s = '' OR m.market = %s) AND (%s = '' OR m.universe = %s) "
        "    AND (%s = '' OR m.interval = %s) "
        "  GROUP BY b.run_key, b.batch_id, b.source, b.mined_by"
        ") "
        "SELECT r.run_key, r.batch_id, r.source, r.mined_by, r.factor_count, "
        "       COALESCE(x.computed_count, 0) AS computed_count, "
        "       x.mean_ic, x.best_ic, x.mean_ic_ir, r.first_at, r.last_at "
        "FROM runs r LEFT JOIN metrics x ON x.run_key = r.run_key "
        "ORDER BY r.last_at DESC NULLS LAST, r.batch_id DESC "
        "LIMIT %s OFFSET %s",
        tuple(params + [limit, offset]),
    )
    total_row = query(
        "SELECT count(*) AS n FROM ("
        "  SELECT COALESCE(NULLIF(batch_id, ''), 'source:' || source) AS run_key "
        "  FROM factor_registry "
        "  WHERE deleted_at IS NULL "
        "    AND (batch_id <> '' OR (source <> '' AND source <> 'manual')) "
        "  GROUP BY run_key"
        ") x"
    )
    runs = []
    for row in rows:
        runs.append(
            {
                "run_key": row["run_key"],
                "batch_id": row["batch_id"],
                "source": row.get("source") or "",
                "mined_by": row.get("mined_by") or "",
                "factor_count": int(row["factor_count"]),
                "computed_count": int(row["computed_count"] or 0),
                "mean_ic": float(row["mean_ic"]) if row.get("mean_ic") is not None else None,
                "best_ic": float(row["best_ic"]) if row.get("best_ic") is not None else None,
                "mean_ic_ir": float(row["mean_ic_ir"]) if row.get("mean_ic_ir") is not None else None,
                "first_at": str(row["first_at"]) if row.get("first_at") else None,
                "last_at": str(row["last_at"]) if row.get("last_at") else None,
            }
        )
    return {
        "runs": runs,
        "total": int((total_row[0] if total_row else {}).get("n") or 0),
        "market": market,
        "universe": universe,
        "interval": interval,
    }
