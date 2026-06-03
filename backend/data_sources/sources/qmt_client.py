"""QMT terminal HTTP client for historical data sync."""


import httpx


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

    # ── Financial data ─────────────────────────────────────────────

    async def fetch_financial_balance(
        self, symbol: str, start_date: str = "", end_date: str = "",
        report_type: str = "0",
    ) -> list[dict]:
        """从 QMT 获取资产负债表数据。"""
        from backend.core.config import get_qmt_headers
        resp = await self.client.get(
            f"{self.base}/api/financial/balance",
            params={"symbol": symbol, "start_date": start_date,
                    "end_date": end_date, "report_type": report_type},
            headers=get_qmt_headers(),
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("records", [])

    async def fetch_financial_income(
        self, symbol: str, start_date: str = "", end_date: str = "",
        report_type: str = "0",
    ) -> list[dict]:
        """从 QMT 获取利润表数据。"""
        from backend.core.config import get_qmt_headers
        resp = await self.client.get(
            f"{self.base}/api/financial/income",
            params={"symbol": symbol, "start_date": start_date,
                    "end_date": end_date, "report_type": report_type},
            headers=get_qmt_headers(),
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("records", [])

    async def fetch_financial_cashflow(
        self, symbol: str, start_date: str = "", end_date: str = "",
        report_type: str = "0",
    ) -> list[dict]:
        """从 QMT 获取现金流量表数据。"""
        from backend.core.config import get_qmt_headers
        resp = await self.client.get(
            f"{self.base}/api/financial/cashflow",
            params={"symbol": symbol, "start_date": start_date,
                    "end_date": end_date, "report_type": report_type},
            headers=get_qmt_headers(),
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("records", [])

    async def fetch_financial_indicators(
        self, symbol: str, start_date: str = "", end_date: str = "",
        report_type: str = "0",
    ) -> list[dict]:
        """从 QMT 获取财务指标数据。"""
        from backend.core.config import get_qmt_headers
        resp = await self.client.get(
            f"{self.base}/api/financial/indicators",
            params={"symbol": symbol, "start_date": start_date,
                    "end_date": end_date, "report_type": report_type},
            headers=get_qmt_headers(),
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("records", [])

    async def fetch_financial_all(
        self, symbol: str, start_date: str = "", end_date: str = "",
        report_type: str = "0",
    ) -> dict:
        """从 QMT 一次性获取全部财报数据。"""
        from backend.core.config import get_qmt_headers
        resp = await self.client.get(
            f"{self.base}/api/financial/all",
            params={"symbol": symbol, "start_date": start_date,
                    "end_date": end_date, "report_type": report_type},
            headers=get_qmt_headers(),
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("records", {})

    async def close(self):
        await self.client.aclose()
