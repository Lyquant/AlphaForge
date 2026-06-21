"""AKShare data source — free Chinese A-share market data."""

import logging
from typing import Optional

import pandas as pd

logger = logging.getLogger(__name__)

try:
    import akshare as ak
    HAS_AKSHARE = True
except ImportError:
    HAS_AKSHARE = False
    logger.warning("akshare not installed — AKShare source unavailable")


def get_stock_list() -> list[dict]:
    """获取沪深A股股票列表。

    Returns:
        list of dict with keys: code, name, market, list_date
    """
    if not HAS_AKSHARE:
        logger.error("akshare not available")
        return []

    try:
        # 获取沪深A股列表
        df = ak.stock_zh_a_spot_em()
        stocks = []
        for _, row in df.iterrows():
            code = str(row.get("代码", "")).strip()
            if not code:
                continue
            # Determine market
            if code.startswith("6"):
                market = "SH"
                full_code = f"{code}.SH"
            elif code.startswith(("0", "3")):
                market = "SZ"
                full_code = f"{code}.SZ"
            elif code.startswith("8"):
                market = "BJ"
                full_code = f"{code}.BJ"
            else:
                continue

            stocks.append({
                "code": full_code,
                "name": str(row.get("名称", "")),
                "market": market,
                "list_date": None,  # AKShare spot data doesn't include list date
            })

        logger.info(f"AKShare: got {len(stocks)} stocks")
        return stocks
    except Exception as e:
        logger.error(f"AKShare get_stock_list failed: {e}")
        return []


def get_daily_bars(
    symbol: str,
    start_date: str,
    end_date: str,
    adjust: str = "qfq",
) -> list[dict]:
    """获取日线 OHLCV 数据。

    Args:
        symbol: 股票代码，如 '000001.SZ'
        start_date: 开始日期，格式 YYYYMMDD
        end_date: 结束日期，格式 YYYYMMDD
        adjust: 复权类型，'qfq'=前复权, 'hfq'=后复权, ''=不复权

    Returns:
        list of dict with keys: symbol, datetime, open, high, low, close, volume, amount
    """
    if not HAS_AKSHARE:
        return []

    # Convert symbol format: 000001.SZ -> 000001
    code = symbol.split(".")[0] if "." in symbol else symbol

    try:
        df = ak.stock_zh_a_hist(
            symbol=code,
            period="daily",
            start_date=start_date,
            end_date=end_date,
            adjust=adjust,
        )

        if df is None or df.empty:
            return []

        bars = []
        for _, row in df.iterrows():
            bar = {
                "symbol": symbol,
                "datetime": str(row.get("日期", ""))[:10],
                "open": float(row.get("开盘", 0)),
                "high": float(row.get("最高", 0)),
                "low": float(row.get("最低", 0)),
                "close": float(row.get("收盘", 0)),
                "volume": float(row.get("成交量", 0)),
                "amount": float(row.get("成交额", 0)),
            }
            if bar["close"] > 0:
                bars.append(bar)

        logger.info(f"AKShare: got {len(bars)} bars for {symbol}")
        return bars
    except Exception as e:
        logger.error(f"AKShare get_daily_bars({symbol}) failed: {e}")
        return []


def get_stock_status() -> list[dict]:
    """获取股票状态（用于 stock_status 表）。

    Returns:
        list of dict with keys: code, name, market, is_trading, is_st, is_suspended
    """
    if not HAS_AKSHARE:
        return []

    try:
        df = ak.stock_zh_a_spot_em()
        stocks = []
        for _, row in df.iterrows():
            code = str(row.get("代码", "")).strip()
            name = str(row.get("名称", ""))
            if not code:
                continue

            # Determine market
            if code.startswith("6"):
                full_code = f"{code}.SH"
            elif code.startswith(("0", "3")):
                full_code = f"{code}.SZ"
            elif code.startswith("8"):
                full_code = f"{code}.BJ"
            else:
                continue

            # Check ST status from name
            is_st = "ST" in name.upper()

            stocks.append({
                "code": full_code,
                "name": name,
                "market": full_code.split(".")[1],
                "industry": None,
                "list_date": None,
                "delist_date": None,
                "is_trading": True,  # If in spot data, it's trading
                "is_st": is_st,
                "is_suspended": False,
            })

        logger.info(f"AKShare: got status for {len(stocks)} stocks")
        return stocks
    except Exception as e:
        logger.error(f"AKShare get_stock_status failed: {e}")
        return []


def get_financial_data(symbol: str) -> dict:
    """获取单个股票的财务数据（资产负债表、利润表、现金流量表、财务指标）。

    Args:
        symbol: 股票代码，如 '000001.SZ'

    Returns:
        dict with keys: balance_sheet, income_statement, cash_flow, indicators
    """
    if not HAS_AKSHARE:
        return {}

    # Convert symbol format: 000001.SZ -> 000001
    code = symbol.split(".")[0] if "." in symbol else symbol

    result = {
        "balance_sheet": [],
        "income_statement": [],
        "cash_flow": [],
        "indicators": [],
    }

    try:
        # 资产负债表 - use stock_financial_report_sina
        try:
            df = ak.stock_financial_report_sina(stock=code, symbol='资产负债表')
            if df is not None and not df.empty:
                result["balance_sheet"] = df.to_dict(orient="records")
                logger.info(f"AKShare: got {len(df)} balance sheet records for {symbol}")
        except Exception as e:
            logger.debug(f"AKShare balance_sheet failed for {symbol}: {e}")

        # 利润表 - use stock_financial_report_sina
        try:
            df = ak.stock_financial_report_sina(stock=code, symbol='利润表')
            if df is not None and not df.empty:
                result["income_statement"] = df.to_dict(orient="records")
                logger.info(f"AKShare: got {len(df)} income statement records for {symbol}")
        except Exception as e:
            logger.debug(f"AKShare income_statement failed for {symbol}: {e}")

        # 现金流量表 - use stock_financial_report_sina
        try:
            df = ak.stock_financial_report_sina(stock=code, symbol='现金流量表')
            if df is not None and not df.empty:
                result["cash_flow"] = df.to_dict(orient="records")
                logger.info(f"AKShare: got {len(df)} cash flow records for {symbol}")
        except Exception as e:
            logger.debug(f"AKShare cash_flow failed for {symbol}: {e}")

        # 财务指标 - use stock_financial_analysis_indicator_em
        try:
            df = ak.stock_financial_analysis_indicator_em(symbol=code)
            if df is not None and not df.empty:
                result["indicators"] = df.to_dict(orient="records")
                logger.info(f"AKShare: got {len(df)} financial indicators for {symbol}")
        except Exception as e:
            logger.debug(f"AKShare indicators failed for {symbol}: {e}")

    except Exception as e:
        logger.error(f"AKShare get_financial_data failed for {symbol}: {e}")

    return result


def get_financial_data_batch(symbols: list[str]) -> dict[str, dict]:
    """批量获取多个股票的财务数据。

    Args:
        symbols: 股票代码列表

    Returns:
        dict mapping symbol to financial data
    """
    result = {}
    for i, symbol in enumerate(symbols, 1):
        if i % 10 == 0:
            logger.info(f"AKShare: fetching financial data {i}/{len(symbols)}")
        result[symbol] = get_financial_data(symbol)
    return result
