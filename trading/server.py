"""Trading Terminal entry point — assembles all components and starts services.

Supports N live + N paper accounts via EngineManager.
数据同步由服务端主动通过 GET /api/trading/* 拉取。
"""

import logging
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

    # 5. Graceful shutdown
    def shutdown(signum, frame):
        logger.info("Shutting down Trading Terminal...")
        engine_manager.stop_all()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    # 6. Start FastAPI server
    logger.info(f"Starting Trading HTTP server on port {QMT_HTTP_PORT}")
    uvicorn.run(app, host=QMT_HTTP_HOST, port=QMT_HTTP_PORT, log_level="info")


if __name__ == "__main__":
    main()
