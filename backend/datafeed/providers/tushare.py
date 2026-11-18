"""TuShare provider — HTTP API, the fast path when a token is available.

Ported from the Qlib project's `scripts/fetch_tushare.py`. The `tushare` pip
package is deliberately not used: the service speaks the HTTP API directly so
no extra dependency is required.

Interface notes (measured):

- `daily` (whole market per trading day): no rate limit — the workhorse.
- `index_daily` (CSI300): no rate limit.
- `stock_basic`: 1 call/hour, and only returns listed stocks unless
  `list_status=D` is passed — delisted stocks need their listing date or the
  IPO-day ±44% limit rule is wrong.
- `namechange`: used to rebuild ST intervals.
- `daily_basic` / `trade_cal`: unavailable on the current token, so turnover
  is reverse-derived and the calendar is probed per weekday.
- **params must be a dict**: a string is silently ignored by the server and
  returns the last two days — looks successful but is wrong.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import time
import urllib.request
from pathlib import Path

import pandas as pd

from backend.datafeed.providers.base import ProviderStatus

logger = logging.getLogger(__name__)

CAPABILITIES = ["daily", "stock_basic", "namechange", "index_daily", "trade_cal"]

_TOKEN_FILES = ("Qlib", "AlphaGPT", "AlphaForge", "Alphagen", "factor-miner")


class TushareClient:
    """Minimal TuShare HTTP client with rate-limit backoff."""

    def __init__(self, token: str | None = None):
        self.token = token or os.environ.get("TUSHARE_TOKEN") or _token_from_files()
        if not self.token:
            raise RuntimeError(
                "TUSHARE_TOKEN not found: set the env var or add TUSHARE_TOKEN=... to "
                "~/quant/<project>/.env"
            )
        self._last: dict[str, float] = {}

    def call(
        self,
        api: str,
        params: dict | None = None,
        fields: str = "",
        min_interval: float = 0.0,
        max_rate_retries: int = 3,
    ) -> pd.DataFrame:
        body = json.dumps(
            {"api_name": api, "token": self.token, "params": params or {}, "fields": fields}
        )
        req = urllib.request.Request(
            "http://api.tushare.pro", data=body.encode(), headers={"Content-Type": "application/json"}
        )
        wait = self._last.get(api, 0.0) + min_interval - time.time()
        if wait > 0:
            time.sleep(wait)
        rate_tries = 0
        for attempt in range(40):
            try:
                r = json.load(urllib.request.urlopen(req, timeout=120))
            except Exception:
                if attempt == 39:
                    raise
                time.sleep(10)
                continue
            if r.get("code") == 0:
                self._last[api] = time.time()
                d = r["data"]
                if not d or not d.get("items"):
                    return pd.DataFrame(columns=d["fields"] if d else [])
                return pd.DataFrame(d["items"], columns=d["fields"])
            msg = str(r.get("msg"))
            if "频率超限" in msg and rate_tries < max_rate_retries:
                rate_tries += 1
                self._last[api] = time.time()
                logger.warning("%s rate limited, retrying in 65s (%d)", api, rate_tries)
                time.sleep(65)
                continue
            raise RuntimeError(f"{api}: {msg}")
        raise RuntimeError(f"{api}: retries exhausted")


def _token_from_files() -> str | None:
    """Find TUSHARE_TOKEN: env var first, then sibling project .env files."""
    for project in _TOKEN_FILES:
        path = Path.home() / "quant" / project / ".env"
        if not path.exists():
            continue
        try:
            for line in path.read_text().splitlines():
                line = line.strip()
                if line.startswith("TUSHARE_TOKEN="):
                    token = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if token:
                        return token
        except OSError:
            continue
    return None


def trading_days(client: TushareClient, start: str, end: str) -> list[str]:
    """Trading days in the window (YYYYMMDD), probed per weekday."""
    d0 = dt.date(int(start[:4]), int(start[4:6]), int(start[6:8]))
    d1 = dt.date(int(end[:4]), int(end[4:6]), int(end[6:8]))
    days = []
    d = d0
    while d <= d1:
        if d.weekday() < 5:
            ds = d.strftime("%Y%m%d")
            if len(client.call("daily", {"trade_date": ds})):
                days.append(ds)
        d += dt.timedelta(days=1)
    return days


class TushareProvider:
    """TuShare adapter exposed through the provider protocol."""

    name = "tushare"
    label = "TuShare"

    def __init__(self, token: str | None = None) -> None:
        self._token = token or os.environ.get("TUSHARE_TOKEN") or _token_from_files()
        self._last_error = ""

    def _client(self) -> TushareClient:
        return TushareClient(self._token)

    def capabilities(self) -> list[str]:
        return list(CAPABILITIES)

    def status(self) -> ProviderStatus:
        return ProviderStatus(
            name=self.name,
            label=self.label,
            installed=True,
            configured=bool(self._token),
            detail=(
                "token found; whole-market daily bars, no rate limit"
                if self._token
                else "TUSHARE_TOKEN not configured"
            ),
            last_error=self._last_error,
            capabilities=self.capabilities(),
        )

    def fetch_daily(self, start: str, end: str, symbols: list[str] | None = None) -> pd.DataFrame:
        client = self._client()
        days = trading_days(client, start, end)
        frames = []
        try:
            for day in days:
                df = client.call("daily", {"trade_date": day})
                if len(df):
                    frames.append(df)
        except Exception as exc:
            self._last_error = str(exc)
            raise
        if not frames:
            return pd.DataFrame()
        return pd.concat(frames, ignore_index=True)

    def fetch_stock_basic(self) -> pd.DataFrame:
        client = self._client()
        frames = []
        for status in ("L", "D", "P"):
            try:
                df = client.call(
                    "stock_basic",
                    {"list_status": status},
                    "ts_code,symbol,name,area,industry,list_date,"
                    "delist_date,float_share,total_share",
                    max_rate_retries=1,
                )
                if len(df):
                    frames.append(df)
            except Exception as exc:
                logger.warning("stock_basic(%s) unavailable: %s", status, str(exc)[:120])
        if not frames:
            return pd.DataFrame()
        return pd.concat(frames, ignore_index=True).drop_duplicates("ts_code")

    def fetch_namechange(self) -> pd.DataFrame:
        client = self._client()
        return client.call("namechange", {}, "ts_code,name,start_date,end_date,change_reason")

    def fetch_index_daily(self, start: str, end: str, code: str = "000300.SH") -> pd.DataFrame:
        client = self._client()
        frames = []
        for day in trading_days(client, start, end):
            df = client.call("index_daily", {"ts_code": code, "trade_date": day})
            if len(df):
                frames.append(df)
        if not frames:
            return pd.DataFrame()
        return pd.concat(frames, ignore_index=True)

    def fetch_trade_cal(self, start: str, end: str) -> pd.DataFrame:
        client = self._client()
        try:
            df = client.call("trade_cal", {"start_date": start, "end_date": end})
        except Exception as exc:
            self._last_error = str(exc)
            raise
        if not len(df):
            days = trading_days(client, start, end)
            return pd.DataFrame({"cal_date": days, "is_open": 1, "exchange": "SSE"})
        return df


__all__ = ["TushareClient", "TushareProvider", "trading_days"]
