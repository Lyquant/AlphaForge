"""HistData.com free tick archives.

One ASCII file per instrument-month (``DAT_ASCII_XAUUSD_T_202610.csv``), one
line per print: ``YYYYMMDD HHMMSSmmm,bid,ask,bid_volume,ask_volume``. The
archives are sold by a third-party site, so a month needs two requests: the
month page (which carries a one-time ``tk`` token) and a POST to ``get.php``.

Timestamps are **EST (UTC-5) without DST**, as documented by the provider, so
converting to the platform's UTC convention is a fixed +5h with no seasonal
shift. Prices are spot quotes, not the venue's bar series.
"""

from __future__ import annotations

import http.cookiejar
import io
import re
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

PAGE_URL = "https://www.histdata.com/download-free-forex-data/"
DOWNLOAD_URL = "https://www.histdata.com/get.php"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
TIMEOUT = 30
DOWNLOAD_TIMEOUT = 3600
RETRIES = 5

TOKEN_RE = re.compile(r'name="tk"[^>]*value="([0-9a-f]+)"')
EST_OFFSET = timedelta(hours=5)


class HistDataError(RuntimeError):
    """The archive could not be fetched or read."""


def _request(url: str, data: bytes | None = None, referer: str = "") -> bytes:
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
    )
    headers = {"User-Agent": USER_AGENT}
    if referer:
        headers["Referer"] = referer
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            request = urllib.request.Request(url, data=data, headers=headers)
            with opener.open(request, timeout=TIMEOUT) as response:
                body: bytes = response.read()
                return body
        except (TimeoutError, OSError, ValueError) as exc:
            last = exc
            if attempt + 1 < RETRIES:
                # The host throttles bursts; a short retry just burns the quota.
                time.sleep(5 * (attempt + 1))
    raise HistDataError(f"histdata request failed: {last}")


def month_page_url(symbol: str, year: int, month: int) -> str:
    return f"{PAGE_URL}?/ascii/tick-data-quotes/{symbol.lower()}/{year}/{month}"


def _post_archive(body: bytes, referer: str) -> bytes:
    """POST the download form and return the zip.

    urllib pulls these archives at ~30 KB/s from this host while curl gets
    ~300 KB/s for the same request, so a month (29 MB) takes minutes instead of
    ~100 s. The archive is fetched with curl when it is installed.
    """
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as handle:
        path = Path(handle.name)
    try:
        result = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [
                "curl",
                "-sS",
                "--fail",
                "-m",
                str(DOWNLOAD_TIMEOUT),
                "-A",
                USER_AGENT,
                "-e",
                referer,
                "-H",
                "Expect:",
                "--data-binary",
                "@-",
                "-o",
                str(path),
                DOWNLOAD_URL,
            ],
            input=body,
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            raise HistDataError(
                f"curl failed ({result.returncode}): {result.stderr.decode()[:120]}"
            )
        return path.read_bytes()
    except FileNotFoundError:
        return _request(DOWNLOAD_URL, data=body, referer=referer)
    finally:
        path.unlink(missing_ok=True)


def fetch_month(symbol: str, year: int, month: int) -> bytes:
    """The zipped tick archive for one instrument-month."""
    page = month_page_url(symbol, year, month)
    html = _request(page).decode("utf-8", "replace")
    token = TOKEN_RE.search(html)
    if token is None:
        raise HistDataError(
            f"no download token for {symbol} {year}-{month:02d}; the month may not be published yet"
        )
    body = urllib.parse.urlencode(
        {
            "tk": token.group(1),
            "date": str(year),
            "datemonth": f"{year}{month:02d}",
            "platform": "ASCII",
            "timeframe": "T",
            "fxpair": symbol.upper(),
        }
    ).encode()
    payload = _post_archive(body, page)
    if not payload.startswith(b"PK"):
        raise HistDataError(f"{symbol} {year}-{month:02d}: the response was not a zip archive")
    return payload


def _stamp(value: str) -> datetime:
    """``20261001 000000123`` (EST) to an aware UTC datetime."""
    day, clock = value.split(" ")
    moment = datetime(
        int(day[0:4]),
        int(day[4:6]),
        int(day[6:8]),
        int(clock[0:2]),
        int(clock[2:4]),
        int(clock[4:6]),
        int(clock[6:9]) * 1000 if len(clock) >= 9 else 0,
        tzinfo=UTC,
    )
    return moment + EST_OFFSET


def parse_ticks(payload: bytes) -> Iterator[tuple[datetime, float, float, float, float]]:
    """Yield ``(ts, bid, ask, bid_volume, ask_volume)`` in UTC.

    Malformed lines are skipped rather than failing the month: the archives are
    assembled from a broker's feed and occasionally carry a zero price.
    """
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if not names:
            raise HistDataError("the archive has no CSV file")
        with archive.open(names[0]) as handle:
            for raw in io.TextIOWrapper(handle, encoding="ascii", errors="replace"):
                line = raw.strip()
                if not line:
                    continue
                parts = line.split(",")
                if len(parts) < 3:
                    continue
                try:
                    timestamp = _stamp(parts[0])
                    bid = float(parts[1])
                    ask = float(parts[2])
                except (ValueError, IndexError):
                    continue
                if bid <= 0 or ask <= 0:
                    continue
                bid_volume = float(parts[3]) if len(parts) > 3 and parts[3] else 0.0
                ask_volume = float(parts[4]) if len(parts) > 4 and parts[4] else 0.0
                yield timestamp, bid, ask, bid_volume, ask_volume


__all__ = ["HistDataError", "fetch_month", "month_page_url", "parse_ticks"]
