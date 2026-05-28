"""Factor computation environment (stub)."""

import logging

logger = logging.getLogger(__name__)


class FactorEnv:
    """Factor mining and computation pipeline."""

    def run(self, params: dict, data_path: str | None = None) -> tuple[dict, list[str]]:
        logger.info("FactorEnv.run(params=%s)", params)
        # TODO: implement factor computation
        return {"factor_count": 0}, []
