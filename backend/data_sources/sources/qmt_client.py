"""QMT terminal HTTP client for historical data sync."""

import httpx
from typing import Optional


class QMTClient:
    """Thin HTTP client for the QMT trading terminal API."""

    def __init__(self, base_url: str, timeout: float = 30):
        self.base = base_url.rstrip("/")
        self.client = httpx.AsyncClient(timeout=timeout)

    async def health(self) -> dict:
        resp = await self.client.get(f"{self.base}/health")
        resp.raise_for_status()
        return resp.json()

    async def fetch_daily(self, symbol: str, start: str, end: str) -> list[dict]:
        from backend.core.config import get_qmt_headers
        resp = await self.client.get(
            f"{self.base}/api/history/daily",
            params={"symbol": symbol, "start": start, "end": end},
            headers=get_qmt_headers(),
        )
        resp.raise_for_status()
        return resp.json()

    async def fetch_minute(self, symbol: str, date: str, freq: str = "5m") -> list[dict]:
        from backend.core.config import get_qmt_headers
        resp = await self.client.get(
            f"{self.base}/api/history/minute",
            params={"symbol": symbol, "date": date, "freq": freq},
            headers=get_qmt_headers(),
        )
        resp.raise_for_status()
        return resp.json()

    async def fetch_tick(self, symbol: str, date: str) -> list[dict]:
        from backend.core.config import get_qmt_headers
        resp = await self.client.get(
            f"{self.base}/api/history/tick",
            params={"symbol": symbol, "date": date},
            headers=get_qmt_headers(),
        )
        resp.raise_for_status()
        return resp.json()

    async def close(self):
        await self.client.aclose()
