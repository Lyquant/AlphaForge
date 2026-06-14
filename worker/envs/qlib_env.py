"""Qlib model training environment — trains ML models using PostgreSQL factor data.

Supports LightGBM, Ridge regression, and simple backtest metrics.
Returns metrics (sharpe, return, maxDD, win_rate) and model artifact path.
"""

import logging
import time
from pathlib import Path

logger = logging.getLogger(__name__)

MODEL_DIR = Path("/tmp/alphaforge/models")
MODEL_DIR.mkdir(parents=True, exist_ok=True)


class QlibEnv:
    """Qlib-based model training pipeline."""

    def __init__(self, run_id: str = ""):
        self.run_id = run_id

    def run(self, params: dict, data_path: str | None = None, progress_callback=None) -> tuple[dict, list[str]]:
        logger.info("QlibEnv.run(params=%s)", params)

        model_type = params.get("model", "lightgbm")
        start_date = params.get("start_date", "")
        end_date = params.get("end_date", "")

        if progress_callback:
            progress_callback(10)

        features, labels, dates = self._load_features(start_date, end_date)

        if progress_callback:
            progress_callback(30)

        if features is None or len(features) < 100:
            logger.warning("Insufficient data: %d samples", len(features) if features is not None else 0)
            return {"sharpe": 0.0, "annual_return": 0.0, "max_drawdown": 0.0, "win_rate": 0.0, "total_trades": 0, "error": "Insufficient data"}, []

        if progress_callback:
            progress_callback(50)

        model, metrics = self._train_model(model_type, features, labels, dates)

        if progress_callback:
            progress_callback(80)

        artifact_path = self._save_model(model, model_type)

        if progress_callback:
            progress_callback(100)

        logger.info("QlibEnv done: sharpe=%.2f", metrics.get("sharpe", 0))
        return metrics, [artifact_path] if artifact_path else []

    def _load_features(self, start_date: str, end_date: str):
        """Load factor features and forward returns from PostgreSQL."""
        try:
            import pandas as pd
            from backend.core.db import query

            conditions = ["1=1"]
            params = []
            if start_date:
                conditions.append("date >= %s")
                params.append(start_date)
            if end_date:
                conditions.append("date <= %s")
                params.append(end_date)
            where = " AND ".join(conditions)

            rows = query(
                f"SELECT symbol, date, factor_name, factor_value FROM factor_values WHERE {where} ORDER BY date, symbol",
                tuple(params),
            )
            if not rows:
                return None, None, None

            df = pd.DataFrame(rows)
            features = df.pivot_table(index=["date", "symbol"], columns="factor_name", values="factor_value").fillna(0)

            # Forward returns as labels
            price_rows = query("SELECT symbol, date, close FROM daily_bars ORDER BY symbol, date")
            if price_rows:
                prices = pd.DataFrame(price_rows)
                prices["next_close"] = prices.groupby("symbol")["close"].shift(-1)
                prices["forward_return"] = prices["next_close"] / prices["close"] - 1
                prices = prices.dropna(subset=["forward_return"])
                labels = prices.set_index(["date", "symbol"])["forward_return"]
                common_idx = features.index.intersection(labels.index)
                features = features.loc[common_idx]
                labels = labels.loc[common_idx]
                return features.values, labels.values, common_idx.tolist()

            return features.values, None, None

        except Exception as e:
            logger.warning("QlibEnv load failed: %s", e)
            return None, None, None

    def _train_model(self, model_type, features, labels, dates):
        """Train model and compute metrics."""
        try:
            if model_type == "lightgbm":
                return self._train_lgb(features, labels, dates)
            return self._train_ridge(features, labels, dates)
        except Exception as e:
            logger.warning("QlibEnv train failed: %s", e)
            return {}, {"sharpe": 0, "annual_return": 0, "max_drawdown": 0, "win_rate": 0, "error": str(e)}

    def _train_lgb(self, features, labels, dates):
        """Train LightGBM."""
        import numpy as np
        try:
            import lightgbm as lgb
        except ImportError:
            return self._train_ridge(features, labels, dates)

        split = int(len(features) * 0.8)
        model = lgb.LGBMRegressor(n_estimators=200, max_depth=6, learning_rate=0.05, verbose=-1)
        model.fit(features[:split], labels[:split])

        y_pred = model.predict(features[split:])
        y_true = labels[split:]
        ic = float(np.corrcoef(y_true, y_pred)[0, 1]) if len(y_true) > 1 else 0

        metrics = self._backtest(y_true, y_pred)
        metrics["model_type"] = "lightgbm"
        metrics["ic"] = round(ic, 4) if not np.isnan(ic) else 0
        return model, metrics

    def _train_ridge(self, features, labels, dates):
        """Train Ridge regression."""
        import numpy as np
        from sklearn.linear_model import Ridge

        split = int(len(features) * 0.8)
        model = Ridge(alpha=1.0)
        model.fit(features[:split], labels[:split])

        y_pred = model.predict(features[split:])
        y_true = labels[split:]
        ic = float(np.corrcoef(y_true, y_pred)[0, 1]) if len(y_true) > 1 else 0

        metrics = self._backtest(y_true, y_pred)
        metrics["model_type"] = "ridge"
        metrics["ic"] = round(ic, 4) if not np.isnan(ic) else 0
        return model, metrics

    def _backtest(self, y_true, y_pred):
        """Long-short backtest on predictions."""
        import numpy as np

        if len(y_true) < 10:
            return {"sharpe": 0, "annual_return": 0, "max_drawdown": 0, "win_rate": 0, "total_trades": 0}

        top_k = max(1, len(y_true) // 10)
        sorted_idx = np.argsort(y_pred)
        ls_return = float(y_true[sorted_idx[-top_k:]].mean() - y_true[sorted_idx[:top_k]].mean())

        annual_return = ls_return * 252
        daily_sharpe = ls_return / (float(np.std(y_true)) + 1e-8)
        sharpe = daily_sharpe * np.sqrt(252)

        cumsum = np.cumsum(y_true * np.sign(y_pred))
        peak = np.maximum.accumulate(cumsum)
        max_dd = float((cumsum - peak).min()) if len(cumsum) > 0 else 0

        win_rate = float((y_true * y_pred > 0).sum()) / len(y_true)

        return {
            "sharpe": round(float(sharpe), 4),
            "annual_return": round(annual_return, 4),
            "max_drawdown": round(abs(max_dd), 4),
            "win_rate": round(win_rate, 4),
            "total_trades": len(y_true),
        }

    def _save_model(self, model, model_type: str) -> str:
        """Save model to disk."""
        import pickle
        path = str(MODEL_DIR / f"{self.run_id or 'qlib'}_{model_type}.pkl")
        with open(path, "wb") as f:
            pickle.dump(model, f)
        return path
