"""Persistent strategy registry — stores strategy definitions.

PostgreSQL + TimescaleDB only.
"""

import json
import threading
from dataclasses import asdict, dataclass, field

from backend.core.db import execute, query


@dataclass
class StrategyRecord:
    id: str
    name: str
    strategy_type: str  # "ml", "factor", "rule"
    model_id: str = ""
    factor_names: list[str] = field(default_factory=list)
    stock_pool_id: str = ""    # links to stock_pools table
    config: dict = field(default_factory=dict)
    universe: list[str] = field(default_factory=list)
    account_ids: list[str] = field(default_factory=list)
    created_at: str = ""
    status: str = "draft"  # draft, backtested, deployed, archived
    backtest_metrics: dict = field(default_factory=dict)


class StrategyRegistry:
    def __init__(self):
        self._lock = threading.Lock()

    def _to_dict(self, record: StrategyRecord) -> dict:
        return asdict(record)

    def _from_dict(self, raw: dict) -> StrategyRecord:
        return StrategyRecord(**raw)

    def _from_pg_row(self, row: dict) -> dict:
        """Convert a PG row to the internal dict format."""
        return {
            "id": row["id"],
            "name": row["name"],
            "strategy_type": row["strategy_type"],
            "model_id": row.get("model_id", ""),
            "factor_names": json.loads(row["factor_names"]) if isinstance(row.get("factor_names"), str) else (row.get("factor_names") or []),
            "stock_pool_id": row.get("stock_pool_id", ""),
            "config": json.loads(row["config"]) if isinstance(row.get("config"), str) else (row.get("config") or {}),
            "universe": json.loads(row["universe"]) if isinstance(row.get("universe"), str) else (row.get("universe") or []),
            "account_ids": json.loads(row["account_ids"]) if isinstance(row.get("account_ids"), str) else (row.get("account_ids") or []),
            "created_at": str(row.get("created_at", "")),
            "status": row.get("status", "draft"),
            "backtest_metrics": json.loads(row["backtest_metrics"]) if isinstance(row.get("backtest_metrics"), str) else (row.get("backtest_metrics") or {}),
        }

    def create(self, record: StrategyRecord) -> StrategyRecord:
        with self._lock:
            execute(
                """INSERT INTO strategies
                (id, name, strategy_type, model_id, factor_names, stock_pool_id, config, universe, account_ids, created_at, status, backtest_metrics)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    record.id, record.name, record.strategy_type,
                    record.model_id, json.dumps(record.factor_names),
                    record.stock_pool_id,
                    json.dumps(record.config), json.dumps(record.universe),
                    json.dumps(record.account_ids), record.created_at or None,
                    record.status, json.dumps(record.backtest_metrics),
                ),
            )
        return record

    def get(self, strategy_id: str) -> StrategyRecord | None:
        with self._lock:
            rows = query("SELECT * FROM strategies WHERE id = %s", (strategy_id,))
            if not rows:
                return None
            return self._from_dict(self._from_pg_row(rows[0]))

    def list(self, status: str = "") -> list[StrategyRecord]:
        if status:
            rows = query("SELECT * FROM strategies WHERE status = %s", (status,))
        else:
            rows = query("SELECT * FROM strategies")
        return [self._from_dict(self._from_pg_row(r)) for r in rows]

    def update(self, strategy_id: str, **kwargs) -> StrategyRecord | None:
        with self._lock:
            rows = query("SELECT * FROM strategies WHERE id = %s", (strategy_id,))
            if not rows:
                return None
            raw = self._from_pg_row(rows[0])
            raw.update(kwargs)
            execute(
                """UPDATE strategies SET
                name=%s, strategy_type=%s, model_id=%s, factor_names=%s,
                stock_pool_id=%s, config=%s, universe=%s, account_ids=%s, status=%s,
                backtest_metrics=%s WHERE id=%s""",
                (
                    raw["name"], raw["strategy_type"], raw["model_id"],
                    json.dumps(raw["factor_names"]), raw["stock_pool_id"],
                    json.dumps(raw["config"]), json.dumps(raw["universe"]), json.dumps(raw["account_ids"]),
                    raw["status"], json.dumps(raw["backtest_metrics"]),
                    strategy_id,
                ),
            )
            return StrategyRecord(**raw)

    def delete(self, strategy_id: str) -> bool:
        with self._lock:
            execute("DELETE FROM strategies WHERE id = %s", (strategy_id,))
            return True


_registry: StrategyRegistry | None = None
_lock = threading.Lock()


def get_registry() -> StrategyRegistry:
    global _registry
    if _registry is None:
        with _lock:
            if _registry is None:
                _registry = StrategyRegistry()
    return _registry
