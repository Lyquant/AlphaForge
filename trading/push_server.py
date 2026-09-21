"""Trading HTTP Server — multi-account trading interface.

Endpoints:
    GET  /api/history/daily    — Historical daily bars
    GET  /api/history/minute   — Historical minute bars
    GET  /api/history/universe — Stock universe
    GET  /api/trading/accounts — List all configured accounts
    GET  /api/trading/positions — Positions (filter by ?account_id=)
    GET  /api/trading/orders   — Orders (filter by ?account_id=&limit=)
    GET  /api/trading/account  — Account overview (filter by ?account_id=)
    GET  /api/trading/paper    — Paper trading data
    POST /api/strategy/deploy  — Deploy strategy to accounts
    GET  /api/strategies       — Deployed strategies (filter by ?account_id=)
    GET  /api/signals          — Signal history (filter by ?account_id=)
"""

import asyncio
import hmac
import logging
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from trading.config import DEFAULT_SECTOR, TRADING_API_TOKEN
from trading.xtquant_wrapper import XtDataWrapper, _xtdata

logger = logging.getLogger(__name__)

app = FastAPI(title="AlphaForge Trading Server")

# ---------------------------------------------------------------------------
# Initialize components (set by server.py)
# ---------------------------------------------------------------------------
xt = XtDataWrapper()
engine_manager = None  # EngineManager instance, set by server.py

# ---------------------------------------------------------------------------
# API token middleware — JWT + legacy X-Api-Token
# ---------------------------------------------------------------------------

def _verify_trading_jwt(token: str) -> bool:
    """Verify a JWT token from the backend. Uses same signing secret as backend auth."""
    import os, time
    auth_secret = os.environ.get("ALPHAFORGE_AUTH_SECRET") or os.environ.get("TRADING_SECRET")
    if not auth_secret:
        return False
    try:
        from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
        s = URLSafeTimedSerializer(auth_secret, salt="alphaforge-auth-token")
        payload = s.loads(token, max_age=7 * 24 * 3600)  # 7-day serializer window
        if payload.get("exp", 0) < time.time():  # then check 24h exp
            return False
        return True
    except (BadSignature, SignatureExpired, Exception):
        return False


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    """Accept JWT Bearer token (new auth) or legacy X-Api-Token."""
    if request.url.path in ("/health", "/docs", "/openapi.json", "/redoc"):
        return await call_next(request)
    if request.url.path.startswith("/api/trading/auth/"):
        return await call_next(request)
    if not TRADING_API_TOKEN:
        return JSONResponse(status_code=503, content={"detail": "Service not configured"})

    # Try JWT Bearer token first
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        if _verify_trading_jwt(auth_header[7:]):
            return await call_next(request)

    # Fall back to legacy X-Api-Token
    header = request.headers.get("X-Api-Token", "")
    if hmac.compare_digest(header, TRADING_API_TOKEN):
        return await call_next(request)

    return JSONResponse(status_code=401, content={"detail": "Unauthorized"})





# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class HistoryQuery(BaseModel):
    symbol: str
    start_date: str
    end_date: str
    adjust: str = "none"


class MinuteQuery(BaseModel):
    symbol: str
    period: str = "5m"
    start_date: str = ""
    end_date: str = ""
    adjust: str = "none"


class UniverseQuery(BaseModel):
    sector: str = DEFAULT_SECTOR


# ---------------------------------------------------------------------------
# History pull endpoints (AlphaForge → QMT)
# ---------------------------------------------------------------------------

@app.get("/api/history/daily")
async def get_daily(
    symbol: str = Query(..., description="股票代码，如 000001.SZ"),
    start_date: str = Query("", description="开始日期 YYYY-MM-DD"),
    end_date: str = Query("", description="结束日期 YYYY-MM-DD"),
    count: int = Query(0, description="返回条数（0=按日期范围）"),
    adjust: str = Query("none", description="复权类型: none/front/back"),
):
    """服务端拉取历史日线数据。"""
    # If count is provided without dates, compute date range
    if count > 0 and not start_date:
        end_dt = datetime.now()
        start_dt = end_dt - timedelta(days=count * 2)  # buffer for non-trading days
        start_date = start_dt.strftime("%Y-%m-%d")
    if not end_date:
        end_date = datetime.now().strftime("%Y-%m-%d")

    bars = await asyncio.to_thread(xt.get_daily, symbol, start_date, end_date, adjust)
    if not bars:
        logger.warning(f"No daily bars returned for {symbol} {start_date}~{end_date}")
    # Apply count limit
    if count > 0:
        bars = bars[-count:]
    return {"symbol": symbol, "freq": "daily", "bars": bars, "count": len(bars)}


@app.get("/api/history/minute")
async def get_minute(
    symbol: str = Query(...),
    period: str = Query("5m"),
    start_date: str = Query(""),
    end_date: str = Query(""),
    count: int = Query(0),
    adjust: str = Query("none"),
):
    """服务端拉取历史分钟线数据。"""
    # If count is provided without dates, compute date range
    if count > 0 and not start_date:
        end_dt = datetime.now()
        start_dt = end_dt - timedelta(days=max(count, 5))
        start_date = start_dt.strftime("%Y-%m-%d")
    if not end_date:
        end_date = datetime.now().strftime("%Y-%m-%d")

    bars = await asyncio.to_thread(xt.get_minute, symbol, period, start_date, end_date, adjust)
    if count > 0:
        bars = bars[-count:]
    return {"symbol": symbol, "freq": period, "bars": bars, "count": len(bars)}


@app.get("/api/history/universe")
async def get_universe(sector: str = Query(DEFAULT_SECTOR)):
    """获取指定板块的股票列表。"""
    stocks = await asyncio.to_thread(xt.get_stock_list, sector)
    return {"stocks": stocks, "total": len(stocks)}


@app.get("/api/history/sectors")
async def list_sectors():
    """返回 QMT 支持的常见板块列表。"""
    sectors = [
        {"name": "沪深A股", "label": "A-Share All"},
        {"name": "上证A股", "label": "SSE A-Share"},
        {"name": "深证A股", "label": "SZSE A-Share"},
        {"name": "上证50", "label": "SSE 50"},
        {"name": "沪深300", "label": "CSI 300"},
        {"name": "中证500", "label": "CSI 500"},
        {"name": "中证1000", "label": "CSI 1000"},
        {"name": "创业板", "label": "ChiNext"},
        {"name": "科创板", "label": "STAR Market"},
        {"name": "北交所", "label": "BSE"},
    ]
    return {"sectors": sectors, "total": len(sectors)}


@app.get("/api/history/tick")
async def get_tick_history(
    symbol: str = Query(..., description="股票代码"),
    start_date: str = Query("", description="开始日期 YYYYMMDD"),
    end_date: str = Query("", description="结束日期 YYYYMMDD"),
):
    """获取历史 Tick 数据。"""
    ticks = await asyncio.to_thread(xt.get_tick_history, symbol, start_date, end_date)
    return {"symbol": symbol, "bars": ticks, "count": len(ticks)}


# ---------------------------------------------------------------------------
# Financial data pull endpoints (AlphaForge → QMT)
# ---------------------------------------------------------------------------

_REPORT_TYPES = {
    "annual": "0",    # 年报
    "q1": "1",        # 一季报
    "mid": "2",       # 中报
    "q3": "3",        # 三季报
    "all": "0123",    # 全部
}


def _normalize_report_type(rt: str) -> str:
    """Convert report type string to xtquant format."""
    return _REPORT_TYPES.get(rt.lower(), rt)


@app.get("/api/financial/balance")
async def get_financial_balance(
    symbol: str = Query(..., description="股票代码，如 000001.SZ"),
    start_date: str = Query("", description="开始日期 YYYYMMDD"),
    end_date: str = Query("", description="结束日期 YYYYMMDD"),
    report_type: str = Query("0", description="0=年报 1=一季报 2=中报 3=三季报 0123=全部"),
):
    """获取资产负债表数据。"""
    rt = _normalize_report_type(report_type)
    data = await asyncio.to_thread(xt.get_balance_sheet, symbol, start_date, end_date, rt)
    return {"symbol": symbol, "report_type": rt, "records": data, "count": len(data)}


@app.get("/api/financial/income")
async def get_financial_income(
    symbol: str = Query(...),
    start_date: str = Query(""),
    end_date: str = Query(""),
    report_type: str = Query("0"),
):
    """获取利润表数据。"""
    rt = _normalize_report_type(report_type)
    data = await asyncio.to_thread(xt.get_income_statement, symbol, start_date, end_date, rt)
    return {"symbol": symbol, "report_type": rt, "records": data, "count": len(data)}


@app.get("/api/financial/cashflow")
async def get_financial_cashflow(
    symbol: str = Query(...),
    start_date: str = Query(""),
    end_date: str = Query(""),
    report_type: str = Query("0"),
):
    """获取现金流量表数据。"""
    rt = _normalize_report_type(report_type)
    data = await asyncio.to_thread(xt.get_cash_flow, symbol, start_date, end_date, rt)
    return {"symbol": symbol, "report_type": rt, "records": data, "count": len(data)}


@app.get("/api/financial/indicators")
async def get_financial_indicators(
    symbol: str = Query(...),
    start_date: str = Query(""),
    end_date: str = Query(""),
    report_type: str = Query("0"),
):
    """获取财务指标数据（ROE/ROA/毛利率等）。"""
    rt = _normalize_report_type(report_type)
    data = await asyncio.to_thread(xt.get_financial_indicators, symbol, start_date, end_date, rt)
    return {"symbol": symbol, "report_type": rt, "records": data, "count": len(data)}


@app.get("/api/financial/all")
async def get_financial_all(
    symbol: str = Query(...),
    start_date: str = Query(""),
    end_date: str = Query(""),
    report_type: str = Query("0"),
):
    """一次性获取全部财报数据（资产负债表+利润表+现金流量表+财务指标）。"""
    rt = _normalize_report_type(report_type)
    data = await asyncio.to_thread(xt.get_financial_data, symbol, None, start_date, end_date, rt)
    return {"symbol": symbol, "report_type": rt, "records": data}


@app.get("/api/financial/stock-info")
async def get_financial_stock_info(symbol: str = Query(...)):
    """获取股票基本信息。"""
    import asyncio as _aio
    detail = await _aio.to_thread(xt.get_stock_list, "沪深A股")
    for s in detail:
        if s["code"] == symbol or s["code"] == xt._normalize_code(symbol):
            return s
    return {"code": symbol, "name": "", "market": "", "industry": "", "list_date": None}


@app.get("/api/financial/valuation")
async def get_financial_valuation(
    symbol: str = Query(...),
    start_date: str = Query(""),
    end_date: str = Query(""),
):
    """获取估值数据（PE/PB/PS等），从财务指标中提取。"""
    rt = "0"
    sd = start_date or "20100101"
    ed = end_date or ""
    data = await asyncio.to_thread(xt.get_financial_indicators, symbol, sd, ed, rt)
    return {"symbol": symbol, "records": data, "count": len(data)}


@app.get("/api/stock/status")
async def get_stock_status():
    """获取全量A股交易状态（上市/退市/ST/停牌）。"""
    stocks = await asyncio.to_thread(xt.get_stock_status)
    return {"stocks": stocks, "total": len(stocks)}


@app.post("/api/data/download")
async def download_data(download_type: str = Query("all")):
    """触发 MiniQMT 数据下载。"""
    import traceback
    try:
        if not xt or not xt.connected:
            return {"ok": False, "error": "xt not connected"}
        result = xt.download_sector_data()
        return {"ok": True, "results": result}
    except Exception as e:
        return {"ok": False, "error": str(e), "type": type(e).__name__}


# ---------------------------------------------------------------------------
# Market overview endpoints — macOS App 行情模块
# ---------------------------------------------------------------------------

@app.get("/api/quotes")
async def get_quotes(symbols: str = Query("", description="逗号分隔的股票代码列表")):
    """批量获取实时行情快照。"""
    if not symbols:
        return {"quotes": [], "count": 0}
    sym_list = [xt._normalize_code(s.strip()) for s in symbols.split(",") if s.strip()]
    raw = await asyncio.to_thread(xt.get_tick, sym_list)
    quotes = []
    for sym, tick in raw.items():
        try:
            last = float(tick.get("lastPrice", 0) or 0)
            prev = float(tick.get("lastClose", tick.get("preClose", 0)) or 0)
            change = last - prev if prev else 0
            change_pct = (change / prev * 100) if prev else 0
            quotes.append({
                "symbol": sym,
                "price": str(round(last, 2)),
                "change": str(round(change, 2)),
                "change_pct": str(round(change_pct, 2)),
                "volume": str(int(tick.get("volume", 0) or 0)),
                "turnover": str(float(tick.get("amount", 0) or 0)),
                "open": str(float(tick.get("open", 0) or 0)),
                "high": str(float(tick.get("high", 0) or 0)),
                "low": str(float(tick.get("low", 0) or 0)),
            })
        except (ValueError, TypeError):
            continue
    return {"quotes": quotes, "count": len(quotes)}


@app.get("/api/indices")
async def get_indices(symbols: str = Query("000001.SH,399001.SZ,399006.SZ,000688.SH")):
    """获取主要指数行情。"""
    sym_list = [s.strip() for s in symbols.split(",") if s.strip()]
    raw = await asyncio.to_thread(xt.get_tick, sym_list)
    data = []
    for sym in sym_list:
        tick = raw.get(sym)
        if not tick:
            continue
        try:
            last = float(tick.get("lastPrice", 0) or 0)
            prev = float(tick.get("lastClose", tick.get("preClose", 0)) or 0)
            change = last - prev if prev else 0
            change_pct = (change / prev * 100) if prev else 0
            detail = await asyncio.to_thread(xt.get_instrument_detail, sym)
            name = detail.get("InstrumentName", sym) if detail else sym
            data.append({
                "symbol": sym,
                "name": name,
                "price": str(round(last, 2)),
                "change": str(round(change, 2)),
                "change_pct": str(round(change_pct, 2)),
                "volume": str(int(tick.get("volume", 0) or 0)),
            })
        except (ValueError, TypeError):
            continue
    return {"data": data, "count": len(data)}


@app.get("/api/market/breadth")
async def get_market_breadth():
    """获取市场广度（涨跌家数统计）。"""
    if not xt.connected:
        raise HTTPException(status_code=503, detail="xt not connected")
    codes = await asyncio.to_thread(_xtdata.get_stock_list_in_sector, "沪深A股")
    if not codes:
        return {"limit_up": 0, "up": 0, "flat": 0, "down": 0, "limit_down": 0, "total": 0}

    raw = await asyncio.to_thread(xt.get_tick, codes)

    limit_up = up = flat = down = limit_down = 0
    for sym, tick in raw.items():
        try:
            last = float(tick.get("lastPrice", 0) or 0)
            prev = float(tick.get("lastClose", tick.get("preClose", 0)) or 0)
            if prev == 0:
                flat += 1
                continue
            change_pct = (last - prev) / prev * 100
            if change_pct >= 9.8:
                limit_up += 1
            elif change_pct > 0:
                up += 1
            elif change_pct == 0:
                flat += 1
            elif change_pct <= -9.8:
                limit_down += 1
            else:
                down += 1
        except (ValueError, TypeError):
            continue

    return {
        "limit_up": limit_up,
        "up": up,
        "flat": flat,
        "down": down,
        "limit_down": limit_down,
        "total": limit_up + up + flat + down + limit_down,
    }


@app.get("/api/market/active")
async def get_active_stocks(limit: int = Query(10)):
    """获取成交额最活跃的股票。"""
    if not xt.connected:
        raise HTTPException(status_code=503, detail="xt not connected")
    codes = await asyncio.to_thread(_xtdata.get_stock_list_in_sector, "沪深A股")
    if not codes:
        return {"data": [], "count": 0}

    raw = await asyncio.to_thread(xt.get_tick, codes)
    stocks = []
    for sym, tick in raw.items():
        try:
            last = float(tick.get("lastPrice", 0) or 0)
            prev = float(tick.get("lastClose", tick.get("preClose", 0)) or 0)
            change_pct = ((last - prev) / prev * 100) if prev else 0
            change = last - prev if prev else 0
            turnover = float(tick.get("amount", 0) or 0)
            volume = int(tick.get("volume", 0) or 0)
            detail = await asyncio.to_thread(xt.get_instrument_detail, sym)
            name = detail.get("InstrumentName", sym) if detail else sym
            stocks.append({
                "symbol": sym,
                "name": name,
                "price": str(round(last, 2)),
                "change_pct": str(round(change_pct, 2)),
                "change": str(round(change, 2)),
                "turnover": str(turnover),
                "volume": str(volume),
                "turnover_rate": "0",
            })
        except (ValueError, TypeError):
            continue

    stocks.sort(key=lambda x: float(x["turnover"]), reverse=True)
    return {"data": stocks[:limit], "count": len(stocks[:limit])}


@app.get("/api/market/gainers")
async def get_gainers(limit: int = Query(50)):
    """获取涨幅榜。"""
    return await _get_sorted_stocks("gainers", limit)


@app.get("/api/market/losers")
async def get_losers(limit: int = Query(50)):
    """获取跌幅榜。"""
    return await _get_sorted_stocks("losers", limit)


@app.get("/api/market/volume")
async def get_volume_leaders(limit: int = Query(50)):
    """获取成交量排行。"""
    return await _get_sorted_stocks("volume", limit)


@app.get("/api/market/turnover")
async def get_turnover_leaders(limit: int = Query(50)):
    """获取成交额排行。"""
    return await _get_sorted_stocks("turnover", limit)


async def _get_sorted_stocks(sort_by: str, limit: int) -> dict:
    """通用股票排行接口。"""
    if not xt.connected:
        raise HTTPException(status_code=503, detail="xt not connected")
    codes = await asyncio.to_thread(_xtdata.get_stock_list_in_sector, "沪深A股")
    if not codes:
        return {"data": [], "count": 0}

    raw = await asyncio.to_thread(xt.get_tick, codes)
    stocks = []
    for sym, tick in raw.items():
        try:
            last = float(tick.get("lastPrice", 0) or 0)
            prev = float(tick.get("lastClose", tick.get("preClose", 0)) or 0)
            change_pct = ((last - prev) / prev * 100) if prev else 0
            change = last - prev if prev else 0
            turnover = float(tick.get("amount", 0) or 0)
            volume = int(tick.get("volume", 0) or 0)
            detail = await asyncio.to_thread(xt.get_instrument_detail, sym)
            name = detail.get("InstrumentName", sym) if detail else sym
            tr = tick.get("turnoverRate", 0)
            tr_str = str(float(tr) if tr else 0)

            stocks.append({
                "symbol": sym,
                "name": name,
                "price": str(round(last, 2)),
                "change_pct": str(round(change_pct, 2)),
                "change": str(round(change, 2)),
                "volume": str(volume),
                "turnover": str(turnover),
                "turnover_rate": tr_str,
            })
        except (ValueError, TypeError):
            continue

    if sort_by == "gainers":
        stocks.sort(key=lambda x: float(x["change_pct"]), reverse=True)
    elif sort_by == "losers":
        stocks.sort(key=lambda x: float(x["change_pct"]))
    elif sort_by == "volume":
        stocks.sort(key=lambda x: int(x["volume"]), reverse=True)
    elif sort_by == "turnover":
        stocks.sort(key=lambda x: float(x["turnover"]), reverse=True)

    return {"data": stocks[:limit], "count": len(stocks[:limit])}


@app.get("/api/orderbook")
async def get_orderbook(symbol: str = Query(..., description="股票代码")):
    """获取五档盘口数据。"""
    if not symbol:
        raise HTTPException(status_code=400, detail="symbol is required")
    sym = xt._normalize_code(symbol)
    raw = await asyncio.to_thread(xt.get_tick, [sym])
    tick = raw.get(sym)
    if not tick:
        return {"symbol": sym, "asks": [], "bids": []}

    # xtquant tick format: askPrice/bidPrice are lists of 5, askVol/bidVol are lists of 5
    asks = []
    bids = []

    ask_prices = tick.get("askPrice", [])
    ask_vols = tick.get("askVol", [])
    if isinstance(ask_prices, list) and len(ask_prices) >= 1:
        for i in range(min(5, len(ask_prices))):
            ap = float(ask_prices[i] or 0)
            av = float(ask_vols[i] if isinstance(ask_vols, list) and i < len(ask_vols) else 0)
            if ap > 0:
                asks.append({"price": ap, "volume": int(av)})

    bid_prices = tick.get("bidPrice", [])
    bid_vols = tick.get("bidVol", [])
    if isinstance(bid_prices, list) and len(bid_prices) >= 1:
        for i in range(min(5, len(bid_prices))):
            bp = float(bid_prices[i] or 0)
            bv = float(bid_vols[i] if isinstance(bid_vols, list) and i < len(bid_vols) else 0)
            if bp > 0:
                bids.append({"price": bp, "volume": int(bv)})

    return {"symbol": sym, "asks": asks, "bids": bids}


# ---------------------------------------------------------------------------
# Server pull endpoints — AlphaForge 服务端主动从这里拉取数据
# ---------------------------------------------------------------------------

@app.get("/api/trading/positions")
async def get_trading_positions(account_id: str = Query(None)):
    """Get positions. Optionally filter by account_id."""
    all_positions = []
    if engine_manager:
        targets = engine_manager.get_slots_for_ids([account_id]) if account_id else engine_manager.slots.values()
        for slot in targets:
            if slot.engine.connected:
                for p in slot.engine.query_positions():
                    pos = p.model_dump()
                    pos["account_id"] = slot.account_id
                    pos["account_type"] = slot.account_type
                    all_positions.append(pos)
    return {"positions": all_positions, "count": len(all_positions)}


@app.get("/api/trading/orders")
async def get_trading_orders(account_id: str = Query(None), limit: int = Query(100)):
    """Get recent orders. Optionally filter by account_id."""
    all_orders = []
    if engine_manager:
        targets = engine_manager.get_slots_for_ids([account_id]) if account_id else engine_manager.slots.values()
        for slot in targets:
            if slot.engine.connected:
                for o in slot.engine.query_orders():
                    order = o.model_dump()
                    order["account_id"] = slot.account_id
                    order["account_type"] = slot.account_type
                    all_orders.append(order)
    all_orders = sorted(all_orders, key=lambda x: x.get("created_at", ""), reverse=True)[:limit]
    return {"orders": all_orders, "count": len(all_orders)}


@app.get("/api/trading/account")
async def get_trading_account(account_id: str = Query(None)):
    """Get account overview. Optionally filter by account_id."""
    result = {}
    if engine_manager:
        targets = engine_manager.get_slots_for_ids([account_id]) if account_id else engine_manager.slots.values()
        for slot in targets:
            if slot.engine.connected:
                acct = slot.engine.query_account()
                if acct:
                    data = acct.model_dump()
                    data["account_id"] = slot.account_id
                    data["account_type"] = slot.account_type
                    result[slot.account_id] = data
    # If single account requested, unwrap from dict
    if account_id and account_id in result:
        return result[account_id]
    return result


@app.get("/api/trading/paper")
async def get_trading_paper_data(account_id: str = Query(None)):
    """Get paper trading data. Optionally filter by account_id."""
    result = {}
    if engine_manager:
        targets = engine_manager.get_slots_for_ids([account_id]) if account_id else engine_manager.get_slots_by_type("paper")
        for slot in targets:
            if slot.engine.connected:
                acct_id = slot.account_id
                positions = [p.model_dump() for p in slot.engine.query_positions()]
                orders = [o.model_dump() for o in slot.engine.query_orders()]
                account = slot.engine.query_account()
                result[acct_id] = {
                    "positions": positions,
                    "orders": orders,
                    "account": account.model_dump() if account else None,
                }
    return result


@app.get("/api/trading/accounts")
async def list_accounts():
    """List all configured accounts with their connection status."""
    if engine_manager:
        accounts = engine_manager.list_accounts()
    else:
        accounts = []
    return {"accounts": accounts}


@app.get("/api/trading/risk")
async def get_trading_risk():
    """服务端拉取风控状态。"""
    from trading.risk_control import RiskControl
    rc = RiskControl()
    return rc.get_status()


@app.get("/api/trading/ticks")
async def get_latest_ticks(symbols: str = Query("", description="逗号分隔的股票代码列表")):
    """服务端拉取最新实时 Tick 数据。"""
    if not symbols:
        return {"ticks": {}, "count": 0}
    sym_list = [s.strip() for s in symbols.split(",") if s.strip()]
    raw = await asyncio.to_thread(xt.get_tick, sym_list)
    return {"ticks": raw, "count": len(raw)}


@app.get("/api/trading/bars/latest")
async def get_latest_bars(
    symbols: str = Query(...),
    period: str = Query("5m"),
    count: int = Query(10),
    adjust: str = Query("none"),
):
    """服务端拉取最新 K 线数据。"""
    from datetime import datetime, timedelta

    if not symbols:
        return {"bars": {}}

    sym_list = [s.strip() for s in symbols.split(",") if s.strip()]
    end = datetime.now()
    if period in ("1m", "5m", "15m", "30m", "60m"):
        start = end - timedelta(days=5)
    else:
        start = end - timedelta(days=90)

    async def _get_bars(sym: str) -> tuple[str, list]:
        sd = start.strftime("%Y%m%d")
        ed = end.strftime("%Y%m%d")
        if period == "1d":
            bars = await asyncio.to_thread(xt.get_daily, sym, sd, ed, adjust)
        else:
            bars = await asyncio.to_thread(xt.get_minute, sym, period, sd, ed, adjust)
        return sym, bars[-count:] if bars else []

    results = await asyncio.gather(*[_get_bars(sym) for sym in sym_list])
    return {"bars": dict(results)}


# ---------------------------------------------------------------------------
# Admin endpoints — self-update + remote management
# ---------------------------------------------------------------------------

_ALLOWED_BRANCHES = {"main", "master", "dev", "release"}

@app.post("/admin/update")
async def self_update(branch: str = "main"):
    """Git pull latest code, then restart QMT. Branch must be in allowed list."""
    if branch not in _ALLOWED_BRANCHES:
        return JSONResponse(
            status_code=400,
            content={"detail": f"Branch '{branch}' not allowed. Use one of: {sorted(_ALLOWED_BRANCHES)}"},
        )
    qmt_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        result = subprocess.run(
            ["git", "pull", "origin", branch],
            cwd=qmt_dir, capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip())
        output = result.stdout.strip()
        asyncio.create_task(_restart_after_delay(3))
        return {"ok": True, "message": f"Updated: {output}", "restarting": True}
    except Exception:
        # Fallback: extract tarball with path traversal protection
        tarball = os.path.join(os.environ.get("USERPROFILE", qmt_dir), "alphaforge-trading.tar.gz")
        if os.path.exists(tarball):
            try:
                import shutil, tarfile
                trading_dir = os.path.join(qmt_dir, "trading")
                trading_old = os.path.join(qmt_dir, "trading_old")
                if os.path.exists(trading_old):
                    shutil.rmtree(trading_old, ignore_errors=True)
                if os.path.exists(trading_dir):
                    os.rename(trading_dir, trading_old)
                os.makedirs(trading_dir, exist_ok=True)
                trading_dir_real = os.path.realpath(trading_dir)
                with tarfile.open(tarball, "r:gz") as tf:
                    for member in tf.getmembers():
                        member_path = os.path.normpath(member.name)
                        if member_path.startswith("/") or ".." in member_path:
                            continue
                        target_path = os.path.realpath(os.path.join(trading_dir, member_path))
                        if not target_path.startswith(trading_dir_real):
                            continue  # skip entries that escape target dir
                        tf.extract(member, trading_dir)
                os.remove(tarball)
                asyncio.create_task(_restart_after_delay(3))
                return {"ok": True, "message": "Deployed from tarball", "restarting": True}
            except Exception as e2:
                return {"ok": False, "message": f"Tarball extract failed: {e2}"}
        return {"ok": False, "message": "Git pull failed and no tarball found"}


@app.post("/admin/restart")
async def restart():
    """Restart QMT process."""
    asyncio.create_task(_restart_after_delay(2))
    return {"ok": True, "message": "Restarting in 2s"}


async def _restart_after_delay(seconds: int):
    """Wait, then exit so watchdog restarts us."""
    await asyncio.sleep(seconds)
    logger.info("Exiting QMT server for watchdog restart...")
    # os._exit bypasses atexit handlers but ensures clean watchdog restart
    os._exit(0)


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

async def _health_check_xtdata(timeout=5):
    """Check xtdata with timeout. Returns (ok, count)."""
    try:
        import asyncio
        codes = await asyncio.wait_for(
            asyncio.to_thread(_xtdata.get_stock_list_in_sector, "沪深A股"),
            timeout=timeout,
        )
        return codes is not None, len(codes) if codes else 0
    except asyncio.TimeoutError:
        return False, 0
    except Exception:
        return False, 0


@app.get("/health")
async def health():
    """Full health status for AlphaForge QMT Server and miniQMT terminal.

    所有检查都是真实的 API 调用验证，但有超时保护避免卡死。
    """
    checks = {}

    # 真实检查 xt_data — 有超时保护（5秒）
    xt_ok, xt_count = await _health_check_xtdata()
    checks["xt_data"] = {"connected": xt_ok, "stocks": xt_count, "label": "XtData 行情 SDK"}

    if engine_manager:
        for slot in engine_manager.slots.values():
            key = f"xt_trader_{slot.account_id}"
            conn = slot.engine.connected
            deep_ok = False
            try:
                import asyncio
                acct = await asyncio.wait_for(
                    asyncio.to_thread(slot.engine.query_account),
                    timeout=3,
                )
                deep_ok = acct is not None
                if deep_ok and not conn:
                    conn = True
            except asyncio.TimeoutError:
                pass
            except Exception:
                pass
            checks[key] = {
                "connected": conn,
                "trading_available": deep_ok,
                "account_id": slot.account_id,
                "account_type": slot.account_type,
                "label": f"XtTrader {slot.name}",
            }
    else:
        checks["xt_trader"] = {"connected": False, "label": "XtTrader 交易 SDK"}

    checks["miniqmt"] = {"connected": xt_ok, "stocks": xt_count, "label": "miniQMT 终端"}

    # System resources
    sys_info = {
        "hostname": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    }
    try:
        import psutil
        disk = shutil.disk_usage("/")
        sys_info["disk_used_pct"] = round(disk.used / disk.total * 100, 1)
        sys_info["disk_total_gb"] = round(disk.total / 1024**3, 1)
        mem = psutil.virtual_memory()
        sys_info["memory"] = {
            "total_gb": round(mem.total / 1024**3, 1),
            "used_gb": round(mem.used / 1024**3, 1),
            "used_pct": mem.percent,
        }
        sys_info["cpu"] = {
            "cpu_count": psutil.cpu_count(),
            "cpu_pct": psutil.cpu_percent(interval=0),
        }
    except ImportError:
        pass

    health_status = {
        "component": "qmt_server",
        "status": "ok",
        "checks": checks,
        "system_info": sys_info,
        "timestamp": datetime.now().isoformat(),
    }

    all_ok = all(c["connected"] for c in health_status["checks"].values())
    health_status["status"] = "ok" if all_ok else "degraded"

    return health_status


# ---------------------------------------------------------------------------
# Strategy deployment & status endpoints
# ---------------------------------------------------------------------------

@app.get("/api/strategies")
async def list_strategies(account_id: str = Query(None)):
    """List deployed strategies and their status."""
    if engine_manager:
        strategies = engine_manager.all_strategies(account_id=account_id)
    else:
        strategies = []
    return {"strategies": strategies}


@app.get("/api/strategies/schedules")
async def list_schedules(account_id: str = Query(None)):
    """List strategy schedule entries."""
    if engine_manager:
        schedules = engine_manager.all_schedules(account_id=account_id)
    else:
        schedules = []
    return {"schedules": schedules}


@app.post("/api/strategies/{strategy_id}/trigger")
async def trigger_strategy(strategy_id: str, account_id: str = Query(None)):
    """Manually trigger a strategy run.

    account_id: target specific account, None for all.
    """
    if engine_manager:
        results = engine_manager.trigger_strategy(strategy_id, account_id=account_id)
        if results:
            return {"ok": True, "results": results}
        return {"ok": False, "message": f"Strategy {strategy_id} not found" + (f" on account {account_id}" if account_id else "")}
    return {"ok": False, "message": "Engine manager not initialized"}


@app.post("/api/strategies/{strategy_id}/mode")
async def switch_strategy_mode(strategy_id: str, req: dict):
    """Switch strategy execution mode (live/paper/both)."""
    new_mode = req.get("execution_mode", "both")
    if engine_manager:
        ok = engine_manager.switch_strategy_mode(strategy_id, new_mode)
        if ok:
            return {"ok": True, "execution_mode": new_mode}
        return {"ok": False, "message": f"Strategy {strategy_id} not found"}
    return {"ok": False, "message": "Engine manager not initialized"}


@app.get("/api/signals")
async def query_signals(
    strategy_id: str = "",
    symbol: str = "",
    account_id: str = Query(None),
    limit: int = 100,
):
    """Query strategy signals from local store."""
    if engine_manager:
        signals = engine_manager.query_signals(
            strategy_id=strategy_id, symbol=symbol,
            account_id=account_id, limit=limit,
        )
    else:
        signals = []
    return {"signals": signals, "count": len(signals)}


@app.get("/api/risk/status")
async def risk_status():
    """Get risk control status."""
    from trading.risk_control import RiskControl
    rc = RiskControl()
    return rc.get_status()


# ---------------------------------------------------------------------------
# Strategy deployment endpoint
# ---------------------------------------------------------------------------

class DeployRequest(BaseModel):
    strategy_id: str
    name: str = ""
    strategy_type: str  # "factor", "ml", "rule"
    model_data: Optional[str] = None  # base64-encoded model file
    model_path: Optional[str] = None  # or URL/path to existing file
    config: dict = {}
    universe: list[str] = []
    stock_pool_id: str = ""
    execution_mode: str = "both"
    account_ids: list[str] = []  # explicit account IDs, overrides execution_mode

    def merge_config(self) -> dict:
        """Merge top-level and config-level fields for strategy config."""
        cfg = dict(self.config)
        if self.universe and "universe" not in cfg:
            cfg["universe"] = self.universe
        if self.stock_pool_id and "stock_pool_id" not in cfg:
            cfg["stock_pool_id"] = self.stock_pool_id
        if "execution_mode" not in cfg:
            cfg["execution_mode"] = self.execution_mode
        return cfg


@app.post("/api/strategy/deploy")
async def deploy_strategy(req: DeployRequest):
    """Deploy strategy/model to trading terminal.

    execution_mode determines which accounts to deploy to.
    If account_ids is provided, it overrides execution_mode.
    """
    import base64
    import re
    from pathlib import Path

    if not engine_manager:
        raise HTTPException(status_code=503, detail="Engine manager not initialized")

    # Validate strategy_id against path traversal
    if not re.match(r"^[a-zA-Z0-9_-]+$", req.strategy_id):
        raise HTTPException(status_code=400, detail="Invalid strategy_id — only alphanumeric, underscore, hyphen allowed")

    deploy_base = Path(__file__).resolve().parent.parent / "data" / "deployed"
    deploy_base_resolved = deploy_base.resolve()

    # Determine target accounts
    account_ids = req.account_ids if req.account_ids else None
    if account_ids:
        slots = engine_manager.get_slots_for_ids(account_ids)
    else:
        slots = engine_manager.get_slots_for_mode(req.execution_mode)

    # If model data provided, write to each target account's deploy directory
    model_path = req.model_path or req.config.get("model_path", "")
    if req.model_data:
        for slot in slots:
            target_dir = deploy_base / slot.account_id / req.strategy_id
            target_dir.mkdir(parents=True, exist_ok=True)
            # Verify resolved path stays within deploy_base
            resolved_dir = target_dir.resolve()
            if not str(resolved_dir).startswith(str(deploy_base_resolved)):
                raise HTTPException(status_code=400, detail="Invalid deployment path")
            model_filename = f"{req.strategy_id}.pt"
            mp = str(resolved_dir / model_filename)
            model_bytes = base64.b64decode(req.model_data)
            with open(mp, "wb") as f:
                f.write(model_bytes)
            if not model_path:
                model_path = mp
            logger.info(f"Deployed model file: {mp} ({len(model_bytes)} bytes)")

    config = req.merge_config()
    if model_path:
        config["model_path"] = model_path
    config["enabled"] = True

    name = req.name or req.strategy_id
    try:
        success = engine_manager.deploy_strategy(
            strategy_id=req.strategy_id,
            name=name,
            strategy_type=req.strategy_type,
            config=config,
            account_ids=account_ids,
            execution_mode=req.execution_mode,
        )
        if not success:
            raise HTTPException(status_code=500, detail="Failed to deploy strategy — no matching engine")
        return {"ok": True, "message": f"Deployed {name}", "strategy_id": req.strategy_id}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
