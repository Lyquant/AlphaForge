"""Qlib access layer — the single seam between this platform and Qlib's data.

Everything market-data shaped goes through here. Callers use our `000001.SZ`
symbol convention; this store already names instruments that way, so no symbol
translation is involved.

Price semantics: `$close` is Qlib's **adjusted** close (raw = `$close / $factor`).
Feature research uses it directly — returns match the unadjusted series and the
adjusted series does not drift retroactively the way a forward-adjusted one does.

Index order: frames keep Qlib's native `(instrument, datetime)` MultiIndex rather
than `(date, symbol)`, because that is what `qlib.contrib.eva.calc_ic` and the
processors expect. Callers that need a date-major shape should `.swaplevel()`.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from datetime import date
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

DEFAULT_MARKETS = ["all", "stocks", "csi300"]

# Adjustment factor, limit-up/down, suspension and ST flags come straight from the
# store, so backtests can honour real A-share trading constraints.
BASE_FIELDS = ("open", "high", "low", "close", "volume", "amount", "factor")

_init_lock = threading.Lock()
_initialized = False


def is_compute_enabled() -> bool:
    """Whether Qlib compute and on-demand evaluation are enabled.

    Cloud deployments set COMPUTE_ENABLED=false to skip Qlib init, the
    /api/factor/compute routes, and the in-process compute worker pool.
    Local dev defaults to enabled.
    """
    return os.environ.get("COMPUTE_ENABLED", "true").lower() in ("true", "1", "yes")


class QlibStoreUnavailable(RuntimeError):
    """Raised when a code path needs the Qlib data store but no QLIB_PROVIDER_URI is set.

    Cloud deployments run with COMPUTE_ENABLED=false and have no Qlib binary
    store; this distinguishes the missing-env-var case from a real init failure.
    """


def provider_uri() -> str:
    """Resolve the Qlib data directory from QLIB_PROVIDER_URI.

    Raises QlibStoreUnavailable when the env var is unset — there is no
    machine-specific fallback. Local dev must export QLIB_PROVIDER_URI; cloud
    never calls this path because compute is gated behind is_compute_enabled().
    """
    env = os.environ.get("QLIB_PROVIDER_URI")
    if not env:
        raise QlibStoreUnavailable(
            "QLIB_PROVIDER_URI is not set. Set it to the Qlib binary store path "
            "(local dev) or run with COMPUTE_ENABLED=false (cloud)."
        )
    return str(Path(env).expanduser())


def ensure_init() -> None:
    """Initialize Qlib once per process. Safe to call from worker threads."""
    global _initialized
    if _initialized:
        return
    if not is_compute_enabled():
        raise QlibStoreUnavailable(
            "Cannot init Qlib: COMPUTE_ENABLED is false"
        )
    with _init_lock:
        if _initialized:
            return
        import qlib

        qlib.init(provider_uri=provider_uri(), region="cn")
        _initialized = True
        logger.info("Qlib initialized: %s", provider_uri())


def qlib_version() -> str:
    """The Qlib engine version expressions here are evaluated by."""
    import qlib

    return str(qlib.__version__)


def _field(expr: str) -> str:
    """Accept 'close' as well as '$close'; leave full expressions untouched."""
    expr = expr.strip()
    if expr in BASE_FIELDS:
        return f"${expr}"
    return expr


_FIELD_REF_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")


def referenced_fields(expression: str) -> list[str]:
    """The field names an expression reads, without the ``$``, in first-seen order."""
    seen: dict[str, None] = {}
    for name in _FIELD_REF_RE.findall(expression):
        seen.setdefault(name, None)
    return list(seen)


def store_fields() -> list[str]:
    """The field names this store can serve, without the ``$``.

    Read from the store's own layout (``features/<instrument>/<field>.<freq>.bin``)
    because Qlib exposes no field-enumeration API. A handful of instruments is
    sampled: the dump script writes one uniform schema across symbols.

    Returns an empty list when the data store is unreachable (cloud deploys
    without Qlib). Callers that depend on field validation — registration
    in particular — must treat the empty case as "skip field check" rather
    than "no fields exist".
    """
    try:
        uri = provider_uri()
    except QlibStoreUnavailable as e:
        logger.debug("Qlib store unavailable: %s", e)
        return []
    features = Path(uri) / "features"
    try:
        instruments = sorted(p for p in features.iterdir() if p.is_dir())
    except OSError as e:
        logger.warning("Cannot enumerate Qlib fields from %s: %s", features, e)
        return []
    names: set[str] = set()
    for inst in instruments[:5]:
        names.update(f.name.split(".")[0] for f in inst.glob("*.bin"))
    return sorted(names)


def unknown_fields(expression: str) -> list[str]:
    """Fields an expression reads that this store cannot serve.

    An expression is not self-contained: it is only meaningful against the fields
    its author's store had. Empty when the store is unreadable — registration
    stores metadata, so it should not depend on the data being reachable.
    """
    known = set(store_fields())
    if not known:
        logger.warning("Skipping field validation: store fields unavailable")
        return []
    return [f for f in referenced_fields(expression) if f not in known]


# ── universe / calendar / stats ──────────────────────────────────────────────


def get_markets() -> list[str]:
    """Market groups available for universe selection."""
    ensure_init()
    from qlib.data import D

    found = []
    for market in DEFAULT_MARKETS:
        try:
            if D.list_instruments(D.instruments(market), as_list=True):
                found.append(market)
        except Exception as e:
            logger.debug("market %s unavailable: %s", market, e)
    return found


def get_universe(market: str = "all", start_date: str = "", end_date: str = "") -> list[str]:
    """Symbols listed in `market`, optionally restricted to a date range."""
    ensure_init()
    from qlib.data import D

    kwargs = {}
    if start_date:
        kwargs["start_time"] = start_date
    if end_date:
        kwargs["end_time"] = end_date
    return list(D.list_instruments(D.instruments(market=market), as_list=True, **kwargs))


def trading_calendar(start_date: str = "", end_date: str = "") -> pd.DatetimeIndex:
    ensure_init()
    from qlib.data import D

    kwargs = {}
    if start_date:
        kwargs["start_time"] = start_date
    if end_date:
        kwargs["end_time"] = end_date
    return D.calendar(freq="day", **kwargs)


def latest_date() -> date | None:
    cal = trading_calendar()
    return cal[-1].date() if len(cal) else None


def stats(include_universe: bool = False) -> dict:
    """Store summary for health/diagnostics pages.

    Counting instruments scans the whole instruments file, so it is opt-in —
    the default form is cheap enough to call from a periodic health check.

    Returns a partial summary when Qlib is unavailable (cloud deploys):
    fields and universe are omitted rather than failing the health endpoint.
    """
    try:
        uri = provider_uri()
    except QlibStoreUnavailable as e:
        out = {
            "provider_uri": None,
            "qlib_version": qlib_version(),
            "compute_enabled": is_compute_enabled(),
            "error": str(e),
        }
        return out
    cal = trading_calendar()
    out = {
        "provider_uri": uri,
        "qlib_version": qlib_version(),
        "compute_enabled": is_compute_enabled(),
        "markets": get_markets(),
        "fields": store_fields(),
        "min_date": cal[0].date().isoformat() if len(cal) else None,
        "max_date": cal[-1].date().isoformat() if len(cal) else None,
        "trading_days": len(cal),
    }
    if include_universe:
        out["symbols"] = len(get_universe("all"))
    return out


# ── evaluation ───────────────────────────────────────────────────────────────


def evaluate(
    expressions: list[str],
    symbols: list[str] | None = None,
    start_date: str = "",
    end_date: str = "",
    market: str = "all",
) -> pd.DataFrame:
    """Evaluate Qlib expressions for a set of symbols.

    Columns are named exactly as the expressions were given, so callers can look
    their factor back up by the string they registered.
    """
    ensure_init()
    from qlib.data import D

    if not expressions:
        return pd.DataFrame()
    universe = symbols if symbols is not None else get_universe(market)
    if not universe:
        return pd.DataFrame()
    return D.features(universe, [_field(e) for e in expressions], start_time=start_date or None, end_time=end_date or None, freq="day")


def forward_returns(
    symbols: list[str] | None = None,
    start_date: str = "",
    end_date: str = "",
    periods: int = 1,
) -> pd.Series:
    """Forward return over `periods` trading days, as a `(instrument, datetime)` Series.

    This is Qlib's own label expression rather than a pandas `shift(-1)`, so it
    stays consistent with whatever calendar the store actually has.
    """
    expr = f"Ref($close,-{int(periods)})/$close-1"
    df = evaluate([expr], symbols=symbols, start_date=start_date, end_date=end_date)
    if df.empty:
        return pd.Series(dtype="float64", name="forward_return")
    out = df.iloc[:, 0]
    out.name = "forward_return"
    return out


# ── cross-sectional processing ───────────────────────────────────────────────

# Qlib processors operate on a Handler-shaped frame: MultiIndex columns whose first
# level is a group name, which `fields_group` then selects. Our expression output is
# flat, so we wrap it on the way in and unwrap on the way out.
_PROCESSORS = {
    "cs_zscore": ("CSZScoreNorm", {"method": "zscore"}),
    "cs_zscore_robust": ("CSZScoreNorm", {"method": "robust"}),
    "cs_rank": ("CSRankNorm", {}),
    "zscore": ("ZScoreNorm", {}),
    "robust_zscore": ("RobustZScoreNorm", {}),
    "minmax": ("MinMaxNorm", {}),
    "fillna": ("Fillna", {}),
    "cs_fillna": ("CSZFillna", {}),
    "dropna": ("DropnaProcessor", {}),
    "process_inf": ("ProcessInf", {}),
    "tanh": ("TanhProcess", {}),
}


def available_processors() -> list[str]:
    return sorted(_PROCESSORS)


def apply_processors(df: pd.DataFrame, processors: list[str], field: str = "feature") -> pd.DataFrame:
    """Run Qlib's processors over an expression result.

    Applied in the order given — normalising then filling is not the same as the
    reverse, so callers control the sequence.
    """
    if df.empty or not processors:
        return df

    from qlib.data.dataset import processor as qlib_processors

    flat = df.columns.get_level_values(-1).tolist()
    grouped = df.copy()
    grouped.columns = pd.MultiIndex.from_product([[field], flat])

    for name in processors:
        if name not in _PROCESSORS:
            logger.warning("Unknown processor %r, skipped", name)
            continue
        cls_name, kwargs = _PROCESSORS[name]
        cls = getattr(qlib_processors, cls_name)
        grouped = cls(fields_group=field, **kwargs)(grouped)

    grouped.columns = flat
    return grouped
