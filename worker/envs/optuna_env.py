"""Optuna hyperparameter search environment (stub)."""

import logging

logger = logging.getLogger(__name__)


class OptunaEnv:
    """Hyperparameter optimization via Optuna."""

    def run(self, params: dict, data_path: str | None = None) -> tuple[dict, list[str]]:
        logger.info("OptunaEnv.run(params=%s)", params)
        # TODO: implement Optuna study
        return {"best_value": 0.0}, []
