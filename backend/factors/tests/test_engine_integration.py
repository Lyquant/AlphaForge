"""Integration tests for the Qlib-free engine compute/analysis APIs.

These tests exercise the real PostgreSQL metadata database configured by the
root conftest and the external market-data database (``MARKET_DATABASE_URL``).

Scope:
- ``POST /api/factor/compute/single`` lifecycle (queued -> running -> terminal)
  with a single factor and a short csi300 window.
- single-active-job conflict handling and cancellation.
- ``GET /api/factor/analysis`` and ``GET /api/factor/{name}/decay-history``
  payload shape / JSON safety.
- ``resolve_universe`` / ``load_panel`` against the market store.
- Error paths (404 / 400 / 503).

The market DB is read-only; only the metadata DB (and therefore
``market_membership``) is written. Rows are truncated by the root conftest.
"""

from __future__ import annotations

import os
import time
from datetime import date

import pytest

# The app reads MARKET_DATABASE_URL lazily, but set it before importing the
# dashboard so the test run is self-contained. The user's environment wins.
DEFAULT_MARKET_DATABASE_URL = "postgresql://alphaforge:alphaforge@localhost:5432/qlib_cn"
os.environ.setdefault("MARKET_DATABASE_URL", DEFAULT_MARKET_DATABASE_URL)
os.environ.pop("REQUIRE_API_TOKEN", None)
os.environ.pop("ALPHAFORGE_API_TOKEN", None)

from fastapi.testclient import TestClient  # noqa: E402

MARKET = "cn_a"
UNIVERSE = "csi300"
START = "2026-01-01"
END = "2026-03-31"
START_DATE = date.fromisoformat(START)
END_DATE = date.fromisoformat(END)
EXPRESSION = "Ref($close, 5)/$close - 1"
TERMINAL = {"completed", "failed", "cancelled"}
POLL_TIMEOUT = 60.0
POLL_INTERVAL = 0.5


# ── Fixtures ──────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def market_ready():
    """Skip market-dependent tests when the external store cannot be reached."""
    try:
        from backend.core.market_db import init_market_pool, is_available
    except Exception as exc:  # pragma: no cover - import-time failure
        pytest.skip(f"market DB module unavailable: {exc}")
    try:
        init_market_pool()
    except Exception as exc:
        pytest.skip(f"market database unavailable: {exc}")
    if not is_available():
        pytest.skip("market database unavailable")
    yield


@pytest.fixture
def client():
    from backend.dashboard.app import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset_engine_caches():
    """Keep panel/universe/report caches from leaking between tests."""
    from backend.factors import routes_analysis
    from backend.factors.engine import panel, universe

    panel.clear_cache()
    universe.clear_cache()
    with routes_analysis._cache_lock:
        routes_analysis._report_cache.clear()
    yield
    with routes_analysis._cache_lock:
        routes_analysis._report_cache.clear()


@pytest.fixture(autouse=True)
def _cleanup_compute_jobs():
    """Cancel/terminate anything a test left behind, then remove terminal jobs."""
    yield
    from backend.core.db import execute

    execute("UPDATE compute_jobs SET cancel_requested=TRUE WHERE status IN ('queued','running')")
    execute("DELETE FROM compute_jobs WHERE status NOT IN ('queued','running')")


@pytest.fixture
def seeded_csi300(_clean_tables, market_ready) -> list[str]:
    """Seed exactly 300 codes that have bars over the test window's warm-up."""
    from backend.core.db import execute_values
    from backend.core.market_db import market_query

    rows = market_query(
        "SELECT ts_code FROM public.daily_bar "
        "WHERE trade_date BETWEEN %s AND %s "
        "  AND ts_code ~ '^[0-9]{6}\\.(SZ|SH|BJ)$' "
        "GROUP BY ts_code HAVING count(*) >= %s "
        "ORDER BY ts_code LIMIT %s",
        (date(2025, 12, 1), date(2026, 4, 15), 40, 300),
    )
    codes = [row["ts_code"] for row in rows]
    assert len(codes) == 300, f"market store has only {len(codes)} usable codes"

    execute_values(
        None,
        "INSERT INTO universe_membership (market, universe, symbol, in_date, out_date, source) "
        "VALUES %s",
        [("cn_a", "csi300", code, date(1990, 1, 1), None, "integration-test") for code in codes],
    )
    return codes


# ── Helpers ───────────────────────────────────────────────────────────────


def _register(client: TestClient, name: str, expression: str = EXPRESSION) -> None:
    response = client.post(
        "/api/factor/",
        params={"factor_name": name, "expression": expression},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "created", response.text


def _start_single(client: TestClient, name: str) -> str:
    response = client.post(
        "/api/factor/compute/single",
        params={
            "factor_name": name,
            "market": MARKET,
            "universe": UNIVERSE,
            "start_date": START,
            "end_date": END,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "started"
    return str(body["job_id"])


def _wait_for_terminal(client: TestClient, job_id: str, timeout: float = POLL_TIMEOUT) -> dict:
    """Poll the progress endpoint until *job_id* reaches a terminal status."""
    deadline = time.monotonic() + timeout
    last: dict | None = None
    while time.monotonic() < deadline:
        response = client.get("/api/factor/compute/progress")
        assert response.status_code == 200, response.text
        payload = response.json()
        if payload.get("job_id") == job_id or payload.get("task_id") == job_id:
            last = payload
            if payload["status"] in TERMINAL:
                return dict(payload)
        time.sleep(POLL_INTERVAL)
    raise AssertionError(f"job {job_id} did not reach a terminal status in {timeout}s: {last}")


# ── 1. Compute single happy path ──────────────────────────────────────────


def test_compute_single_persists_ic_metrics_and_timeseries(client: TestClient, seeded_csi300):
    from backend.core.db import execute_one, query

    name = "it_compute_single"
    _register(client, name)

    job_id = _start_single(client, name)
    final = _wait_for_terminal(client, job_id)

    assert final["status"] == "completed", final
    assert final["computed"] == 1, final
    assert final["error"] is None, final

    metric = execute_one(
        "SELECT * FROM factor_ic_metrics WHERE factor_name=%s AND market=%s AND universe=%s",
        (name, MARKET, UNIVERSE),
    )
    assert metric is not None, "no factor_ic_metrics row written"
    assert metric["ingest_batch_id"] == ""
    assert metric["symbol_count"] > 0
    assert metric["date_count"] > 0
    assert metric["total_values"] > 0
    assert abs(float(metric["ic_mean"])) <= 1.0

    series = query(
        "SELECT date, ic_value FROM factor_ic_timeseries "
        "WHERE factor_name=%s AND market=%s AND universe=%s ORDER BY date",
        (name, MARKET, UNIVERSE),
    )
    assert series, "no factor_ic_timeseries rows written"
    assert all(row["ic_value"] is not None for row in series)
    assert all(START_DATE <= row["date"] <= END_DATE for row in series), (
        series[0]["date"],
        series[-1]["date"],
    )


# ── 2. Conflict on a second enqueue ───────────────────────────────────────


def test_compute_single_conflicts_with_active_job(client: TestClient, seeded_csi300):
    from backend.core.db import execute

    name = "it_compute_conflict"
    _register(client, name)

    active_id = "cj-it-active-conflict"
    execute(
        "INSERT INTO compute_jobs "
        "(id, job_type, factor_name, market, status, heartbeat_at, started_at) "
        "VALUES (%s, 'single', %s, %s, 'running', NOW(), NOW())",
        (active_id, name, MARKET),
    )
    try:
        response = client.post(
            "/api/factor/compute/single",
            params={
                "factor_name": name,
                "market": MARKET,
            "universe": UNIVERSE,
                "start_date": START,
                "end_date": END,
            },
        )
        assert response.status_code == 409, response.text
        assert "running" in response.json()["detail"].lower()
    finally:
        execute("DELETE FROM compute_jobs WHERE id=%s", (active_id,))


# ── 3. Cancellation (handles the fast-completion race) ────────────────────


def test_cancel_compute(client: TestClient, seeded_csi300):
    name = "it_compute_cancel"
    _register(client, name)

    job_id = _start_single(client, name)
    response = client.post("/api/factor/compute/cancel")

    if response.status_code == 400:
        # The job finished before the cancel request landed; that is a valid
        # outcome for a single-factor short-window job.
        final = _wait_for_terminal(client, job_id)
        assert final["status"] in {"completed", "cancelled"}, final
        return

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "cancelling"
    assert body["job_id"] == job_id

    final = _wait_for_terminal(client, job_id)
    assert final["status"] in {"cancelled", "completed"}, final


def test_cancel_queued_job_marks_it_cancelled(client: TestClient):
    """Deterministic cancel path: a queued job is cancelled in place."""
    from backend.core.db import execute, execute_one

    job_id = "cj-it-queued-cancel"
    execute(
        "INSERT INTO compute_jobs (id, job_type, factor_name, market, status) "
        "VALUES (%s, 'single', 'it_queued', %s, 'queued')",
        (job_id, MARKET),
    )

    response = client.post("/api/factor/compute/cancel")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "cancelling"
    assert body["job_id"] == job_id

    row = execute_one("SELECT * FROM compute_jobs WHERE id=%s", (job_id,))
    assert row is not None
    assert row["status"] == "cancelled"
    assert row["cancel_requested"] is True
    assert row["completed_at"] is not None


def test_cancel_without_active_job_returns_400(client: TestClient):
    response = client.post("/api/factor/compute/cancel")
    assert response.status_code == 400
    assert "no running compute" in response.json()["detail"].lower()


# ── 4. Analysis payload and decay history ─────────────────────────────────


def test_analysis_returns_frontend_contract(client: TestClient, seeded_csi300):
    name = "it_analysis"
    _register(client, name)

    response = client.get(
        "/api/factor/analysis",
        params={
            "factor_name": name,
            "market": MARKET,
            "universe": UNIVERSE,
            "start_date": START,
            "end_date": END,
        },
    )
    assert response.status_code == 200, response.text

    # JSON must be strictly standards-compliant: NaN/Infinity are not valid.
    text = response.text
    assert "NaN" not in text
    assert "Infinity" not in text

    payload = response.json()
    for key in (
        "ic_stats",
        "ic_series",
        "ls_cumulative",
        "group_summary",
        "stats",
        "formula",
        "symbol_count",
        "date_count",
    ):
        assert key in payload, f"missing analysis key: {key}"

    assert payload["formula"] == EXPRESSION
    assert payload["symbol_count"] > 0
    assert payload["date_count"] > 0
    assert isinstance(payload["ic_stats"], dict)
    assert isinstance(payload["ic_series"], list) and payload["ic_series"]
    assert isinstance(payload["ls_cumulative"], list) and payload["ls_cumulative"]
    assert len(payload["group_summary"]) == 2
    assert payload["stats"]["total_dates"] > 0


def test_decay_history_returns_six_periods(client: TestClient, seeded_csi300):
    name = "it_decay"
    _register(client, name)

    response = client.get(
        f"/api/factor/{name}/decay-history",
        params={"market": MARKET,
            "universe": UNIVERSE, "start_date": START, "end_date": END},
    )
    assert response.status_code == 200, response.text
    text = response.text
    assert "NaN" not in text
    assert "Infinity" not in text

    payload = response.json()
    assert payload["periods"] == [1, 2, 3, 5, 10, 20]
    assert len(payload["decay"]) == 6
    assert [row["period"] for row in payload["decay"]] == [1, 2, 3, 5, 10, 20]
    assert all(row["n_dates"] > 0 for row in payload["decay"]), payload["decay"]


# ── 5. Panel / universe unit tests ────────────────────────────────────────


def test_resolve_universe_csi300_returns_300_codes(seeded_csi300):
    from backend.markets import universes

    codes = universes.resolve(MARKET, UNIVERSE, "1d", START_DATE, END_DATE)
    assert len(codes) == 300
    assert len(set(codes)) == 300
    assert set(codes) == set(seeded_csi300)


def test_load_panel_returns_float32_wide_panels_and_reuses_cache(seeded_csi300):
    from backend.factors.engine.panel import load_panel

    kwargs = {
        "start": START_DATE,
        "end": END_DATE,
        "fields": {"close", "volume"},
        "lookback": 5,
        "forward": 3,
    }
    panel = load_panel(MARKET, UNIVERSE, **kwargs)

    assert len(panel.index) > 0
    assert len(panel.columns) > 0
    assert set(panel.fields) == {"close", "volume"}
    for name, frame in panel.fields.items():
        assert frame.dtypes.iloc[0] == "float32", f"{name} is {frame.dtypes.iloc[0]}"
        assert frame.shape == (len(panel.index), len(panel.columns))
        assert frame.index.equals(panel.index)
        assert list(frame.columns) == panel.columns
    assert panel.field("close").notna().any().any()

    # A second identical call hits the panel cache. ``load_panel`` rebuilds the
    # Panel wrapper (analysis window may differ) but shares the frames.
    cached = load_panel(MARKET, UNIVERSE, **kwargs)
    assert cached.fields["close"] is panel.fields["close"]
    assert cached.fields["volume"] is panel.fields["volume"]
    assert cached.index.equals(panel.index)
    assert cached.analysis_start == panel.analysis_start
    assert cached.analysis_end == panel.analysis_end


def test_panel_warmup_and_forward_windows_use_distinct_trade_dates(seeded_csi300):
    from backend.core.market_db import market_query
    from backend.factors.engine.panel import load_panel

    prior = market_query(
        "SELECT DISTINCT trade_date FROM public.daily_bar "
        "WHERE trade_date < %s ORDER BY trade_date DESC LIMIT 5",
        (START_DATE,),
    )
    # load_panel extends the tail by forward + 2 trading days for labels.
    future = market_query(
        "SELECT DISTINCT trade_date FROM public.daily_bar "
        "WHERE trade_date > %s ORDER BY trade_date ASC LIMIT 5",
        (END_DATE,),
    )

    panel = load_panel(
        MARKET, UNIVERSE, start=START_DATE, end=END_DATE, fields={"close"}, lookback=5, forward=3
    )
    assert panel.index[0].date() == prior[-1]["trade_date"]
    assert panel.index[-1].date() == future[-1]["trade_date"]


def test_analysis_ref_factor_covers_every_window_date(client: TestClient, seeded_csi300):
    from backend.core.market_db import market_query

    name = "it_analysis_warmup"
    _register(client, name)

    window_dates = market_query(
        "SELECT DISTINCT trade_date FROM public.daily_bar WHERE trade_date BETWEEN %s AND %s",
        (START_DATE, END_DATE),
    )
    response = client.get(
        "/api/factor/analysis",
        params={
            "factor_name": name,
            "market": MARKET,
            "universe": UNIVERSE,
            "start_date": START,
            "end_date": END,
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    # With a correct 5-day warm-up, every window date has a factor value and a
    # forward return (the end is extended too), so IC is defined everywhere.
    assert payload["stats"]["total_dates"] == len(window_dates)


# ── 6. Error paths ────────────────────────────────────────────────────────


def test_compute_single_404_for_unknown_factor(client: TestClient):
    response = client.post(
        "/api/factor/compute/single",
        params={"factor_name": "it_does_not_exist", "market": MARKET, "universe": UNIVERSE},
    )
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


def test_compute_single_400_for_empty_expression(client: TestClient):
    from backend.core.db import execute

    name = "it_empty_expression"
    execute(
        "INSERT INTO factor_registry (factor_id, factor_name, expression) VALUES (%s, %s, '')",
        ("FAC-IT-EMPTY", name),
    )

    response = client.post(
        "/api/factor/compute/single",
        params={"factor_name": name, "market": MARKET, "universe": UNIVERSE},
    )
    assert response.status_code == 400, response.text
    assert "no expression" in response.json()["detail"].lower()


def test_compute_single_400_for_invalid_market(client: TestClient, seeded_csi300):
    name = "it_invalid_market"
    _register(client, name)

    response = client.post(
        "/api/factor/compute/single",
        params={"factor_name": name, "market": "nasdaq"},
    )
    assert response.status_code == 400, response.text
    assert "unknown market" in response.json()["detail"].lower()


def test_analysis_400_for_invalid_market(client: TestClient, seeded_csi300):
    name = "it_invalid_market_analysis"
    _register(client, name)

    response = client.get(
        "/api/factor/analysis",
        params={"factor_name": name, "market": "nasdaq"},
    )
    assert response.status_code == 400, response.text
    assert "unknown market" in response.json()["detail"].lower()


def test_compute_single_503_when_market_db_unset(client: TestClient, monkeypatch):
    from backend.factors import routes_compute
    from backend.factors.engine.errors import MarketDataError

    name = "it_no_market_db"
    _register(client, name)

    def _missing_dsn() -> None:
        raise MarketDataError("MARKET_DATABASE_URL is not set")

    monkeypatch.setattr(routes_compute, "init_market_pool", _missing_dsn)

    response = client.post(
        "/api/factor/compute/single",
        params={"factor_name": name, "market": MARKET, "universe": UNIVERSE},
    )
    assert response.status_code == 503, response.text
    assert "market_database_url" in response.json()["detail"].lower()


def test_compute_single_503_when_market_db_unreachable(client: TestClient, monkeypatch):
    from backend.factors import routes_compute

    name = "it_market_unreachable"
    _register(client, name)

    monkeypatch.setattr(routes_compute, "init_market_pool", lambda: None)
    monkeypatch.setattr(routes_compute, "is_available", lambda: False)

    response = client.post(
        "/api/factor/compute/single",
        params={"factor_name": name, "market": MARKET, "universe": UNIVERSE},
    )
    assert response.status_code == 503, response.text
    assert "not reachable" in response.json()["detail"].lower()


def test_analysis_503_when_market_db_unreachable(client: TestClient, monkeypatch):
    from backend.factors import routes_analysis

    name = "it_analysis_unreachable"
    _register(client, name)

    monkeypatch.setattr(routes_analysis, "init_market_pool", lambda: None)
    monkeypatch.setattr(routes_analysis, "is_available", lambda: False)

    response = client.get(
        "/api/factor/analysis",
        params={"factor_name": name, "market": MARKET, "universe": UNIVERSE},
    )
    assert response.status_code == 503, response.text
    assert "not reachable" in response.json()["detail"].lower()


def test_analysis_report_is_persisted_and_reused(client: TestClient, seeded_csi300):
    """The detail view must not recompute: the report is stored in PostgreSQL."""
    from backend.core.db import execute_one

    name = "it_analysis_cache"
    _register(client, name)

    params = {
        "factor_name": name,
        "market": MARKET,
            "universe": UNIVERSE,
        "start_date": START,
        "end_date": END,
    }
    first = client.get("/api/factor/analysis", params=params)
    assert first.status_code == 200, first.text
    body = first.json()

    row = execute_one(
        "SELECT count(*) AS n FROM factor_analysis_cache WHERE factor_name=%s", (name,)
    )
    assert row and row["n"] >= 1, "analysis report was not persisted"

    second = client.get("/api/factor/analysis", params=params)
    assert second.status_code == 200, second.text
    assert second.json()["ic_stats"] == body["ic_stats"]
    assert second.json()["ls_cumulative"] == body["ls_cumulative"]


def test_decay_history_uses_the_persisted_report(client: TestClient, seeded_csi300):
    name = "it_decay_cache"
    _register(client, name)

    params = {
        "factor_name": name,
        "market": MARKET,
            "universe": UNIVERSE,
        "start_date": START,
        "end_date": END,
    }
    analysis = client.get("/api/factor/analysis", params=params)
    assert analysis.status_code == 200, analysis.text

    decay = client.get(f"/api/factor/{name}/decay-history", params={
        "market": MARKET,
            "universe": UNIVERSE,
        "start_date": START,
        "end_date": END,
    })
    assert decay.status_code == 200, decay.text
    payload = decay.json()
    assert payload["periods"] == [1, 2, 3, 5, 10, 20]
    assert len(payload["decay"]) == 6
