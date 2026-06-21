"""QMT Fetcher — 服务端主动从交易终端拉取实盘/模拟盘数据。

交易终端 24/7 在线，服务端按需拉取。无需交易终端推送。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

import httpx

logger = logging.getLogger(__name__)

# In-memory cache (supplementary to DB)
_live_positions: list[dict] = []
_live_orders: list[dict] = []
_live_account: dict = {}
_last_fetch: float = 0
_last_success: float = 0
_error_count: int = 0


def _get_trading_setting(key: str, default=None):
    """Read a trading setting from DB, falling back to code default."""
    try:
        from backend.system.settings import get_trading_settings
        ts = get_trading_settings()
        parts = key.split(".")
        cur = ts
        for p in parts:
            if isinstance(cur, dict) and p in cur:
                cur = cur[p]
            else:
                return default
        return cur
    except Exception:
        return default


def get_qmt_url() -> str:
    """Resolve QMT URL: system_settings > env > fallback."""
    import os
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
    env_url = os.environ.get("QMT_URL") or os.environ.get("QMT_TERMINAL_URL")
    if env_url:
        return env_url.rstrip("/")
    return "http://localhost:9000"


async def _fetch_and_persist():
    """Pull trading data from QMT terminal and persist to DB."""
    global _last_fetch, _last_success, _error_count, _live_positions, _live_orders, _live_account

    qmt_url = get_qmt_url()
    _last_fetch = time.time()

    from backend.core.config import get_qmt_headers
    headers = get_qmt_headers()
    logger.info(f"QMT fetcher using headers: {headers}")
    timeout = _get_trading_setting("qmt_fetcher.timeout_seconds", 10)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(f"{qmt_url}/api/trading/positions", headers=headers)
            positions = resp.json().get("positions", []) if resp.status_code == 200 else []
            if resp.status_code != 200:
                logger.warning(f"QMT positions failed: {resp.status_code} {resp.text[:100]}")
        except Exception as e:
            logger.warning(f"QMT positions exception: {e}")
            positions = []

        try:
            resp = await client.get(f"{qmt_url}/api/trading/orders", headers=get_qmt_headers())
            orders = resp.json().get("orders", []) if resp.status_code == 200 else []
        except Exception:
            orders = []

        try:
            resp = await client.get(f"{qmt_url}/api/trading/account", headers=get_qmt_headers())
            account = resp.json() if resp.status_code == 200 else {}
        except Exception:
            account = {}

    # Persist to DB
    if positions:
        try:
            from backend.live_trading.repository import upsert_position
            for pos in positions:
                account_type = pos.get("account_type", "live")
                account_id = pos.get("account_id", pos.get("account", ""))
                upsert_position({**pos, "account_type": account_type, "account_id": account_id})
        except Exception as e:
            logger.warning(f"Persist positions failed: {e}")

    if orders:
        try:
            from backend.live_trading.repository import insert_order
            for order in orders:
                account_type = order.get("account_type", "live")
                account_id = order.get("account_id", order.get("account", ""))
                insert_order({**order, "account_type": account_type, "account_id": account_id})
        except Exception as e:
            logger.warning(f"Persist orders failed: {e}")

    if account:
        try:
            from backend.live_trading.repository import insert_account, insert_pnl
            for engine_key, engine_data in account.items():
                if isinstance(engine_data, dict):
                    account_type = engine_data.get("account_type", "paper" if "paper" in engine_key else "live")
                    account_id = engine_data.get("account_id", engine_key)
                    insert_account({**engine_data, "account_type": account_type, "account_id": account_id})
                    # Also snapshot PnL for equity curve
                    total_pnl = engine_data.get("total_pnl", engine_data.get("today_pnl", 0))
                    if total_pnl or engine_data.get("total_assets"):
                        insert_pnl({
                            "account_type": account_type,
                            "account_id": account_id,
                            "total_assets": engine_data.get("total_assets", 0),
                            "daily_pnl": total_pnl,
                            "total_pnl": total_pnl,
                            "cash": engine_data.get("cash", 0),
                            "market_value": engine_data.get("market_value", 0),
                        })
        except Exception as e:
            logger.warning(f"Persist account failed: {e}")

    # Update in-memory cache
    _live_positions[:] = positions
    _live_orders[:] = orders
    _live_account = account
    _error_count = 0
    _last_success = time.time()

    logger.debug(f"QMT fetch: {len(positions)} positions, {len(orders)} orders from {qmt_url}")


async def _fetch_loop(interval: int = 30):
    """Periodically pull trading data from QMT terminal.

    Sends alerts on:
    - Connection drop after 3 consecutive failures
    - Recovery after reconnection
    - Drawdown breach (configurable threshold)
    """
    global _error_count
    alert_threshold_drawdown = _get_trading_setting("qmt_fetcher.alert_threshold_drawdown", -0.05)
    drawdown_cooldown = _get_trading_setting("qmt_fetcher.drawdown_cooldown_seconds", 3600)
    connection_cooldown = _get_trading_setting("qmt_fetcher.connection_alert_cooldown_seconds", 600)
    last_alert_time = {"connection": 0, "drawdown": 0}
    was_connected = True

    while True:
        try:
            prev_errors = _error_count
            await _fetch_and_persist()

            # Check for drawdown alerts
            if _live_account:
                for engine_key, engine_data in _live_account.items():
                    if isinstance(engine_data, dict):
                        today_pnl = engine_data.get("today_pnl", 0)
                        total_assets = engine_data.get("total_assets", 0)
                        if total_assets > 0 and today_pnl / total_assets < alert_threshold_drawdown:
                            now = time.time()
                            if now - last_alert_time["drawdown"] > drawdown_cooldown:
                                try:
                                    from backend.factors.routes_notifications import _add_notification
                                    _add_notification(
                                        type="drawdown_alert",
                                        title=f"Drawdown Alert: {engine_key}",
                                        message=f"Today's PnL: {today_pnl:.0f} ({today_pnl/total_assets*100:.2f}%) exceeds {alert_threshold_drawdown*100}% threshold",
                                        level="critical",
                                    )
                                except Exception:
                                    pass
                                last_alert_time["drawdown"] = now

            # Connection recovered alert
            if _error_count == 0 and prev_errors > 0 and not was_connected:
                try:
                    from backend.factors.routes_notifications import _add_notification
                    _add_notification(
                        type="connection_restored",
                        title="QMT Connection Restored",
                        message=f"Successfully reconnected to trading terminal",
                        level="info",
                    )
                except Exception:
                    pass
                was_connected = True

        except Exception as e:
            _error_count += 1
            was_connected = False

            # Alert on persistent connection failure
            if _error_count == 3 or _error_count % 30 == 0:
                now = time.time()
                if now - last_alert_time["connection"] > connection_cooldown:
                    try:
                        from backend.factors.routes_notifications import _add_notification
                        _add_notification(
                            type="connection_lost",
                            title="QMT Connection Lost",
                            message=f"Trading terminal unreachable ({_error_count} consecutive failures): {e}",
                            level="critical",
                        )
                    except Exception:
                        pass
                    last_alert_time["connection"] = now

            if _error_count <= 3 or _error_count % 60 == 0:
                logger.warning(f"QMT fetch loop error: {e}")

        await asyncio.sleep(interval)


def start_fetcher(interval: int = 30):
    """Start background QMT data fetching (called from app lifespan)."""
    if interval == 30:
        interval = _get_trading_setting("qmt_fetcher.fetch_interval_seconds", 30)
    asyncio.create_task(_fetch_loop(interval))
    logger.info(f"QMT fetcher started (interval={interval}s)")
