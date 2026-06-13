"""Data source repository layer — SQL operations and bar data persistence."""
from __future__ import annotations

import json
import logging

from backend.core.db import execute, execute_values, query

logger = logging.getLogger(__name__)

DAILY_BAR_COLS = ("symbol", "date", "period", "open", "high", "low", "close",
                  "volume", "amount", "adjusted_close", "source")


def _save_daily_pg(symbol: str, df, period: str = "1d") -> None:
    """Insert daily bars into PostgreSQL daily_bars table."""
    import pandas as pd

    if "datetime" in df.columns and "date" not in df.columns:
        df = df.rename(columns={"datetime": "date"})

    required = ["date", "open", "high", "low", "close", "volume"]
    for col in required:
        if col not in df.columns:
            df[col] = None

    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    df["symbol"] = symbol

    batch_size = 500
    for i in range(0, len(df), batch_size):
        batch = df.iloc[i:i + batch_size]
        values = []
        for _, row in batch.iterrows():
            values.append((
                symbol,
                str(row["date"]),
                period,
                float(row["open"]) if pd.notna(row.get("open")) else None,
                float(row["high"]) if pd.notna(row.get("high")) else None,
                float(row["low"]) if pd.notna(row.get("low")) else None,
                float(row["close"]) if pd.notna(row.get("close")) else None,
                float(row["volume"]) if pd.notna(row.get("volume")) else None,
                float(row["amount"]) if pd.notna(row.get("amount")) else None,
                float(row["adjusted_close"]) if pd.notna(row.get("adjusted_close")) else None,
                "qmt",
            ))
        if values:
            args_str = ",".join(["(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"] * len(values))
            flat = [v for tup in values for v in tup]
            execute(
                f"INSERT INTO daily_bars (symbol,date,period,open,high,low,close,volume,amount,adjusted_close,source) "
                f"VALUES {args_str} ON CONFLICT (symbol,date,period) DO UPDATE SET "
                f"open=EXCLUDED.open,high=EXCLUDED.high,low=EXCLUDED.low,close=EXCLUDED.close,"
                f"volume=EXCLUDED.volume,amount=EXCLUDED.amount,adjusted_close=EXCLUDED.adjusted_close,source=EXCLUDED.source",
                tuple(flat),
            )


def _batch_save_daily_pg(rows: list[tuple]) -> None:
    """Bulk-insert accumulated daily bars using COPY protocol."""
    if not rows:
        return
    cols = ",".join(DAILY_BAR_COLS)
    sql = (
        f"INSERT INTO daily_bars ({cols}) VALUES %s "
        f"ON CONFLICT (symbol,date,period) DO UPDATE SET "
        f"open=EXCLUDED.open,high=EXCLUDED.high,low=EXCLUDED.low,"
        f"close=EXCLUDED.close,volume=EXCLUDED.volume,"
        f"amount=EXCLUDED.amount,adjusted_close=EXCLUDED.adjusted_close,"
        f"source=EXCLUDED.source"
    )
    execute_values(sql, rows, page_size=10000)


def _save_minute_pg(symbol: str, df, period: str) -> None:
    """Insert minute bars into PostgreSQL minute_bars table."""
    import pandas as pd

    if "datetime" not in df.columns:
        return

    required = ["datetime", "open", "high", "low", "close", "volume"]
    for col in required:
        if col not in df.columns:
            df[col] = None

    df["symbol"] = symbol
    df["period"] = period

    batch_size = 500
    for i in range(0, len(df), batch_size):
        batch = df.iloc[i:i + batch_size]
        values = []
        for _, row in batch.iterrows():
            values.append((
                symbol,
                str(pd.to_datetime(row["datetime"])),
                period,
                float(row["open"]) if pd.notna(row.get("open")) else None,
                float(row["high"]) if pd.notna(row.get("high")) else None,
                float(row["low"]) if pd.notna(row.get("low")) else None,
                float(row["close"]) if pd.notna(row.get("close")) else None,
                float(row["volume"]) if pd.notna(row.get("volume")) else None,
                float(row["amount"]) if pd.notna(row.get("amount")) else None,
            ))
        if values:
            args_str = ",".join(["(%s,%s,%s,%s,%s,%s,%s,%s,%s)"] * len(values))
            flat = [v for tup in values for v in tup]
            execute(
                f"INSERT INTO minute_bars (symbol,datetime,period,open,high,low,close,volume,amount) "
                f"VALUES {args_str} ON CONFLICT (symbol,period,datetime) DO UPDATE SET "
                f"open=EXCLUDED.open,high=EXCLUDED.high,low=EXCLUDED.low,close=EXCLUDED.close,"
                f"volume=EXCLUDED.volume,amount=EXCLUDED.amount",
                tuple(flat),
            )


_MINUTE_BAR_COLS = ("symbol", "datetime", "period", "open", "high", "low", "close", "volume", "amount")


def _batch_save_minute_pg(rows: list[tuple]) -> None:
    """Bulk-insert accumulated minute bars using COPY protocol."""
    if not rows:
        return
    cols = ",".join(_MINUTE_BAR_COLS)
    sql = (
        f"INSERT INTO minute_bars ({cols}) VALUES %s "
        f"ON CONFLICT (symbol,period,datetime) DO UPDATE SET "
        f"open=EXCLUDED.open,high=EXCLUDED.high,low=EXCLUDED.low,"
        f"close=EXCLUDED.close,volume=EXCLUDED.volume,"
        f"amount=EXCLUDED.amount"
    )
    execute_values(sql, rows, page_size=10000)


def _save_tick_pg(symbol: str, ticks: list[dict]) -> None:
    """Insert tick data into PostgreSQL tick_bars table."""
    import pandas as pd

    batch_size = 500
    for i in range(0, len(ticks), batch_size):
        batch = ticks[i:i + batch_size]
        values = []
        for t in batch:
            ts = t.get("time") or t.get("tick_time") or t.get("datetime")
            if ts is None:
                continue
            values.append((
                symbol,
                str(pd.to_datetime(ts)),
                float(t.get("last_price", 0)) or None,
                float(t.get("last_volume", 0)) or None,
                float(t.get("volume", 0)) or None,
                float(t.get("amount", 0)) or None,
                float(t.get("open", 0)) or None,
                float(t.get("high", 0)) or None,
                float(t.get("low", 0)) or None,
                float(t.get("close", 0)) or None,
                float(t.get("bid1_price", 0)) or None,
                float(t.get("bid1_volume", 0)) or None,
                float(t.get("ask1_price", 0)) or None,
                float(t.get("ask1_volume", 0)) or None,
                float(t.get("bid2_price", 0)) or None,
                float(t.get("bid2_volume", 0)) or None,
                float(t.get("bid3_price", 0)) or None,
                float(t.get("bid3_volume", 0)) or None,
                float(t.get("bid4_price", 0)) or None,
                float(t.get("bid4_volume", 0)) or None,
                float(t.get("bid5_price", 0)) or None,
                float(t.get("bid5_volume", 0)) or None,
                float(t.get("ask2_price", 0)) or None,
                float(t.get("ask2_volume", 0)) or None,
                float(t.get("ask3_price", 0)) or None,
                float(t.get("ask3_volume", 0)) or None,
                float(t.get("ask4_price", 0)) or None,
                float(t.get("ask4_volume", 0)) or None,
                float(t.get("ask5_price", 0)) or None,
                float(t.get("ask5_volume", 0)) or None,
                float(t.get("open_interest", 0)) or None,
                "qmt",
            ))
        if not values:
            continue
        cols = (
            "symbol,time,last_price,last_volume,volume,amount,"
            "open,high,low,close,"
            "bid1_price,bid1_volume,ask1_price,ask1_volume,"
            "bid2_price,bid2_volume,bid3_price,bid3_volume,"
            "bid4_price,bid4_volume,bid5_price,bid5_volume,"
            "ask2_price,ask2_volume,ask3_price,ask3_volume,"
            "ask4_price,ask4_volume,ask5_price,ask5_volume,"
            "open_interest,source"
        )
        placeholders = ",".join(["(%s)"] * len(values))
        flat = [v for tup in values for v in tup]
        updates = ",".join([f"{c}=EXCLUDED.{c}" for c in cols.split(",") if c not in ("symbol", "time")])
        execute(
            f"INSERT INTO tick_bars ({cols}) VALUES {placeholders} "
            f"ON CONFLICT (symbol,time) DO UPDATE SET {updates}",
            tuple(flat),
        )


# ── Financial data persistence ─────────────────────────────────

def _save_financial_reports_json(
    symbol: str, balance_records: list[dict], income_records: list[dict],
    cashflow_records: list[dict], indicator_records: list[dict],
    report_type: str = "annual",
) -> None:
    """将原始财报数据完整保存为 JSON 到 fundamental_financial_reports 表。"""

    # Group records by report_date
    all_records: dict[str, dict] = {}  # report_date -> {table: data}
    for table, records in [
        ("BalanceSheet", balance_records),
        ("Income", income_records),
        ("CashFlow", cashflow_records),
        ("FinancialIndicator", indicator_records),
    ]:
        for r in records:
            rd = str(r.get("report_date") or r.get("end_date") or r.get("date", ""))[:10]
            if rd not in all_records:
                all_records[rd] = {}
            all_records[rd][table] = r

    for report_date_str, tables_data in all_records.items():
        data_json = json.dumps(tables_data, ensure_ascii=False, default=str)
        try:
            execute(
                """INSERT INTO fundamental_financial_reports (code, report_date, report_type, data)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (code, report_date, report_type) DO UPDATE SET
                       data = EXCLUDED.data,
                       created_at = NOW()""",
                (symbol, report_date_str[:10], report_type, data_json),
            )
        except Exception as e:
            logger.error(f"_save_financial_reports_json({symbol}): {e}")


def _save_balance_sheet_pg(symbol: str, records: list[dict], report_type: str = "annual") -> int:
    """保存资产负债表数据到结构化表。"""
    saved = 0
    for r in records:
        rd = str(r.get("report_date") or r.get("end_date") or r.get("date", ""))[:10]
        if not rd:
            continue
        execute(
            """INSERT INTO fundamental_balance_sheet
               (code, report_date, report_type,
                total_assets, current_assets, cash_and_equivalents,
                accounts_receivable, inventory, fixed_assets,
                intangible_assets, total_liabilities, current_liabilities,
                non_current_liabilities, accounts_payable, short_term_debt,
                long_term_debt, shareholders_equity, retained_earnings,
                capital_reserve, minority_interest)
               VALUES (%s,%s,%s,
                       %s,%s,%s,
                       %s,%s,%s,
                       %s,%s,%s,
                       %s,%s,%s,
                       %s,%s,%s,
                       %s,%s)
               ON CONFLICT (code, report_date, report_type) DO UPDATE SET
                   total_assets=EXCLUDED.total_assets,
                   current_assets=EXCLUDED.current_assets,
                   cash_and_equivalents=EXCLUDED.cash_and_equivalents,
                   accounts_receivable=EXCLUDED.accounts_receivable,
                   inventory=EXCLUDED.inventory,
                   fixed_assets=EXCLUDED.fixed_assets,
                   intangible_assets=EXCLUDED.intangible_assets,
                   total_liabilities=EXCLUDED.total_liabilities,
                   current_liabilities=EXCLUDED.current_liabilities,
                   non_current_liabilities=EXCLUDED.non_current_liabilities,
                   accounts_payable=EXCLUDED.accounts_payable,
                   short_term_debt=EXCLUDED.short_term_debt,
                   long_term_debt=EXCLUDED.long_term_debt,
                   shareholders_equity=EXCLUDED.shareholders_equity,
                   retained_earnings=EXCLUDED.retained_earnings,
                   capital_reserve=EXCLUDED.capital_reserve,
                   minority_interest=EXCLUDED.minority_interest""",
            (symbol, rd, report_type,
             r.get("total_assets"), r.get("current_assets"), r.get("cash_and_equivalents"),
             r.get("accounts_receivable"), r.get("inventory"), r.get("fixed_assets"),
             r.get("intangible_assets"), r.get("total_liabilities"), r.get("current_liabilities"),
             r.get("non_current_liabilities"), r.get("accounts_payable"), r.get("short_term_debt"),
             r.get("long_term_debt"), r.get("shareholders_equity"), r.get("retained_earnings"),
             r.get("capital_reserve"), r.get("minority_interest")),
        )
        saved += 1
    return saved


def _save_income_statement_pg(symbol: str, records: list[dict], report_type: str = "annual") -> int:
    """保存利润表数据到结构化表。"""
    saved = 0
    for r in records:
        rd = str(r.get("report_date") or r.get("end_date") or r.get("date", ""))[:10]
        if not rd:
            continue
        execute(
            """INSERT INTO fundamental_income_statement
               (code, report_date, report_type,
                revenue, cost_of_sales, selling_expense,
                admin_expense, finance_expense, operating_profit,
                total_profit, net_profit, net_profit_parent,
                ebit, ebitda, eps_basic, eps_diluted)
               VALUES (%s,%s,%s,
                       %s,%s,%s,
                       %s,%s,%s,
                       %s,%s,%s,
                       %s,%s,%s,%s)
               ON CONFLICT (code, report_date, report_type) DO UPDATE SET
                   revenue=EXCLUDED.revenue,
                   cost_of_sales=EXCLUDED.cost_of_sales,
                   selling_expense=EXCLUDED.selling_expense,
                   admin_expense=EXCLUDED.admin_expense,
                   finance_expense=EXCLUDED.finance_expense,
                   operating_profit=EXCLUDED.operating_profit,
                   total_profit=EXCLUDED.total_profit,
                   net_profit=EXCLUDED.net_profit,
                   net_profit_parent=EXCLUDED.net_profit_parent,
                   ebit=EXCLUDED.ebit,
                   ebitda=EXCLUDED.ebitda,
                   eps_basic=EXCLUDED.eps_basic,
                   eps_diluted=EXCLUDED.eps_diluted""",
            (symbol, rd, report_type,
             r.get("revenue"), r.get("cost_of_sales"), r.get("selling_expense"),
             r.get("admin_expense"), r.get("finance_expense"), r.get("operating_profit"),
             r.get("total_profit"), r.get("net_profit"), r.get("net_profit_parent"),
             r.get("ebit"), r.get("ebitda"), r.get("eps_basic"), r.get("eps_diluted")),
        )
        saved += 1
    return saved


def _save_cash_flow_pg(symbol: str, records: list[dict], report_type: str = "annual") -> int:
    """保存现金流量表数据到结构化表。"""
    saved = 0
    for r in records:
        rd = str(r.get("report_date") or r.get("end_date") or r.get("date", ""))[:10]
        if not rd:
            continue
        execute(
            """INSERT INTO fundamental_cash_flow
               (code, report_date, report_type,
                operating_cash_flow, investing_cash_flow, financing_cash_flow,
                free_cash_flow, operating_cash_flow_per_share)
               VALUES (%s,%s,%s,
                       %s,%s,%s,
                       %s,%s)
               ON CONFLICT (code, report_date, report_type) DO UPDATE SET
                   operating_cash_flow=EXCLUDED.operating_cash_flow,
                   investing_cash_flow=EXCLUDED.investing_cash_flow,
                   financing_cash_flow=EXCLUDED.financing_cash_flow,
                   free_cash_flow=EXCLUDED.free_cash_flow,
                   operating_cash_flow_per_share=EXCLUDED.operating_cash_flow_per_share""",
            (symbol, rd, report_type,
             r.get("operating_cash_flow"), r.get("investing_cash_flow"), r.get("financing_cash_flow"),
             r.get("free_cash_flow"), r.get("operating_cash_flow_per_share")),
        )
        saved += 1
    return saved


def _save_financial_indicators_pg(symbol: str, records: list[dict], report_type: str = "annual") -> int:
    """保存财务指标数据到结构化表。"""
    saved = 0
    for r in records:
        rd = str(r.get("report_date") or r.get("end_date") or r.get("date", ""))[:10]
        if not rd:
            continue
        execute(
            """INSERT INTO fundamental_financial_indicators
               (code, report_date, report_type,
                roe, roa, gross_margin, net_margin,
                debt_to_asset_ratio, current_ratio, quick_ratio,
                revenue_growth, net_profit_growth,
                asset_turnover, inventory_turnover, book_value_per_share)
               VALUES (%s,%s,%s,
                       %s,%s,%s,%s,
                       %s,%s,%s,
                       %s,%s,
                       %s,%s,%s)
               ON CONFLICT (code, report_date, report_type) DO UPDATE SET
                   roe=EXCLUDED.roe,
                   roa=EXCLUDED.roa,
                   gross_margin=EXCLUDED.gross_margin,
                   net_margin=EXCLUDED.net_margin,
                   debt_to_asset_ratio=EXCLUDED.debt_to_asset_ratio,
                   current_ratio=EXCLUDED.current_ratio,
                   quick_ratio=EXCLUDED.quick_ratio,
                   revenue_growth=EXCLUDED.revenue_growth,
                   net_profit_growth=EXCLUDED.net_profit_growth,
                   asset_turnover=EXCLUDED.asset_turnover,
                   inventory_turnover=EXCLUDED.inventory_turnover,
                   book_value_per_share=EXCLUDED.book_value_per_share""",
            (symbol, rd, report_type,
             r.get("roe"), r.get("roa"), r.get("gross_margin"), r.get("net_margin"),
             r.get("debt_to_asset_ratio"), r.get("current_ratio"), r.get("quick_ratio"),
             r.get("revenue_growth"), r.get("net_profit_growth"),
             r.get("asset_turnover"), r.get("inventory_turnover"), r.get("book_value_per_share")),
        )
        saved += 1
    return saved


def _save_valuation_pg(symbol: str, records: list[dict]) -> int:
    """保存估值数据到 fundamental_valuation 表。"""
    saved = 0
    for r in records:
        d = str(r.get("date") or r.get("end_date") or r.get("report_date", ""))[:10]
        if not d:
            continue
        execute(
            """INSERT INTO fundamental_valuation (code, date, pe_ratio, pb_ratio, ps_ratio, dividend_yield, market_cap)
               VALUES (%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (code, date) DO UPDATE SET
                   pe_ratio=EXCLUDED.pe_ratio,
                   pb_ratio=EXCLUDED.pb_ratio,
                   ps_ratio=EXCLUDED.ps_ratio,
                   dividend_yield=EXCLUDED.dividend_yield,
                   market_cap=EXCLUDED.market_cap""",
            (symbol, d,
             r.get("pe_ratio"), r.get("pb_ratio"), r.get("ps_ratio"),
             r.get("dividend_yield"), r.get("market_cap")),
        )
        saved += 1
    return saved


def record_financial_update(data_type: str, symbol: str, row_count: int, status: str = "completed") -> None:
    """记录财务数据更新追踪。"""
    execute(
        """INSERT INTO fundamental_data_updates (data_type, symbol, last_update, row_count, status)
           VALUES (%s, %s, NOW(), %s, %s)
           ON CONFLICT (data_type, symbol) DO UPDATE SET
               last_update = NOW(),
               row_count = EXCLUDED.row_count,
               status = EXCLUDED.status""",
        (data_type, symbol, row_count, status),
    )


# ── Data settings CRUD — unified system_settings table ───────────

_DEFAULT_FREQ = {
    "daily": {"auto_sync": True, "retention_days": 730},
    "minute": {"auto_sync": True, "retention_days": 90},
    "tick": {"auto_sync": False, "retention_days": 30},
}

_DEFAULT_SOURCES = {
    "daily_bars": {"primary": "qmt", "fallbacks": ["akshare", "baostock"]},
    "minute_bars": {"primary": "qmt", "fallbacks": []},
    "fundamental": {"primary": "akshare", "fallbacks": ["baostock"]},
}

_DEFAULT_DATA_SETTINGS = {
    "qmt_url": "http://localhost:9000",
    "frequencies": _DEFAULT_FREQ,
    "sources": _DEFAULT_SOURCES,
}


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base (base values as fallback)."""
    result = dict(base)
    for k, v in override.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def get_settings() -> dict:
    """Read data settings from system_settings table, falling back to code defaults."""
    rows = query("SELECT value FROM system_settings WHERE key = 'data'")
    if not rows:
        return dict(_DEFAULT_DATA_SETTINGS)
    val = rows[0]["value"]
    if isinstance(val, str):
        val = json.loads(val)
    # Merge with defaults for missing keys
    merged = _deep_merge(_DEFAULT_DATA_SETTINGS, val)
    # Ensure frequencies have allowed keys only
    freq = merged.get("frequencies", {})
    for fkey, fval in _DEFAULT_FREQ.items():
        if fkey not in freq:
            freq[fkey] = dict(fval)
        for k in list(freq[fkey].keys()):
            if k not in ("retention_days", "auto_sync"):
                del freq[fkey][k]
        for k, v in fval.items():
            freq[fkey].setdefault(k, v)
    return {"frequencies": freq, "qmt_url": merged.get("qmt_url", "http://localhost:9000")}


def update_settings(s: dict) -> dict:
    """Update data settings in system_settings table."""
    # Read current, merge update, persist
    current = {}
    rows = query("SELECT value FROM system_settings WHERE key = 'data'")
    if rows:
        val = rows[0]["value"]
        if isinstance(val, str):
            val = json.loads(val)
        current = val

    merged = _deep_merge(current, s)

    # Sanitize frequencies
    freq = merged.get("frequencies", {})
    for fkey, fval in _DEFAULT_FREQ.items():
        if fkey not in freq:
            freq[fkey] = dict(fval)
        for k in list(freq[fkey].keys()):
            if k not in ("retention_days", "auto_sync"):
                del freq[fkey][k]
        for k, v in fval.items():
            freq[fkey].setdefault(k, v)

    payload = {"frequencies": freq}
    if "qmt_url" in merged:
        payload["qmt_url"] = merged["qmt_url"]

    execute(
        "INSERT INTO system_settings (key, value, updated_at) "
        "VALUES ('data', %s, NOW()) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()",
        (json.dumps(payload),),
    )
    return {"frequencies": freq, "qmt_url": payload.get("qmt_url", "http://localhost:9000")}


# ── History helpers ──────────────────────────────────────────────

def start_sync_run(target: str, total_symbols: int = 0) -> int:
    """Insert a running sync record and return its id."""
    import time
    ts = time.time()
    task_id = f"sync_{target}_{int(ts)}"
    execute(
        """INSERT INTO sync_run_history (task_id, task_name, target, status, progress, started_at, log)
           VALUES (%s, %s, %s, 'running', 0, NOW(), '')""",
        (task_id, f"sync_{target}", target),
    )
    rows = query("SELECT id FROM sync_run_history WHERE task_id = %s", (task_id,))
    return rows[0]["id"] if rows else 0


def record_sync_history(target: str, status: str, stored: int, skipped: int, failed: int, duration_sec: int, log: str = "", error: str = "", run_id: int = 0) -> None:
    if run_id > 0:
        execute(
            """UPDATE sync_run_history SET status = %s, progress = 100, finished_at = NOW(), duration_sec = %s,
               symbols_stored = %s, symbols_skipped = %s, symbols_failed = %s, log = %s, error = %s
               WHERE id = %s""",
            (status, duration_sec, stored, skipped, failed, log, error, run_id),
        )
    else:
        execute(
            """INSERT INTO sync_run_history (task_id, task_name, target, status, progress, started_at, finished_at,
               symbols_stored, symbols_skipped, symbols_failed, log, error)
               VALUES (%s, %s, %s, %s, %s, NOW(), NOW(), %s, %s, %s, %s, %s)""",
            (target, f"sync_{target}", target, status, 100.0, stored, skipped, failed, log, error),
        )
