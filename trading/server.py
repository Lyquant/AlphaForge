"""Trading Terminal entry point — assembles all components and starts services.

Supports N live + N paper accounts via EngineManager.
数据同步由服务端主动通过 GET /api/trading/* 拉取。
"""

import logging
import os
import platform
import signal
import sys
from pathlib import Path

import uvicorn

from trading.config import QMT_HTTP_HOST, QMT_HTTP_PORT, ALL_ACCOUNTS
from trading.push_server import app
from trading.xtquant_wrapper import XtDataWrapper

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger(__name__)


def _register_with_backend():
    """Register with the backend to obtain a JWT token.

    Mirrors the worker registration pattern:
    1. POST /api/trading/auth/register with X-Trading-Secret
    2. Receive JWT token
    3. Store for use in backend-to-QMT communication

    Falls back to legacy behavior if TRADING_SECRET is not set.
    """
    backend_url = os.environ.get("BACKEND_URL", "").rstrip("/")
    trading_secret = os.environ.get("TRADING_SECRET", "")

    if not backend_url or not trading_secret:
        logger.info("Backend registration skipped (BACKEND_URL or TRADING_SECRET not set)")
        return

    try:
        import requests
        resp = requests.post(
            f"{backend_url}/api/trading/auth/register",
            json={
                "name": "qmt-terminal",
                "hostname": platform.node(),
                "system_info": {"os": platform.system(), "python": platform.python_version()},
            },
            headers={"X-Trading-Secret": trading_secret},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            logger.info("Registered with backend: %s (%s)", data.get("name"), data.get("node_id"))
            # JWT token is stored but not needed locally — backend-to-QMT requests
            # are sent FROM the backend, not from QMT. QMT just validates them.
        else:
            logger.warning("Backend registration failed: %s %s", resp.status_code, resp.text)
    except Exception as e:
        logger.warning("Backend registration failed: %s", e)


def main():
    logger.info("=" * 60)
    logger.info("AlphaForge Trading Terminal (multi-account)")
    logger.info(f"Accounts configured: {len(ALL_ACCOUNTS)}")
    for acct in ALL_ACCOUNTS:
        logger.info(f"  - {acct['name']} ({acct['account_type']}: {acct['account_id']})")
    logger.info("=" * 60)

    # 1. Initialize market data
    xt = XtDataWrapper()
    xt.connect()

    # 2. Wire xtdata into push_server
    import trading.push_server as ps
    ps.xt = xt

    # 3. Initialize engine manager (N live + N paper accounts)
    from trading.dual_engine import EngineManager
    deploy_dir = str(Path(__file__).resolve().parent.parent / "data" / "deployed")
    engine_manager = EngineManager()
    engine_manager.initialize(deploy_dir=deploy_dir, xt_data=xt)
    ps.engine_manager = engine_manager

    # 4. Start schedulers for each slot
    for slot in engine_manager.slots.values():
        slot.start_scheduler()

    # 4.5. Register with backend (obtain JWT for backend→QMT auth)
    _register_with_backend()

    # 5. Graceful shutdown
    def shutdown(signum, frame):
        logger.info("Shutting down Trading Terminal...")
        engine_manager.stop_all()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    # 6. Start FastAPI server with crash resilience
    logger.info(f"Starting Trading HTTP server on port {QMT_HTTP_PORT}")
    while True:
        try:
            uvicorn.run(app, host=QMT_HTTP_HOST, port=QMT_HTTP_PORT, log_level="info")
        except Exception as e:
            logger.error(f"Server crashed: {e}")
        logger.info("Server restarting in 3 seconds...")
        import time
        time.sleep(3)


if __name__ == "__main__":
    main()
