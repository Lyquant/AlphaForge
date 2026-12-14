"""Global entity search for the command palette."""

from __future__ import annotations

import contextlib
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query

from backend.auth_tokens import SCOPE_READ, require_scope
from backend.core.db import query
from backend.core.market_db import market_query
from backend.strategies.service import blank_clause

router = APIRouter(prefix="/api/search", tags=["search"])


def _item(kind: str, label: str, detail: str, path: str) -> dict:
    return {"type": kind, "label": label, "detail": detail, "path": path}


@router.get("", dependencies=[Depends(require_scope(SCOPE_READ))])
def search(
    q: str = Query("", max_length=80),
    limit: int = Query(8, ge=1, le=50),
):
    term = q.strip()
    if len(term) < 2:
        return {"groups": [], "total": 0}
    like = f"%{term}%"
    groups: list[dict] = []

    factors = query(
        "SELECT factor_name, expression FROM factor_registry "
        "WHERE factor_name ILIKE %s AND deleted_at IS NULL "
        "ORDER BY factor_name LIMIT %s",
        (like, limit),
    )
    if factors:
        groups.append(
            {
                "type": "Factor",
                "label": "Factors",
                "items": [
                    _item(
                        "Factor",
                        row["factor_name"],
                        (row.get("expression") or "")[:60],
                        f"/factors?factor={quote(row['factor_name'])}",
                    )
                    for row in factors
                ],
            }
        )

    blank, blank_params = blank_clause()
    strategies = query(
        "SELECT strategy_id, strategy_name, market FROM strategies "
        f"WHERE strategy_name ILIKE %s AND NOT ({blank}) "
        "ORDER BY strategy_name LIMIT %s",
        (like, *blank_params, limit),
    )
    if strategies:
        groups.append(
            {
                "type": "Strategy",
                "label": "Strategies",
                "items": [
                    _item(
                        "Strategy",
                        row["strategy_name"],
                        row.get("market") or "",
                        f"/strategies?id={quote(row['strategy_id'])}",
                    )
                    for row in strategies
                ],
            }
        )

    instances = query(
        "SELECT instance_id, name, source_id, status FROM strategy_instances "
        "WHERE name ILIKE %s ORDER BY name LIMIT %s",
        (like, limit),
    )
    if instances:
        groups.append(
            {
                "type": "Instance",
                "label": "Strategy instances",
                "items": [
                    _item(
                        "Instance",
                        row["name"],
                        row.get("status") or "",
                        f"/strategies?id={quote(row['source_id'])}&instance={quote(row['instance_id'])}",
                    )
                    for row in instances
                ],
            }
        )

    accounts = query(
        "SELECT account_id, name, market, mode FROM trade_accounts_view "
        "WHERE name ILIKE %s ORDER BY name LIMIT %s",
        (like, limit),
    )
    if accounts:
        groups.append(
            {
                "type": "Account",
                "label": "Trading accounts",
                "items": [
                    _item(
                        "Account",
                        row["name"],
                        f"{row.get('market') or ''} · {row.get('mode') or ''}",
                        f"/trading?account={quote(row['account_id'])}",
                    )
                    for row in accounts
                ],
            }
        )

    instruments = query(
        "SELECT market, symbol, name FROM market_instruments "
        "WHERE symbol ILIKE %s OR name ILIKE %s ORDER BY symbol LIMIT %s",
        (like, like, limit),
    )
    instrument_rows = [dict(row) for row in instruments]
    with contextlib.suppress(Exception):
        instrument_rows.extend(
            dict(row)
            for row in market_query(
                "SELECT 'cn_a' AS market, ts_code AS symbol, name FROM public.stock_basic "
                "WHERE ts_code ILIKE %s OR name ILIKE %s ORDER BY ts_code LIMIT %s",
                (like, like, limit),
            )
        )
    seen_instruments: set[tuple[str, str]] = set()
    unique_instruments = []
    for row in instrument_rows:
        key = (str(row.get("market") or ""), str(row.get("symbol") or ""))
        if key in seen_instruments:
            continue
        seen_instruments.add(key)
        unique_instruments.append(row)
    if unique_instruments:
        groups.append(
            {
                "type": "Instrument",
                "label": "Instruments",
                "items": [
                    _item(
                        "Instrument",
                        row["symbol"],
                        f"{row.get('name') or ''} · {row.get('market') or ''}",
                        f"/markets?market={quote(row.get('market') or '')}&symbol={quote(row['symbol'])}",
                    )
                    for row in unique_instruments[:limit]
                ],
            }
        )

    custom_indicators = query(
        "SELECT indicator_key, name, panel FROM custom_indicators "
        "WHERE name ILIKE %s OR indicator_key ILIKE %s ORDER BY name LIMIT %s",
        (like, like, limit),
    )
    try:
        from backend.indicators import catalog as indicator_catalog

        builtin = [
            item
            for item in indicator_catalog.all_indicators()
            if term.lower() in str(item.get("label") or item.get("key") or "").lower()
        ][:limit]
    except Exception:  # noqa: BLE001 - search must not depend on the module import
        builtin = []
    indicator_items = [
        _item(
            "Indicator",
            str(item.get("label") or item.get("key")),
            str(item.get("category") or "built-in"),
            f"/markets?indicator={quote(str(item.get('key') or ''))}",
        )
        for item in builtin
    ] + [
        _item(
            "Indicator",
            row["name"],
            f"custom · {row.get('panel') or ''}",
            f"/markets?indicator={quote(row['indicator_key'])}",
        )
        for row in custom_indicators
    ]
    if indicator_items:
        groups.append(
            {
                "type": "Indicator",
                "label": "Indicators",
                "items": indicator_items[:limit],
            }
        )

    job_rows = query(
        "SELECT id, job_type, status, factor_name, params->>'name' AS name FROM compute_jobs "
        "WHERE id ILIKE %s OR factor_name ILIKE %s OR params->>'name' ILIKE %s "
        "ORDER BY created_at DESC LIMIT %s",
        (like, like, like, limit),
    )
    if job_rows:
        groups.append(
            {
                "type": "Job",
                "label": "Tasks",
                "items": [
                    _item(
                        "Task",
                        row.get("name") or row["id"],
                        f"{row.get('job_type') or ''} · {row.get('status') or ''}",
                        f"/tasks?job={quote(row['id'])}",
                    )
                    for row in job_rows
                ],
            }
        )

    run_rows = query(
        "SELECT run_id, name, market, status FROM backtest_runs "
        "WHERE name ILIKE %s ORDER BY created_at DESC LIMIT %s",
        (like, limit),
    )
    if run_rows:
        groups.append(
            {
                "type": "Backtest",
                "label": "Backtest runs",
                "items": [
                    _item(
                        "Backtest run",
                        row["name"],
                        f"{row.get('market') or ''} · {row.get('status') or ''}",
                        f"/backtest?run={quote(row['run_id'])}",
                    )
                    for row in run_rows
                ],
            }
        )

    return {
        "groups": groups,
        "total": sum(len(group["items"]) for group in groups),
    }


__all__ = ["router"]
