"""Daily experiment-ledger summary.

Answers the four questions the ledger exists for:

- how many runs were added yesterday, and which batches finished
- each strategy's current best combination under profit *and* drawdown gates
- which conclusions were drawn without out-of-sample evidence (shown in red)
- which runs/batches are stalled or failed
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from backend.core.db import query

logger = logging.getLogger(__name__)

RED = "\033[31m"
RESET = "\033[0m"

DEFAULT_MIN_NET_PROFIT = 0.0
DEFAULT_MAX_DD_PCT = 30.0
DEFAULT_STAGNANT_HOURS = 2.0
DEFAULT_FAILED_LOOKBACK_DAYS = 7


def _as_datetime(value) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _as_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _num(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _entry(row: dict) -> dict:
    """A JSON-friendly view of one ledger row."""
    return {
        "run_id": str(row.get("run_id") or ""),
        "source": str(row.get("source") or ""),
        "workspace": str(row.get("workspace") or ""),
        "strategy": str(row.get("strategy") or ""),
        "symbol": str(row.get("symbol") or ""),
        "timeframe": str(row.get("timeframe") or ""),
        "batch_id": str(row.get("batch_id") or ""),
        "stage": str(row.get("stage") or ""),
        "status": str(row.get("status") or ""),
        "net_profit": _num(row.get("net_profit")),
        "max_dd_pct": _num(row.get("max_dd_pct")),
        "sharpe": _num(row.get("sharpe")),
        "is_out_of_sample": bool(row.get("is_out_of_sample")),
        "oos_window": str(row.get("oos_window") or ""),
        "verdict": str(row.get("verdict") or "pending"),
        "notes": str(row.get("notes") or ""),
        "run_at": _as_datetime(row.get("run_at")).isoformat()
        if row.get("run_at") is not None
        else "",
    }


def _concluded(entry: dict) -> bool:
    """A verdict or a written note means someone drew a conclusion."""
    return entry["verdict"] != "pending" or bool(entry["notes"].strip())


def _beats(candidate: dict, current: dict) -> bool:
    def rank(item: dict) -> tuple:
        return (
            item["net_profit"] or float("-inf"),
            item["sharpe"] or float("-inf"),
            -(item["max_dd_pct"] or float("inf")),
        )

    return rank(candidate) > rank(current)


def summarize(
    rows: list[dict],
    *,
    day: date | datetime | str | None = None,
    min_net_profit: float = DEFAULT_MIN_NET_PROFIT,
    max_dd_pct: float = DEFAULT_MAX_DD_PCT,
    stagnant_hours: float = DEFAULT_STAGNANT_HOURS,
    failed_lookback_days: int = DEFAULT_FAILED_LOOKBACK_DAYS,
    now: datetime | None = None,
) -> dict:
    """Build the daily report from ledger rows (pure; no database access)."""
    now = now or datetime.now(UTC)
    target = _as_date(day) if day is not None else (now - timedelta(days=1)).date()

    entries = [_entry(row) for row in rows]
    by_batch: dict[str, list[dict]] = defaultdict(list)
    for entry in entries:
        if entry["batch_id"]:
            by_batch[entry["batch_id"]].append(entry)

    day_entries = [
        entry for entry in entries if entry["run_at"] and _as_date(entry["run_at"]) == target
    ]
    new_batches = sorted({entry["batch_id"] for entry in day_entries if entry["batch_id"]})

    completed_batches = []
    for batch_id, members in sorted(by_batch.items()):
        active_today = any(
            member["run_at"] and _as_date(member["run_at"]) == target for member in members
        )
        if active_today and all(member["status"] == "done" for member in members):
            completed_batches.append({"batch_id": batch_id, "runs": len(members)})

    best: dict[str, dict] = {}
    for entry in entries:
        if entry["status"] != "done":
            continue
        if entry["net_profit"] is None or entry["max_dd_pct"] is None:
            continue
        if entry["net_profit"] < min_net_profit or entry["max_dd_pct"] > max_dd_pct:
            continue
        key = entry["strategy"] or entry["run_id"]
        if key not in best or _beats(entry, best[key]):
            best[key] = entry

    # Conclusions without out-of-sample evidence are the ones to distrust.
    unsupported = [
        entry
        for entry in entries
        if entry["status"] == "done" and _concluded(entry) and not entry["is_out_of_sample"]
    ]

    stalled = []
    for entry in entries:
        if entry["status"] != "running" or not entry["run_at"]:
            continue
        age = now - _as_datetime(entry["run_at"])
        if age > timedelta(hours=stagnant_hours):
            stalled.append({**entry, "age_hours": round(age.total_seconds() / 3600, 2)})

    failed = [
        entry
        for entry in entries
        if entry["status"] == "failed"
        and entry["run_at"]
        and now - _as_datetime(entry["run_at"]) <= timedelta(days=failed_lookback_days)
    ]
    failed_batches = sorted({entry["batch_id"] for entry in failed if entry["batch_id"]})

    return {
        "day": target.isoformat(),
        "thresholds": {
            "min_net_profit": min_net_profit,
            "max_dd_pct": max_dd_pct,
            "stagnant_hours": stagnant_hours,
            "failed_lookback_days": failed_lookback_days,
        },
        "new_runs": len(day_entries),
        "new_batches": new_batches,
        "completed_batches": completed_batches,
        "best": sorted(
            best.values(),
            key=lambda entry: entry["net_profit"] or float("-inf"),
            reverse=True,
        ),
        "unsupported": sorted(unsupported, key=lambda entry: entry["run_at"], reverse=True),
        "stalled": sorted(stalled, key=lambda entry: entry["age_hours"], reverse=True),
        "failed": sorted(failed, key=lambda entry: entry["run_at"], reverse=True),
        "failed_batches": failed_batches,
    }


def _fmt_num(value: float | None, *, sign: bool = False, digits: int = 2) -> str:
    if value is None:
        return "n/a"
    pattern = f"+.{digits}f" if sign else f".{digits}f"
    return format(value, pattern)


def _run_line(entry: dict) -> str:
    dd = entry["max_dd_pct"]
    return (
        f"{entry['run_id']}  strategy={entry['strategy'] or '-'}  "
        f"net={_fmt_num(entry['net_profit'], sign=True)}  "
        f"dd={_fmt_num(dd) + '%' if dd is not None else 'n/a'}  "
        f"sharpe={_fmt_num(entry['sharpe'])}"
    )


def render(report: dict, *, color: bool = False) -> str:
    """Render a summary report as plain text (ANSI red optional)."""
    red = RED if color else "!! "
    reset = RESET if color else ""

    lines = [
        f"实验台账 {report['day']}",
        "=" * 48,
        f"昨日新增: {report['new_runs']} 组",
    ]
    if report["new_batches"]:
        lines.append(f"涉及批次: {', '.join(report['new_batches'])}")
    if report["completed_batches"]:
        done = ", ".join(
            f"{item['batch_id']} ({item['runs']} 组)" for item in report["completed_batches"]
        )
        lines.append(f"完成批次: {done}")
    else:
        lines.append("完成批次: 无")

    gates = report["thresholds"]
    lines.append("")
    lines.append(
        "各策略最优组合 "
        f"(net_profit >= {_fmt_num(gates['min_net_profit'])}, "
        f"max_dd_pct <= {_fmt_num(gates['max_dd_pct'])}):"
    )
    if report["best"]:
        for entry in report["best"]:
            suffix = "" if entry["is_out_of_sample"] else "  [无样本外]"
            line = f"  {_run_line(entry)}{suffix}"
            if not entry["is_out_of_sample"]:
                line = f"{red}{line}{reset}"
            lines.append(line)
    else:
        lines.append("  无（没有组合同时满足净利与回撤门槛）")

    lines.append("")
    lines.append("未做样本外验证即下结论:")
    if report["unsupported"]:
        for entry in report["unsupported"]:
            lines.append(f"{red}  {_run_line(entry)}  verdict={entry['verdict']}{reset}")
    else:
        lines.append("  无")

    lines.append("")
    lines.append(f"停滞 (running > {_fmt_num(gates['stagnant_hours'])}h):")
    if report["stalled"]:
        for entry in report["stalled"]:
            lines.append(f"  {_run_line(entry)}  已停滞 {entry['age_hours']}h")
    else:
        lines.append("  无")

    lines.append("")
    lines.append(f"失败 (最近 {gates['failed_lookback_days']} 天):")
    if report["failed"]:
        for entry in report["failed"]:
            lines.append(f"  {_run_line(entry)}  batch={entry['batch_id'] or '-'}")
        if report["failed_batches"]:
            lines.append(f"  失败批次: {', '.join(report['failed_batches'])}")
    else:
        lines.append("  无")
    return "\n".join(lines)


def _json_default(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.ledger.summary",
        description="Summarize the experiment ledger.",
    )
    parser.add_argument("--date", default="", help="report day (default: yesterday)")
    parser.add_argument("--min-net-profit", type=float, default=DEFAULT_MIN_NET_PROFIT)
    parser.add_argument("--max-dd-pct", type=float, default=DEFAULT_MAX_DD_PCT)
    parser.add_argument("--stagnant-hours", type=float, default=DEFAULT_STAGNANT_HOURS)
    parser.add_argument("--failed-lookback-days", type=int, default=DEFAULT_FAILED_LOOKBACK_DAYS)
    parser.add_argument("--no-collect", action="store_true", help="skip the pre-report upsert")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI red")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of text")
    args = parser.parse_args(argv)

    if not args.no_collect:
        from backend.ledger.collector import collect

        collect()

    rows = query("SELECT * FROM experiment_ledger")
    report = summarize(
        rows,
        day=args.date or None,
        min_net_profit=args.min_net_profit,
        max_dd_pct=args.max_dd_pct,
        stagnant_hours=args.stagnant_hours,
        failed_lookback_days=args.failed_lookback_days,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=_json_default))
    else:
        color = sys.stdout.isatty() and not args.no_color
        print(render(report, color=color))
    return 0


if __name__ == "__main__":  # pragma: no cover
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())


__all__ = ["render", "summarize"]
