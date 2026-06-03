"""Qlib model training environment (stub)."""

import logging

logger = logging.getLogger(__name__)


class QlibEnv:
    """Qlib-based model training pipeline."""

    def run(self, params: dict, data_path: str | None = None, progress_callback=None) -> tuple[dict, list[str]]:
        logger.info("QlibEnv.run(params=%s)", params)
        # TODO: implement Qlib model training
        return {"sharpe": 0.0}, []
