"""Signal Store — 本地 SQLite 持久化策略产生的信号。"""

import logging
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class SignalStore:
    """Thread-safe SQLite store for strategy signals (uses WAL mode + lock)."""

    def __init__(self, db_path: str = None):
        if db_path is None:
            db_path = str(Path(__file__).parent.parent / "data" / "strategy_signals.db")
        self.db_path = db_path
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._init_db()

    def _init_db(self):
        c = self._conn.cursor()
        c.execute("""CREATE TABLE IF NOT EXISTS signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            direction TEXT NOT NULL,
            price_type TEXT DEFAULT 'limit',
            price REAL,
            volume INTEGER NOT NULL,
            order_id TEXT,
            status TEXT DEFAULT 'pending',
            timestamp TEXT NOT NULL
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_signals_strategy ON signals(strategy_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_signals_symbol ON signals(symbol)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_signals_timestamp ON signals(timestamp)")
        self._conn.commit()

    def add_signal(self, strategy_id: str, symbol: str, direction: str, volume: int,
                   price: Optional[float] = None, price_type: str = "limit",
                   order_id: Optional[str] = None, status: str = "pending") -> int:
        with self._lock:
            c = self._conn.cursor()
            c.execute("""INSERT INTO signals
                (strategy_id, symbol, direction, price_type, price, volume, order_id, status, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                      (strategy_id, symbol, direction, price_type, price, volume, order_id, status, datetime.now().isoformat()))
            row_id = c.lastrowid
            self._conn.commit()
            return row_id

    def query(self, strategy_id: Optional[str] = None, symbol: Optional[str] = None,
              start_date: Optional[str] = None, end_date: Optional[str] = None,
              limit: int = 100) -> list[dict]:
        conditions = []
        params = []
        if strategy_id:
            conditions.append("strategy_id = ?")
            params.append(strategy_id)
        if symbol:
            conditions.append("symbol = ?")
            params.append(symbol)
        if start_date:
            conditions.append("timestamp >= ?")
            params.append(start_date)
        if end_date:
            conditions.append("timestamp <= ?")
            params.append(end_date)

        where = " AND ".join(conditions) if conditions else "1=1"
        params.append(limit)
        query = f"SELECT * FROM signals WHERE {where} ORDER BY timestamp DESC LIMIT ?"

        with self._lock:
            self._conn.row_factory = sqlite3.Row
            c = self._conn.cursor()
            c.execute(query, params)
            rows = [dict(r) for r in c.fetchall()]
            return rows

    def count(self, strategy_id: Optional[str] = None) -> int:
        with self._lock:
            c = self._conn.cursor()
            if strategy_id:
                c.execute("SELECT COUNT(*) FROM signals WHERE strategy_id = ?", (strategy_id,))
            else:
                c.execute("SELECT COUNT(*) FROM signals")
            return c.fetchone()[0]
