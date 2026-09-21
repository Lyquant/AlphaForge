"""xtquant SDK wrapper — 行情+交易接口封装。

依赖 xtquant SDK，仅在 Windows 环境运行。
所有方法在 xtquant 不可用时优雅降级。
"""

import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import datetime
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# 延迟导入 xtquant
_xtdata = None
_xt_available = False

# 线程池用于超时保护 — xtdata 的 C 接口可能无限阻塞
_xt_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="xtdata")

try:
    from xtquant import xtdata as _xtdata
    _xt_available = True
    logger.info("xtquant SDK loaded successfully")
except ImportError:
    logger.warning("xtquant SDK not available — running in stub mode (non-Windows)")


def _date_to_xt(s: str) -> str:
    """Convert YYYY-MM-DD or YYYYMMDD to YYYYMMDD."""
    return s.replace("-", "")


def _xt_date_to_iso(s: str) -> str:
    """Convert xtquant date string (YYYYMMDD or YYYYMMDDHHMMSS) to ISO-like format."""
    if len(s) == 8:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    if len(s) >= 14:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}:{s[12:14]}"
    return s


def _call_with_timeout(fn, timeout=30, default=None):
    """调用 xtdata 函数，带超时保护，防止 C 扩展接口无限阻塞。"""
    future = _xt_executor.submit(fn)
    try:
        return future.result(timeout=timeout)
    except TimeoutError:
        logger.warning(f"xtdata call timed out after {timeout}s")
        return default
    except Exception as e:
        logger.warning(f"xtdata call failed: {e}")
        return default


class XtDataWrapper:
    """xtquant xtdata 模块封装，提供统一的行情数据接口。"""

    def __init__(self):
        self.connected = False

    def connect(self) -> bool:
        """连接到 MiniQMT 实例并验证数据中心服务可用。

        xtdata 的 C 库自带客户端组件，在 import 时自动尝试连接本地
        MiniQMT 的数据中心（默认地址 127.0.0.1:58610）。
        这里通过一个实际的 API 调用来验证连接是否成功。
        """
        if not _xt_available:
            logger.warning("xtquant not available, skipping connect")
            self.connected = False
            return False
        try:
            # 尝试获取板块列表来验证数据中心连接（超时 10 秒）
            codes = _xtdata.get_stock_list_in_sector("沪深A股")
            if codes is not None and len(codes) > 0:
                self.connected = True
                logger.info(f"XtDataWrapper: connected to MiniQMT ({len(codes)} stocks)")
                return True
            else:
                # codes 不为 None 但为空数据，可能服务正在初始化
                logger.warning("XtDataWrapper: MiniQMT connected but no stock data (stub mode)")
                self.connected = True  # 已连接但暂无数据
                return True
        except Exception as e:
            logger.error(f"XtDataWrapper: MiniQMT connection failed — {e}")
            self.connected = False
            return False

    @staticmethod
    def _normalize_code(code: str) -> str:
        """Normalize stock code to XXXXXX.SH/SZ format required by xtquant.

        xtquant APIs require the exchange suffix. Codes without suffix are normalized:
        - 6xxxxx → SH (Shanghai)
        - 0xxxxx / 3xxxxx → SZ (Shenzhen)
        """
        code = str(code).strip()
        if "." in code:
            return code.upper()
        # Pad to 6 digits
        code = code.zfill(6)
        if code.startswith("6"):
            return f"{code}.SH"
        return f"{code}.SZ"

    def get_stock_list(self, sector: str = "沪深A股") -> list[dict]:
        """获取指定板块的股票列表。

        Args:
            sector: 板块名称，如 '沪深A股', '上证50', '沪深300' 等

        Returns:
            list of dict, each with keys: code, name, market, industry, list_date
        """
        if not _xt_available or not self.connected:
            logger.warning("get_stock_list: xtquant not available")
            return []

        try:
            codes = _xtdata.get_stock_list_in_sector(sector)
            if not codes:
                logger.warning(f"get_stock_list: no stocks in sector '{sector}'")
                return []

            stocks = []
            for raw_code in codes:
                try:
                    code = self._normalize_code(str(raw_code))
                    detail = _xtdata.get_instrument_detail(code)
                    if detail:
                        exchange = "SH" if ".SH" in code else "SZ"
                        stock = {
                            "code": code,
                            "name": str(detail.get("InstrumentName", "")),
                            "market": exchange,
                            "industry": str(detail.get("IndustryName", "")) or None,
                            "list_date": _xt_date_to_iso(str(detail.get("OpenDate", ""))) if detail.get("OpenDate") else None,
                        }
                        stocks.append(stock)
                except Exception as e:
                    logger.debug(f"Failed to get detail for {raw_code}: {e}")
                    continue

            logger.info(f"Got {len(stocks)} stocks from sector '{sector}' ({len(codes)} raw codes)")
            return stocks
        except Exception as e:
            logger.error(f"get_stock_list failed: {e}")
            return []

    def get_stock_status(self) -> list[dict]:
        """获取全量A股交易状态（上市/退市/ST/停牌）。

        Returns:
            list of dict with keys: code, name, market, industry,
            list_date, delist_date, is_trading, is_st, is_suspended
        """
        if not _xt_available or not self.connected:
            logger.warning("get_stock_status: xtquant not available")
            return []

        try:
            codes = _xtdata.get_stock_list_in_sector("沪深A股")
            if not codes:
                logger.warning("get_stock_status: no stocks in sector")
                return []

            result = []
            for raw_code in codes:
                try:
                    code = self._normalize_code(str(raw_code))
                    detail = _xtdata.get_instrument_detail(code)
                    if not detail:
                        continue

                    name = str(detail.get("InstrumentName", ""))
                    expire = detail.get("ExpireDate", 99999999)
                    # ExpireDate: 99999999 = 上市中, 具体日期 = 退市/到期
                    is_delisted = isinstance(expire, (int, float)) and expire < 99999999

                    inst_status = detail.get("InstrumentStatus", 0)
                    # InstrumentStatus: <=0 正常交易, >=1 停牌天数
                    is_suspended = isinstance(inst_status, (int, float)) and inst_status > 0

                    # 沪深A股板块中的股票默认可交易
                    is_trading = not is_delisted and not is_suspended

                    result.append({
                        "code": code,
                        "name": name,
                        "market": "SH" if ".SH" in code else "SZ",
                        "industry": str(detail.get("IndustryName", "")) or None,
                        "list_date": _xt_date_to_iso(str(detail.get("OpenDate", ""))) if detail.get("OpenDate") else None,
                        "delist_date": _xt_date_to_iso(str(expire)) if is_delisted else None,
                        "is_trading": is_trading,
                        "is_st": "ST" in name.upper(),
                        "is_suspended": is_suspended,
                    })
                except Exception as e:
                    logger.debug(f"Failed to get status for {raw_code}: {e}")
                    continue

            logger.info(f"Got stock status for {len(result)} stocks")
            return result
        except Exception as e:
            logger.error(f"get_stock_status failed: {e}")
            return []

    def download_sector_data(self) -> dict:
        """触发板块数据下载并刷新股票列表，所有 xtdata 调用带超时保护。"""
        if not _xt_available:
            return {"error": "xtquant not available", "_xt_available": _xt_available}
        if not self.connected:
            return {"error": "not connected", "connected": self.connected}

        results = {"_xt_available": _xt_available, "connected": self.connected}

        try:
            codes_before = _call_with_timeout(
                lambda: _xtdata.get_stock_list_in_sector("沪深A股"),
                timeout=10,
            )
            results["before_count"] = len(codes_before) if codes_before else 0
        except Exception as e:
            results["before_error"] = str(e)

        try:
            if hasattr(_xtdata, "download_sector_data"):
                logger.info("Calling _xtdata.download_sector_data()...")
                _call_with_timeout(
                    lambda: _xtdata.download_sector_data(),
                    timeout=60,
                )
                results["sector_downloaded"] = True
            else:
                results["no_download_method"] = True
        except Exception as e:
            results["sector_error"] = str(e)

        try:
            if hasattr(_xtdata, "reset_market_stock_list"):
                _call_with_timeout(
                    lambda: _xtdata.reset_market_stock_list(),
                    timeout=10,
                )
                results["stock_list_reset"] = True
        except Exception as e:
            results["reset_error"] = str(e)

        try:
            codes_after = _call_with_timeout(
                lambda: _xtdata.get_stock_list_in_sector("沪深A股"),
                timeout=10,
            )
            results["after_count"] = len(codes_after) if codes_after else 0
        except Exception as e:
            results["after_error"] = str(e)

        return results

    def get_daily(
        self,
        symbol: str,
        start_date: str,
        end_date: str,
        adjust: str = "none",
        max_retries: int = 3,
    ) -> list[dict]:
        """获取日线 OHLCV 数据。

        Args:
            symbol: 股票代码，如 '000001.SZ'
            start_date: 开始日期，格式 YYYY-MM-DD 或 YYYYMMDD
            end_date: 结束日期
            adjust: 复权类型，'none' / 'front' (前复权) / 'back' (后复权)
            max_retries: 最大重试次数

        Returns:
            list of dict with keys: symbol, datetime, open, high, low, close, volume, amount
        """
        if not _xt_available or not self.connected:
            logger.warning(f"get_daily({symbol}): xtquant not available")
            return []

        sd = _date_to_xt(start_date)
        ed = _date_to_xt(end_date)
        symbol = self._normalize_code(symbol)

        for attempt in range(max_retries):
            try:
                # 先下载数据（确保本地有缓存）— 带超时保护
                _call_with_timeout(
                    lambda: _xtdata.download_history_data(symbol, period="1d", start_time=sd, end_time=ed),
                    timeout=60,
                )

                # 获取数据
                data = _xtdata.get_market_data(
                    stock_list=[symbol],
                    period="1d",
                    start_time=sd,
                    end_time=ed,
                    dividend_type=adjust,
                )

                # Log diagnostic info for debugging empty data
                import pandas as _pd
                if isinstance(data, dict) and "close" in data:
                    close_df = data.get("close")
                    if isinstance(close_df, _pd.DataFrame):
                        logger.info(
                            f"xtquant data for {symbol}: "
                            f"shape={close_df.shape}, index={list(close_df.index)}, cols={list(close_df.columns)[:5]}"
                        )

                bars = self._df_to_bars(symbol, data)
                logger.info(f"get_daily({symbol}): got {len(bars)} bars")
                return bars
            except Exception as e:
                logger.warning(f"get_daily({symbol}) attempt {attempt + 1} failed: {e}")
                if attempt < max_retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    logger.error(f"get_daily({symbol}) failed after {max_retries} retries")
                    return []

        return []

    def get_minute(
        self,
        symbol: str,
        period: str = "5m",
        start_date: str = "",
        end_date: str = "",
        adjust: str = "none",
        max_retries: int = 3,
    ) -> list[dict]:
        """获取分钟线 OHLCV 数据。

        Args:
            symbol: 股票代码
            period: 周期，'1m', '5m', '15m', '30m', '60m'
            start_date: 开始日期
            end_date: 结束日期
            adjust: 复权类型

        Returns:
            list of dict (same as get_daily)
        """
        if not _xt_available or not self.connected:
            logger.warning(f"get_minute({symbol}): xtquant not available")
            return []

        sd = _date_to_xt(start_date) if start_date else ""
        ed = _date_to_xt(end_date) if end_date else ""
        symbol = self._normalize_code(symbol)

        # Map period to xtquant format
        period_map = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "60m": "60m"}
        xt_period = period_map.get(period, "5m")

        for attempt in range(max_retries):
            try:
                _call_with_timeout(
                    lambda: _xtdata.download_history_data(symbol, period=xt_period, start_time=sd, end_time=ed),
                    timeout=60,
                )

                data = _xtdata.get_market_data(
                    stock_list=[symbol],
                    period=xt_period,
                    start_time=sd,
                    end_time=ed,
                    dividend_type=adjust,
                )

                bars = self._df_to_bars(symbol, data)
                logger.info(f"get_minute({symbol}, {period}): got {len(bars)} bars")
                return bars
            except Exception as e:
                logger.warning(f"get_minute({symbol}) attempt {attempt + 1} failed: {e}")
                if attempt < max_retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    logger.error(f"get_minute({symbol}) failed after {max_retries} retries")
                    return []

        return []

    def get_tick(self, symbols: list[str]) -> dict:
        """获取实时 Tick 数据。

        Args:
            symbols: 股票代码列表

        Returns:
            dict: {symbol: tick_data_dict}
        """
        if not _xt_available or not self.connected:
            return {}

        try:
            return _xtdata.get_full_tick(symbols)
        except Exception as e:
            logger.error(f"get_tick failed: {e}")
            return {}

    def get_tick_history(
        self,
        symbol: str,
        start_date: str = "",
        end_date: str = "",
        max_retries: int = 3,
    ) -> list[dict]:
        """获取历史 Tick 数据。

        Args:
            symbol: 股票代码
            start_date: 开始日期 YYYYMMDD
            end_date: 结束日期 YYYYMMDD

        Returns:
            list of tick dicts
        """
        if not _xt_available or not self.connected:
            return []

        sd = _date_to_xt(start_date) if start_date else ""
        ed = _date_to_xt(end_date) if end_date else ""
        symbol = self._normalize_code(symbol)

        for attempt in range(max_retries):
            try:
                _xtdata.download_history_data(
                    symbol, period="tick", start_time=sd, end_time=ed,
                )
                data = _xtdata.get_market_data(
                    stock_list=[symbol],
                    period="tick",
                    start_time=sd,
                    end_time=ed,
                    dividend_type="none",
                )
                bars = self._df_to_bars(symbol, data)
                logger.info(f"get_tick_history({symbol}): got {len(bars)} ticks")
                return bars
            except Exception as e:
                logger.warning(f"get_tick_history({symbol}) attempt {attempt + 1} failed: {e}")
                if attempt < max_retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    logger.error(f"get_tick_history({symbol}) failed")
                    return []
        return []

    def get_instrument_detail(self, symbol: str) -> Optional[dict]:
        """获取股票基本信息。

        Args:
            symbol: 股票代码，如 '000001.SZ'

        Returns:
            dict with InstrumentName, IndustryName, OpenDate, etc.
        """
        if not _xt_available or not self.connected:
            return None
        symbol = self._normalize_code(symbol)
        try:
            return _xtdata.get_instrument_detail(symbol)
        except Exception as e:
            logger.error(f"get_instrument_detail({symbol}): {e}")
            return None

    def subscribe_realtime(
        self,
        symbols: list[str],
        period: str = "1d",
        callback: Optional[Callable] = None,
    ) -> None:
        """订阅实时行情。

        Args:
            symbols: 股票代码列表
            period: 周期
            callback: 数据到达时的回调函数
        """
        if not _xt_available or not self.connected:
            logger.warning("subscribe_realtime: xtquant not available")
            return

        try:
            _xtdata.subscribe_quote(symbols, period=period, callback=callback)
            logger.info(f"Subscribed realtime quotes for {len(symbols)} symbols")
        except Exception as e:
            logger.error(f"subscribe_realtime failed: {e}")

    # ── Financial data methods ─────────────────────────────────────────

    def get_financial_data(
        self,
        symbol: str,
        tables: list[str] | None = None,
        start_date: str = "",
        end_date: str = "",
        report_type: str = "0",
    ) -> dict[str, list[dict]]:
        """获取财报数据（资产负债表/利润表/现金流量表/财务指标）。

        Args:
            symbol: 股票代码，如 '000001.SZ'
            tables: 表名列表，默认全量 ['BalanceSheet','Income','CashFlow','FinancialIndicator']
            start_date: 开始日期 YYYYMMDD
            end_date: 结束日期 YYYYMMDD
            report_type: '0'=年报, '1'=一季报, '2'=中报, '3'=三季报, '0123'=全部

        Returns:
            dict: {table_name: [record_dict, ...]}
        """
        if not _xt_available or not self.connected:
            logger.warning(f"get_financial_data({symbol}): xtquant not available")
            return {}

        if tables is None:
            tables = ["BalanceSheet", "Income", "CashFlow", "FinancialIndicator"]

        symbol = self._normalize_code(symbol)
        sd = _date_to_xt(start_date) if start_date else "20100101"
        ed = _date_to_xt(end_date) if end_date else ""

        try:
            # Download financial data first (like daily data pattern)
            if hasattr(_xtdata, "download_financial_data"):
                _xtdata.download_financial_data(
                    [symbol], tables, start_time=sd, end_time=ed,
                )

            result = _xtdata.get_financial_data(
                [symbol],
                tables,
                start_time=sd,
                end_time=ed,
                report_type=report_type,
            )
        except Exception as e:
            logger.error(f"get_financial_data({symbol}): {e}")
            return {}

        if not result or symbol not in result:
            logger.warning(f"get_financial_data({symbol}): no data returned")
            return {}

        # xtquant returns {symbol: {table_name: DataFrame_or_list, ...}}
        raw = result[symbol]
        out: dict[str, list[dict]] = {}

        for table in tables:
            table_data = raw.get(table, [])
            # Handle both DataFrame and list: skip if empty
            if table_data is None:
                continue
            if hasattr(table_data, "empty") and table_data.empty:
                continue
            if isinstance(table_data, (list, tuple)) and not table_data:
                continue
            # xtquant returns list of dicts or a DataFrame
            if hasattr(table_data, "to_dict"):
                records = table_data.to_dict(orient="records")
            elif isinstance(table_data, list):
                records = table_data
            else:
                records = []
            out[table] = records

        logger.info(f"get_financial_data({symbol}): got {len(out)} tables "
                     f"({', '.join(f'{t}={len(r)}' for t, r in out.items())})")
        return out

    def get_balance_sheet(
        self,
        symbol: str,
        start_date: str = "",
        end_date: str = "",
        report_type: str = "0",
    ) -> list[dict]:
        """获取资产负债表数据。"""
        result = self.get_financial_data(symbol, ["BalanceSheet"], start_date, end_date, report_type)
        return result.get("BalanceSheet", [])

    def get_income_statement(
        self,
        symbol: str,
        start_date: str = "",
        end_date: str = "",
        report_type: str = "0",
    ) -> list[dict]:
        """获取利润表数据。"""
        result = self.get_financial_data(symbol, ["Income"], start_date, end_date, report_type)
        return result.get("Income", [])

    def get_cash_flow(
        self,
        symbol: str,
        start_date: str = "",
        end_date: str = "",
        report_type: str = "0",
    ) -> list[dict]:
        """获取现金流量表数据。"""
        result = self.get_financial_data(symbol, ["CashFlow"], start_date, end_date, report_type)
        return result.get("CashFlow", [])

    def get_financial_indicators(
        self,
        symbol: str,
        start_date: str = "",
        end_date: str = "",
        report_type: str = "0",
    ) -> list[dict]:
        """获取财务指标数据（ROE/ROA/毛利率等）。"""
        result = self.get_financial_data(symbol, ["FinancialIndicator"], start_date, end_date, report_type)
        return result.get("FinancialIndicator", [])

    @staticmethod
    def _df_to_bars(symbol: str, data) -> list[dict]:
        """将 xtquant get_market_data 返回的 dict 转换为 Bar 列表。

        xtquant 返回格式:
          {'close': DataFrame, 'open': DataFrame, ...}
          每个 DataFrame: index=stock_code, columns=dates (int or str YYYYMMDD)
        """
        import pandas as pd

        if data is None or not isinstance(data, dict):
            return []

        # Verify required fields exist
        required_fields = ("open", "high", "low", "close", "volume")
        missing = [f for f in required_fields if f not in data or not isinstance(data[f], pd.DataFrame)]
        if missing:
            logger.warning(f"_df_to_bars: missing fields {missing} in xtquant response for {symbol}")
            return []

        close_df = data["close"]
        if close_df.empty:
            return []

        # Get dates from close DataFrame columns — keep original type for lookup
        date_cols = close_df.columns.tolist()
        dates_str = [str(c).strip() for c in date_cols]

        # Get the actual stock code from the DataFrame index
        actual_index = None
        for idx in close_df.index.tolist():
            idx_str = str(idx)
            if symbol in idx_str or idx_str in symbol:
                actual_index = idx
                break
        if actual_index is None:
            actual_index = close_df.index[0]
            logger.debug(f"_df_to_bars: symbol {symbol} not found in index, using {actual_index}")

        bars = []
        for i, date_str in enumerate(dates_str):
            try:
                col_key = date_cols[i]  # use original column value (str or int)

                if actual_index not in close_df.index:
                    continue
                close_val = close_df.loc[actual_index, col_key]
                if pd.isna(close_val):
                    continue

                bar = {
                    "symbol": symbol,
                    "datetime": _xt_date_to_iso(date_str),
                    "open": float(data["open"].loc[actual_index, col_key]),
                    "high": float(data["high"].loc[actual_index, col_key]),
                    "low": float(data["low"].loc[actual_index, col_key]),
                    "close": float(close_val),
                    "volume": float(data["volume"].loc[actual_index, col_key]),
                    "amount": float(data["amount"].loc[actual_index, col_key]) if "amount" in data and isinstance(data["amount"], pd.DataFrame) else 0,
                }
                if bar["close"] > 0 or bar["volume"] > 0:
                    bars.append(bar)
            except (KeyError, ValueError, TypeError):
                continue

        return bars
