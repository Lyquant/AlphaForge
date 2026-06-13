"""QMT Fetcher — 服务端主动从交易终端拉取实盘/模拟盘数据。

交易终端 24/7 在线，服务端按需拉取。无需交易终端推送。
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

# In-memory cache
_live_positions: list[dict] = []
_live_orders: list[dict] = []
_live_account: dict = {}  # {"live": ..., "paper": ...}
_last_fetch: float = 0
_last_success: float = 0
_error_count: int = 0


def get_qmt_url() -> str:
    import os
    from pathlib import Path

    env_url = os.environ.get("QMT_URL")
    if env_url:
        return env_url.rstrip("/")

    # Fallback to data source config
    sources_path = Path(__file__).parent.parent.parent / "server" / "data" / "data_config" / "sources.json"
    if sources_path.exists():
        import json
        try:
            with open(sources_path) as f:
                sources = json.load(f)
            for s in sources.values():
                if s.get("source_type") == "qmt":
                    url = s.get("config", {}).get("qmt_url")
                    if url:
                        return url.rstrip("/")
        except (json.JSONDecodeError, KeyError):
            pass
    return os.environ.get("QMT_TERMINAL_URL", "http://localhost:9000").rstrip("/")


# ------------------------------------------------------------------
# Fetch + persist
# ------------------------------------------------------------------

async def _fetch_and_persist():
    """单次完整拉取：交易状态 + 模拟盘数据 → 写入服务端本地 DB。"""
    global _last_fetch, _last_success, _error_count, _live_positions, _live_orders, _live_account

    qmt_url = get_qmt_url()
    _last_fetch = time.time()

    # 拉取实盘+模拟盘统一数据
    from backend.core.config import get_qmt_headers
    async with httpx.AsyncClient(timeout=10) as client:
        try:
            resp = await client.get(f"{qmt_url}/api/trading/positions", headers=get_qmt_headers())
            positions = resp.json().get("positions", []) if resp.status_code == 200 else []
        except Exception:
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

    # 持久化到服务端本地 DB
    if positions:
        try:
            from backend.live_trading.repository import upsert_position
            for pos in positions:
                upsert_position(pos)
        except Exception as e:
            logger.warning(f"Persist positions failed: {e}")

    if orders:
        try:
            from backend.live_trading.repository import insert_order
            for order in orders:
                insert_order(order)
        except Exception as e:
            logger.warning(f"Persist orders failed: {e}")

    if account:
        try:
            from backend.live_trading.repository import insert_account
            for engine_data in account.values():
                if isinstance(engine_data, dict):
                    insert_account(engine_data)
        except Exception as e:
            logger.warning(f"Persist account failed: {e}")

    # 更新内存缓存
    _live_positions[:] = positions
    _live_orders[:] = orders
    _live_account = account
    _error_count = 0
    _last_success = time.time()

    logger.debug(f"QMT fetch: {len(positions)} positions, {len(orders)} orders from {qmt_url}")


# ------------------------------------------------------------------
# Background task
# ------------------------------------------------------------------

async def _fetch_loop(interval: int = 30):
    """Periodically pull trading data from QMT terminal."""
    while True:
        try:
            await _fetch_and_persist()
        except Exception as e:
            global _error_count
            _error_count += 1
            if _error_count <= 3 or _error_count % 60 == 0:
                logger.warning(f"QMT fetch loop error: {e}")
        await asyncio.sleep(interval)


def start_fetcher(interval: int = 30):
    """Start background QMT data fetching (called from app lifespan)."""
    import asyncio
    asyncio.create_task(_fetch_loop(interval))
    logger.info(f"QMT fetcher started (interval={interval}s)")
