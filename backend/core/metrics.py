"""Prometheus-style in-process metrics.

Low-cardinality by design: the route label is the FastAPI route template, not
the concrete URL. DB pool and job-queue gauges are sampled at scrape time.
"""

from __future__ import annotations

import threading
from collections import defaultdict

_lock = threading.Lock()
_requests: dict[tuple[str, str, str], int] = defaultdict(int)
_duration_sum: dict[tuple[str, str, str], float] = defaultdict(float)
_duration_count: dict[tuple[str, str, str], int] = defaultdict(int)

_MAX_ROUTES = 200


def observe(method: str, route: str, status: int, seconds: float) -> None:
    key = (method, route or "unknown", str(status))
    with _lock:
        if len(_requests) > _MAX_ROUTES * 10:
            _requests.clear()
            _duration_sum.clear()
            _duration_count.clear()
        _requests[key] += 1
        _duration_sum[key] += seconds
        _duration_count[key] += 1


def _lines_from_http() -> list[str]:
    lines = [
        "# HELP alphaforge_http_requests_total HTTP requests by route and status.",
        "# TYPE alphaforge_http_requests_total counter",
    ]
    with _lock:
        snapshot = list(_requests.items())
        duration_sum = dict(_duration_sum)
        duration_count = dict(_duration_count)
    for (method, route, status), count in sorted(snapshot):
        lines.append(
            f'alphaforge_http_requests_total{{method="{method}",route="{route}",'
            f'status="{status}"}} {count}'
        )
    lines.append("# TYPE alphaforge_http_request_duration_seconds summary")
    for key in sorted({k for k, _ in snapshot}):
        method, route, status = key
        lines.append(
            f'alphaforge_http_request_duration_seconds_sum{{method="{method}",'
            f'route="{route}",status="{status}"}} {duration_sum.get(key, 0.0):.6f}'
        )
        lines.append(
            f'alphaforge_http_request_duration_seconds_count{{method="{method}",'
            f'route="{route}",status="{status}"}} {duration_count.get(key, 0)}'
        )
    return lines


def _lines_from_db() -> list[str]:
    lines: list[str] = []
    try:
        from backend.core import db

        rows = db.query(
            "SELECT job_type, status, count(*) AS n, "
            "EXTRACT(EPOCH FROM NOW() - min(created_at)) AS oldest "
            "FROM compute_jobs WHERE status IN ('queued','running') "
            "GROUP BY job_type, status"
        )
        lines.append("# TYPE alphaforge_jobs gauge")
        for row in rows:
            lines.append(
                f'alphaforge_jobs{{job_type="{row["job_type"]}",status="{row["status"]}"}} '
                f'{int(row["n"])}'
            )
            if row["status"] == "queued" and row["oldest"] is not None:
                lines.append(
                    f'alphaforge_job_oldest_queued_seconds{{job_type="{row["job_type"]}"}} '
                    f'{float(row["oldest"]):.1f}'
                )
        lines.append("# TYPE alphaforge_schema_version gauge")
        try:
            from backend.core.schema_version import current_version

            lines.append(f"alphaforge_schema_version {current_version() or 0}")
        except Exception:
            lines.append("alphaforge_schema_version 0")
        try:
            workers = db.query(
                "SELECT count(*) AS n FROM worker_heartbeats "
                "WHERE last_poll_at > NOW() - interval '2 minutes'"
            )
            lines.append("# TYPE alphaforge_workers gauge")
            lines.append(f"alphaforge_workers {int(workers[0]['n']) if workers else 0}")
        except Exception:
            pass
    except Exception:
        pass

    for name, stats in (("app", _pool_stats("backend.core.db")), ("market", _pool_stats("backend.core.market_db"))):
        if not stats:
            continue
        lines.append("# TYPE alphaforge_db_pool gauge")
        for state, value in stats.items():
            lines.append(f'alphaforge_db_pool{{pool="{name}",state="{state}"}} {value}')
    return lines


def _pool_stats(module_name: str) -> dict:
    try:
        import importlib

        module = importlib.import_module(module_name)
        return dict(module.pool_stats())
    except Exception:
        return {}


def render() -> str:
    lines = _lines_from_http() + _lines_from_db()
    return "\n".join(lines) + "\n"


__all__ = ["observe", "render"]
