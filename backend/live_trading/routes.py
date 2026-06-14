"""Live trading API routes — query data from DB, proxy to QMT terminal with caching."""

import json
import logging
import time
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, HTTPException, Query

from backend.live_trading.repository import (
    get_positions, get_orders, get_pnl, get_account,
)
from backend.core.config import get_qmt_headers, QMT_TERMINAL_URL

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/live", tags=["live-trading"])

# ── Proxy cache ───────────────────────────────────────────────────
_proxy_cache: dict = {}
_PROXY_TTL = 15  # seconds


def _cached_proxy(key: str, fn):
    """Return cached result if fresh, otherwise call fn()."""
    now = time.time()
    entry = _proxy_cache.get(key)
    if entry and (now - entry["at"]) < _PROXY_TTL:
        return entry["data"]
    data = fn()
    _proxy_cache[key] = {"data": data, "at": now}
    return data


def _get_qmt_url() -> str:
    """Resolve QMT URL from system settings or env."""
    try:
        from backend.core.db import query
        rows = query("SELECT value FROM system_settings WHERE key = 'data'")
        if rows:
            val = rows[0]["value"]
            if isinstance(val, str):
                val = json.loads(val)
            url = val.get("qmt_url")
            if url:
                return url.rstrip("/")
    except Exception:
        pass
    import os
    return (os.environ.get("QMT_TERMINAL_URL") or os.environ.get("QMT_URL") or "http://localhost:9000").rstrip("/")


# ── Query endpoints (reads from DB, populated by qmt_fetcher) ────

@router.get("/positions")
def list_positions(account_type: str | None = None, account_id: str | None = None):
    """Query positions from DB (populated by background QMT fetcher)."""
    positions = get_positions(account_type, account_id)
    return {"positions": positions, "total": len(positions)}


@router.get("/orders")
def list_orders(limit: int = Query(100, le=500), account_type: str | None = None, account_id: str | None = None):
    """Query recent orders from DB."""
    orders = get_orders(limit, account_type, account_id)
    return {"orders": orders, "total": len(orders)}


@router.get("/pnl")
def list_pnl(limit: int = Query(500, le=5000), account_type: str | None = None, account_id: str | None = None):
    """Query PnL history from DB."""
    pnl = get_pnl(limit, account_type, account_id)
    return {"pnl": pnl, "total": len(pnl)}


@router.get("/account")
def get_live_account(account_type: str | None = None, account_id: str | None = None):
    """Query latest account snapshot from DB."""
    data, history_count = get_account(account_type, account_id)
    return {"account": data, "history_count": history_count}


# ── Proxy endpoints (forward to QMT terminal, with cache) ─────────

@router.get("/trading/accounts")
def list_trading_accounts():
    """List accounts configured on the QMT terminal."""
    def _fetch():
        try:
            resp = httpx.get(f"{_get_qmt_url()}/api/trading/accounts", headers=get_qmt_headers(), timeout=10)
            return resp.json() if resp.status_code == 200 else {"accounts": [], "error": f"HTTP {resp.status_code}"}
        except Exception as e:
            return {"accounts": [], "error": str(e)}
    return _cached_proxy("trading_accounts", _fetch)


@router.get("/strategies")
def list_strategies(account_id: str | None = None):
    """List strategies deployed on the QMT terminal."""
    def _fetch():
        try:
            params = {"account_id": account_id} if account_id else None
            resp = httpx.get(f"{_get_qmt_url()}/api/strategies", headers=get_qmt_headers(), timeout=10, params=params)
            return resp.json() if resp.status_code == 200 else {"strategies": [], "error": f"HTTP {resp.status_code}"}
        except Exception as e:
            return {"strategies": [], "error": str(e)}
    return _cached_proxy("strategies", _fetch)


@router.get("/trading/risk")
def get_risk_status():
    """Get risk control status from QMT terminal."""
    def _fetch():
        try:
            resp = httpx.get(f"{_get_qmt_url()}/api/trading/risk", headers=get_qmt_headers(), timeout=10)
            return resp.json() if resp.status_code == 200 else {}
        except Exception:
            return {}
    return _cached_proxy("risk_status", _fetch)


@router.get("/connection")
def get_connection_status():
    """Check QMT terminal connectivity and fetcher health."""
    from backend.live_trading.qmt_fetcher import _last_fetch, _last_success, _error_count
    now = time.time()
    qmt_url = _get_qmt_url()

    # Test terminal connectivity
    try:
        resp = httpx.get(f"{qmt_url}/health", headers=get_qmt_headers(), timeout=5)
        terminal_ok = resp.status_code == 200
        terminal_data = resp.json() if terminal_ok else {}
    except Exception:
        terminal_ok = False
        terminal_data = {}

    return {
        "terminal_connected": terminal_ok,
        "terminal_url": qmt_url,
        "terminal_info": terminal_data,
        "fetcher_last_success": _last_success,
        "fetcher_error_count": _error_count,
        "fetcher_age_seconds": round(now - _last_success, 0) if _last_success else None,
    }
