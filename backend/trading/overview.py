"""Trading overview for the Home dashboard.

Quotes and marks are fetched once per market for every account's holdings, so
the dashboard stays cheap as the number of accounts grows.
"""

from __future__ import annotations

from collections import defaultdict

from backend.core.db import query
from backend.markets import bars as market_bars
from backend.markets import quotes, spec
from backend.trading import execution, service


def snapshot() -> dict:
    accounts = service.list_accounts()
    rows = query(
        "SELECT account_id, market, symbol, shares, last_price "
        "FROM trade_positions WHERE shares <> 0"
    )
    positions: dict[str, list[dict]] = defaultdict(list)
    feeds = {
        str(account["account_id"]): str(account.get("quote_feed_id") or "") for account in accounts
    }
    brokers = {
        str(account["account_id"]): str(account.get("broker_id") or "") for account in accounts
    }
    by_feed: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for row in rows:
        account_id = str(row["account_id"])
        market = str(row.get("market") or "cn_a")
        positions[account_id].append(row)
        by_feed[(market, feeds.get(account_id, ""), brokers.get(account_id, ""))].add(
            str(row["symbol"])
        )

    live: dict[tuple[str, str, str], dict] = {}
    marks: dict[str, dict] = {}
    for (market, feed_id, broker_id), symbols in by_feed.items():
        codes = sorted(symbols)
        try:
            live[(market, feed_id, broker_id)] = quotes.snapshot_for(
                quotes.resolve_feed(market, feed_id, broker_id=broker_id), codes
            )
        except Exception:  # noqa: BLE001 - valuation falls back to the close
            live[(market, feed_id, broker_id)] = {}
        try:
            day = market_bars.latest_bar_date(market)
            marks[market] = market_bars.raw_bars(market, day, codes)
        except Exception:  # noqa: BLE001
            marks[market] = {}

    accounts_out = []
    total_equity = 0.0
    total_cash = 0.0
    by_currency: dict[str, dict] = {}
    for account in accounts:
        account_id = str(account["account_id"])
        market = str(account.get("market") or "cn_a")
        held = {str(row["symbol"]): row for row in positions.get(account_id, [])}
        ruleset = execution.ruleset_for(account, list(held))
        prices: dict[str, float] = {}
        for symbol, row in held.items():
            quote = (
                live.get((market, feeds.get(account_id, ""), brokers.get(account_id, "")))
                or {}
            ).get(symbol) or {}
            price = quote.get("price")
            if price is None or float(price) <= 0:
                bar = (marks.get(market) or {}).get(symbol)
                if bar is not None and bar.close == bar.close:
                    price = bar.close
            if price is None or float(price) <= 0:
                price = row.get("last_price")
            if price is not None and float(price) > 0:
                prices[symbol] = float(price)
        summary = execution.summarize(held, float(account["cash"]), prices, ruleset)
        market_value = summary.market_value
        cash = float(account["cash"])
        equity = summary.equity
        currency = spec.get_market(market).currency
        bucket = by_currency.setdefault(
            currency, {"currency": currency, "equity": 0.0, "cash": 0.0, "accounts": 0}
        )
        bucket["equity"] += equity
        bucket["cash"] += cash
        bucket["accounts"] += 1
        total_equity += equity
        total_cash += cash
        accounts_out.append(
            {
                "account_id": account_id,
                "name": account["name"],
                "mode": account["mode"],
                "status": account["status"],
                "cash": cash,
                "market_value": market_value,
                "margin_used": summary.margin_used,
                "equity": equity,
                "positions": len(positions.get(account_id, [])),
                "instance_id": account.get("instance_id") or "",
                "currency": currency,
            }
        )

    pending = query("SELECT count(*) AS n FROM trade_orders WHERE status IN ('pending','partial')")
    running = query(
        "SELECT instance_id, source_id, name, next_run_at, last_run_at, source_version "
        "FROM strategy_instances WHERE status='running' ORDER BY next_run_at NULLS FIRST"
    )
    plans = query(
        "SELECT plan_id, account_id, status, execution_mode, trade_date, created_at "
        "FROM rebalance_plans ORDER BY created_at DESC LIMIT 5"
    )
    unread = query("SELECT count(*) AS n FROM strategy_notifications WHERE is_read=FALSE")
    return {
        "totals": {
            "accounts": len(accounts_out),
            "equity": total_equity,
            "cash": total_cash,
            "pending_orders": int(pending[0]["n"]) if pending else 0,
            "running_instances": len(running),
            "unread_notifications": int(unread[0]["n"]) if unread else 0,
            "by_currency": list(by_currency.values()),
        },
        "accounts": accounts_out,
        "running_instances": running,
        "recent_plans": plans,
    }


def fleet(mode: str = "") -> dict:
    """Fleet counts for the Trading Operations page (no quote fan-out)."""
    accounts = query(
        "SELECT count(*) AS n, COALESCE(SUM(cash), 0) AS cash FROM trade_accounts_view "
        "WHERE (%s = '' OR mode = %s)",
        (mode, mode),
    )
    account_row = accounts[0] if accounts else {"n": 0, "cash": 0}
    status_rows = query(
        "SELECT i.status, count(*) AS n FROM strategy_instances i "
        "LEFT JOIN trade_accounts_view a ON a.account_id=i.account_id "
        "WHERE (%s = '' OR a.mode = %s OR ((i.account_id = '' OR a.account_id IS NULL) AND %s = 'paper')) "
        "GROUP BY i.status",
        (mode, mode, mode),
    )
    by_status = {str(row["status"]): int(row["n"]) for row in status_rows}
    due_row = query(
        "SELECT count(*) AS n FROM strategy_instances i "
        "LEFT JOIN trade_accounts_view a ON a.account_id=i.account_id "
        "WHERE i.status='running' AND i.next_run_at IS NOT NULL AND i.next_run_at <= NOW() "
        "AND (%s = '' OR a.mode = %s OR ((i.account_id = '' OR a.account_id IS NULL) AND %s = 'paper'))",
        (mode, mode, mode),
    )
    unassigned_row = query(
        "SELECT count(*) AS n FROM strategy_instances i "
        "LEFT JOIN trade_accounts_view a ON a.account_id=i.account_id "
        "WHERE i.status='running' AND (i.account_id='' OR a.account_id IS NULL) AND (%s = '' OR %s = 'paper')",
        (mode, mode),
    )
    order_row = query(
        "SELECT count(*) AS n FROM trade_orders o "
        "JOIN trade_accounts_view a ON a.account_id=o.account_id "
        "WHERE o.status IN ('pending','partial') AND (%s = '' OR a.mode = %s)",
        (mode, mode),
    )
    plan_rows = query(
        "SELECT p.status, count(*) AS n FROM rebalance_plans p "
        "JOIN trade_accounts_view a ON a.account_id=p.account_id "
        "WHERE p.status IN ('planned','approved','executing') AND (%s = '' OR a.mode = %s) "
        "GROUP BY p.status",
        (mode, mode),
    )
    plans_by_status = {str(row["status"]): int(row["n"]) for row in plan_rows}
    failed_portfolio = query(
        "SELECT count(*) AS n FROM portfolio_plans p WHERE p.status='failed' AND ("
        "%s = '' OR EXISTS ("
        "  SELECT 1 FROM portfolio_plan_legs l "
        "  JOIN trade_accounts_view a ON a.account_id=l.account_id "
        "  WHERE l.portfolio_plan_id=p.portfolio_plan_id AND a.mode=%s"
        "))",
        (mode, mode),
    )
    unread = query("SELECT count(*) AS n FROM strategy_notifications WHERE is_read=FALSE")

    recent_activity = query(
        "SELECT a.id, a.account_id, a.instance_id, a.action, a.symbol, a.detail, a.created_at "
        "FROM trade_audit a LEFT JOIN trade_accounts_view acc ON acc.account_id=a.account_id "
        "WHERE (%s = '' OR acc.mode = %s) ORDER BY a.id DESC LIMIT 8",
        (mode, mode),
    )
    recent_plans = query(
        "SELECT p.plan_id, p.account_id, p.strategy_id, p.status, p.execution_mode, "
        "       p.trade_date, p.created_at, a.name AS account_name "
        "FROM rebalance_plans p JOIN trade_accounts_view a ON a.account_id=p.account_id "
        "WHERE (%s = '' OR a.mode = %s) "
        "ORDER BY p.created_at DESC LIMIT 5",
        (mode, mode),
    )
    instances = query(
        "SELECT i.instance_id, i.name, i.source_id, i.source_version, i.market, "
        "       i.execution_mode, i.status, i.account_id, i.last_run_at, i.next_run_at, "
        "       a.name AS account_name, s.strategy_name "
        "FROM strategy_instances i "
        "LEFT JOIN trade_accounts_view a ON a.account_id=i.account_id "
        "LEFT JOIN strategies s ON s.strategy_id=i.source_id "
        "WHERE (%s = '' OR a.mode = %s OR ((i.account_id = '' OR a.account_id IS NULL) AND %s = 'paper')) "
        "ORDER BY CASE i.status WHEN 'running' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END, "
        "         i.next_run_at NULLS LAST, i.created_at DESC LIMIT 20",
        (mode, mode, mode),
    )

    running = by_status.get("running", 0)
    paused = by_status.get("paused", 0)
    stopped = by_status.get("stopped", 0)
    due = int(due_row[0]["n"]) if due_row else 0
    pending_orders = int(order_row[0]["n"]) if order_row else 0
    planned = plans_by_status.get("planned", 0)
    approved = plans_by_status.get("approved", 0)
    executing = plans_by_status.get("executing", 0)
    unassigned = int(unassigned_row[0]["n"]) if unassigned_row else 0
    failed_plans = int(failed_portfolio[0]["n"]) if failed_portfolio else 0

    exceptions: list[dict] = []
    if unassigned:
        exceptions.append(
            {
                "kind": "unassigned_instance",
                "severity": "warning",
                "count": unassigned,
                "title": "Running instances without a linked account",
                "link": "/trading?view=instances",
            }
        )
    if planned:
        exceptions.append(
            {
                "kind": "pending_approval",
                "severity": "warning",
                "count": planned,
                "title": "Plans waiting for approval",
                "link": "/trading?view=plans",
            }
        )
    if approved:
        exceptions.append(
            {
                "kind": "ready_to_execute",
                "severity": "info",
                "count": approved,
                "title": "Approved plans ready to execute",
                "link": "/trading?view=plans",
            }
        )
    if executing:
        exceptions.append(
            {
                "kind": "executing",
                "severity": "info",
                "count": executing,
                "title": "Plans currently executing",
                "link": "/trading?view=plans",
            }
        )
    if pending_orders:
        exceptions.append(
            {
                "kind": "pending_orders",
                "severity": "info",
                "count": pending_orders,
                "title": "Pending orders to match",
                "link": "/trading?view=orders&status=pending",
            }
        )
    if failed_plans:
        exceptions.append(
            {
                "kind": "failed_portfolio_plan",
                "severity": "critical",
                "count": failed_plans,
                "title": "Failed multi-account plans",
                "link": "/trading?view=plans",
            }
        )

    return {
        "mode": mode,
        "totals": {
            "accounts": int(account_row["n"]),
            "cash": float(account_row["cash"] or 0.0),
            "instances": running + paused + stopped,
            "running_instances": running,
            "paused_instances": paused,
            "stopped_instances": stopped,
            "due_instances": due,
            "pending_orders": pending_orders,
            "pending_approvals": planned,
            "approved_plans": approved,
            "executing_plans": executing,
            "unread_notifications": int(unread[0]["n"]) if unread else 0,
        },
        "exceptions": exceptions,
        "recent_plans": recent_plans,
        "recent_activity": recent_activity,
        "instances": instances,
    }


__all__ = ["snapshot", "fleet"]
