"""Market registry — the physical rules of every asset class the platform knows.

QuantDinger's vocabulary, adopted here so a strategy, an instrument or a bar
means the same thing in both systems:

- **market** — the asset class: ``cn_a``, ``us``, ``hk``, ``crypto``, ``forex``,
  ``futures``. Its display label is QuantDinger's (``CNStock``, ``USStock``…).
- **symbol** — the native code inside that market: ``600000.SH``, ``AAPL``,
  ``BTC/USDT``, ``EURUSD``.
- **instrument_id** — ``MARKET:SYMBOL`` (``us:AAPL``), QuantDinger's
  ``instrument_id`` shape.
- **universe** — a named basket *inside one market* (``all``, ``csi300``). The
  pair (market, universe) is the key; a universe never spans markets.
- **interval** — ``1m,5m,15m,30m,1H,4H,1d,1w``.

Everything physical that differs between markets lives here, so the engine,
backtest and trading modules ask rather than hardcode: lot size, price limits,
T+1, annualisation, cost defaults, which fields exist, and which bar source
serves the market.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from backend.markets.providers import registry as provider_registry

# Canonical intervals, shortest first. Storage supports all of them; a market
# advertises the subset it can currently deliver in ``available_intervals``.
INTERVALS = ("1m", "5m", "15m", "30m", "1H", "4H", "1d", "1w")
EASTMONEY_INTERVALS = ("1m", "5m", "15m", "30m", "1H", "1d")

# Minutes per bar for the intraday intervals. Daily and weekly are calendar
# units, handled from the market's session count instead.
INTERVAL_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1H": 60, "4H": 240}

MARKET_TYPES = ("spot", "swap", "future")

SOURCE_DAILY_BAR = "daily_bar"  # 17-field back-adjusted store (A-share daily)
SOURCE_BARS = "market_bars"  # AlphaForge's own multi-asset store

# Fields the multi-asset / intraday store actually carries. A-share daily bars
# additionally have venue tradability flags; intraday bars do not, so a
# consumer must ask for the fields of the interval it is loading.
BARS_FIELDS = (
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "volume",
    "amount",
    "vwap",
    "pct_chg",
    "factor",
    "raw_open",
    "raw_close",
)

LIVE = "live"  # data flows today
INGESTIBLE = "ingestible"  # a provider on this machine can fill it
PLANNED = "planned"  # catalogued, no provider yet — never faked


class MarketError(ValueError):
    """Unknown market, interval or malformed instrument id."""


@dataclass(frozen=True)
class Exchange:
    exchange_id: str
    name: str


@dataclass(frozen=True)
class MarketSpec:
    key: str
    label: str
    asset_class: str
    currency: str
    timezone: str
    status: str
    data_source: str
    exchanges: tuple[Exchange, ...]
    intervals: tuple[str, ...] = ("1d",)
    available_intervals: tuple[str, ...] = ("1d",)
    market_types: tuple[str, ...] = ("spot",)
    fields: tuple[str, ...] = ("open", "high", "low", "close", "volume")
    symbol_regex: str = ".*"
    symbol_example: str = ""
    lot_size: float = 1
    fractional: bool = False
    price_limits: bool = False
    tick_size: float | None = None
    t_plus_one: bool = False
    bars_per_year: int = 252
    # Minutes the venue is open on a normal trading day, used to turn an
    # intraday bar interval into bars-per-year. 1440 means a 24-hour market.
    session_minutes: int = 1440
    # Days the venue trades per week; 7 for crypto, 5 for everything else.
    trading_days_per_week: int = 5
    universes: tuple[str, ...] = ("all",)
    default_universe: str = "all"
    default_cost_model: dict = field(
        default_factory=lambda: {
            "commission_bps": 0.0,
            "min_commission": 0.0,
            "stamp_duty_bps": 0.0,
            "slippage_bps": 5.0,
        }
    )
    providers: tuple[str, ...] = ()
    note: str = ""

    def as_dict(self) -> dict:
        return {
            "market": self.key,
            "label": self.label,
            "asset_class": self.asset_class,
            "currency": self.currency,
            "timezone": self.timezone,
            "status": self.status,
            "data_source": self.data_source,
            "exchanges": [{"exchange_id": e.exchange_id, "name": e.name} for e in self.exchanges],
            "market_types": list(self.market_types),
            "intervals": list(self.intervals),
            "available_intervals": list(self.available_intervals),
            "fields": list(self.fields),
            "symbol_example": self.symbol_example,
            "symbol_regex": self.symbol_regex,
            "instrument_id_format": f"{self.key}:{self.symbol_example}",
            "lot_size": self.lot_size,
            "fractional": self.fractional,
            "tick_size": self.tick_size,
            "price_limits": self.price_limits,
            "t_plus_one": self.t_plus_one,
            "bars_per_year": self.bars_per_year,
            "session_minutes": self.session_minutes,
            "trading_days_per_week": self.trading_days_per_week,
            "universes": list(self.universes),
            "default_universe": self.default_universe,
            "default_cost_model": dict(self.default_cost_model),
            "providers": list(self.providers),
            "note": self.note,
        }


_CN_FIELDS = (
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "volume",
    "amount",
    "factor",
    "vwap",
    "turn",
    "pct_chg",
    "is_limit_up",
    "is_limit_down",
    "is_suspended",
    "limit_up_price",
    "limit_down_price",
)
_EQUITY_FIELDS = (
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "volume",
    "amount",
    "vwap",
    "pct_chg",
    "factor",
)
_PRICE_FIELDS = ("open", "high", "low", "close", "factor")

REGISTRY: dict[str, MarketSpec] = {
    "cn_a": MarketSpec(
        key="cn_a",
        label="CNStock",
        asset_class="equity",
        currency="CNY",
        timezone="Asia/Shanghai",
        status=LIVE,
        data_source=SOURCE_DAILY_BAR,
        exchanges=(
            Exchange("XSHG", "Shanghai"),
            Exchange("XSHE", "Shenzhen"),
            Exchange("BSE", "Beijing"),
        ),
        intervals=EASTMONEY_INTERVALS,
        available_intervals=EASTMONEY_INTERVALS,
        fields=_CN_FIELDS,
        symbol_regex=r"^[0-9]{6}\.(SH|SZ|BJ)$",
        symbol_example="600000.SH",
        lot_size=100,
        tick_size=0.01,
        price_limits=True,
        t_plus_one=True,
        bars_per_year=252,
        session_minutes=240,
        universes=("all", "stocks", "csi300"),
        default_universe="all",
        default_cost_model={
            "commission_bps": 2.5,
            "min_commission": 5.0,
            "stamp_duty_bps": 5.0,
            "slippage_bps": 10.0,
        },
        providers=provider_registry.history_for("cn_a"),
        note="Served from the daily_bar store; the app reads it only.",
    ),
    "us": MarketSpec(
        key="us",
        label="USStock",
        asset_class="equity",
        currency="USD",
        timezone="America/New_York",
        status=INGESTIBLE,
        data_source=SOURCE_BARS,
        exchanges=(
            Exchange("NASDAQ", "NASDAQ"),
            Exchange("NYSE", "NYSE"),
            Exchange("AMEX", "NYSE American"),
        ),
        intervals=EASTMONEY_INTERVALS,
        available_intervals=EASTMONEY_INTERVALS,
        fields=_EQUITY_FIELDS,
        symbol_regex=r"^[A-Z0-9][A-Z0-9.\-]{0,9}$",
        symbol_example="AAPL",
        lot_size=1,
        tick_size=0.01,
        bars_per_year=252,
        session_minutes=390,
        universes=("all",),
        default_cost_model={
            "commission_bps": 0.5,
            "min_commission": 0.0,
            "stamp_duty_bps": 0.0,
            "slippage_bps": 5.0,
        },
        providers=provider_registry.history_for("us"),
    ),
    "hk": MarketSpec(
        key="hk",
        label="HKStock",
        asset_class="equity",
        currency="HKD",
        timezone="Asia/Hong_Kong",
        status=INGESTIBLE,
        data_source=SOURCE_BARS,
        exchanges=(Exchange("XHKG", "Hong Kong"),),
        intervals=EASTMONEY_INTERVALS,
        available_intervals=EASTMONEY_INTERVALS,
        fields=_EQUITY_FIELDS,
        symbol_regex=r"^[0-9]{5}\.HK$",
        symbol_example="00700.HK",
        lot_size=1,
        bars_per_year=247,
        session_minutes=330,
        default_cost_model={
            "commission_bps": 2.5,
            "min_commission": 0.0,
            "stamp_duty_bps": 10.0,
            "stamp_duty_both_sides": True,
            "slippage_bps": 10.0,
        },
        providers=provider_registry.history_for("hk"),
        note="Daily bars via Eastmoney public klines; no realtime HK feed is required.",
    ),
    "crypto": MarketSpec(
        key="crypto",
        label="Crypto",
        asset_class="crypto",
        currency="USDT",
        timezone="UTC",
        status=INGESTIBLE,
        data_source=SOURCE_BARS,
        exchanges=(Exchange("BINANCE", "Binance"), Exchange("GATE", "Gate.io")),
        intervals=INTERVALS,
        available_intervals=INTERVALS,
        market_types=("spot", "swap"),
        fields=("open", "high", "low", "close", "volume", "amount", "factor"),
        symbol_regex=r"^[A-Z0-9]{2,10}/[A-Z0-9]{2,10}$",
        symbol_example="BTC/USDT",
        lot_size=0.00000001,
        fractional=True,
        bars_per_year=365,
        trading_days_per_week=7,
        default_cost_model={
            "commission_bps": 10.0,
            "min_commission": 0.0,
            "stamp_duty_bps": 0.0,
            "slippage_bps": 5.0,
        },
        providers=provider_registry.history_for("crypto"),
        note="Public Binance market data via data-api.binance.vision; Gate.io is the fallback. No API key needed.",
    ),
    "forex": MarketSpec(
        key="forex",
        label="Forex",
        asset_class="forex",
        currency="USD",
        timezone="UTC",
        status=INGESTIBLE,
        data_source=SOURCE_BARS,
        exchanges=(Exchange("FX", "Interbank"),),
        intervals=INTERVALS,
        available_intervals=EASTMONEY_INTERVALS,
        market_types=("spot",),
        fields=_PRICE_FIELDS,
        symbol_regex=r"^[A-Z]{6}$",
        symbol_example="EURUSD",
        lot_size=1,
        fractional=True,
        bars_per_year=260,
        default_cost_model={
            "commission_bps": 0.0,
            "min_commission": 0.0,
            "stamp_duty_bps": 0.0,
            "slippage_bps": 2.0,
        },
        providers=provider_registry.history_for("forex"),
    ),
    "futures": MarketSpec(
        key="futures",
        label="Futures",
        asset_class="futures",
        currency="USD",
        timezone="UTC",
        status=INGESTIBLE,
        data_source=SOURCE_BARS,
        exchanges=(
            Exchange("COMEX", "COMEX"),
            Exchange("NYMEX", "NYMEX"),
            Exchange("CBOT", "CBOT"),
        ),
        intervals=INTERVALS,
        available_intervals=EASTMONEY_INTERVALS,
        market_types=("future",),
        fields=("open", "high", "low", "close", "volume", "amount", "factor"),
        symbol_regex=r"^[A-Z0-9]{2,12}$",
        symbol_example="GC00Y",
        lot_size=1,
        fractional=True,
        bars_per_year=252,
        session_minutes=1380,
        default_cost_model={
            "commission_bps": 1.0,
            "min_commission": 0.0,
            "stamp_duty_bps": 0.0,
            "slippage_bps": 5.0,
        },
        providers=provider_registry.history_for("futures"),
        universes=("all", "metals"),
        note="Covers metals and energy continuous contracts (COMEX/NYMEX).",
    ),
}

DEFAULT_MARKET = "cn_a"


def get_market(key: str | None) -> MarketSpec:
    """Resolve a market key, with a loud error for legacy universe names."""
    key = (key or DEFAULT_MARKET).strip()
    if key in REGISTRY:
        return REGISTRY[key]
    if key in ("all", "stocks", "csi300"):
        raise MarketError(f"'{key}' is a universe, not a market; pass market=cn_a&universe={key}")
    raise MarketError(f"unknown market '{key}'; expected one of {sorted(REGISTRY)}")


def market_keys() -> list[str]:
    return list(REGISTRY)


def check_interval(market: str, interval: str) -> str:
    spec = get_market(market)
    if interval not in spec.available_intervals:
        raise MarketError(f"interval '{interval}' is not available for {spec.label}")
    return interval


def instrument_id(market: str, symbol: str) -> str:
    """QuantDinger-shaped identity: ``market:SYMBOL`` (symbol normalised)."""
    key = get_market(market).key
    return f"{key}:{normalize_symbol(key, symbol)}"


def parse_instrument_id(value: str) -> tuple[str, str]:
    if ":" not in value:
        raise MarketError(f"instrument id '{value}' must look like market:SYMBOL")
    market, symbol = value.split(":", 1)
    if not symbol:
        raise MarketError(f"instrument id '{value}' has no symbol")
    return get_market(market).key, symbol


def normalize_symbol(market: str, symbol: str) -> str:
    """Upper-case codes for markets whose symbols are case-insensitive."""
    spec = get_market(market)
    text = (symbol or "").strip()
    if not text:
        raise MarketError("symbol must not be empty")
    if spec.key in ("us", "crypto", "forex", "futures"):
        text = text.upper()
    if not re.match(spec.symbol_regex, text):
        raise MarketError(
            f"'{text}' does not look like a {spec.label} symbol ({spec.symbol_example})"
        )
    return text


def available_fields(market: str, interval: str | None = None) -> tuple[str, ...]:
    """Fields a bar read can return for this market and interval.

    ``interval=None`` keeps the market's full field list (daily semantics).
    A-share intraday lives in ``market_bars``, which has no limit/suspension
    flags; the engine derives the price band from the trading rules instead.
    """
    market_spec = get_market(market)
    if interval and interval != "1d" and market_spec.data_source == SOURCE_DAILY_BAR:
        return tuple(field for field in market_spec.fields if field in BARS_FIELDS)
    return market_spec.fields


def panel_fields(market: str, interval: str | None = None) -> tuple[str, ...]:
    """Fields a research panel can expose for this market and interval.

    A-share intraday panels still expose the venue's daily limit/suspension
    flags: the panel loader merges them from the ``daily_bar`` store, so the
    engine can use real limit prices instead of a generic percentage.
    """
    market_spec = get_market(market)
    if interval and interval != "1d" and market_spec.data_source == SOURCE_DAILY_BAR:
        return market_spec.fields
    return available_fields(market, interval)


def daily_only_fields(market: str, interval: str | None = None) -> tuple[str, ...]:
    """Fields that come from the daily store on an intraday panel."""
    market_spec = get_market(market)
    if interval and interval != "1d" and market_spec.data_source == SOURCE_DAILY_BAR:
        return tuple(field for field in market_spec.fields if field not in BARS_FIELDS)
    return ()


def bars_per_year(market: str) -> int:
    return get_market(market).bars_per_year


def periods_per_year(market: str, interval: str = "1d") -> int:
    """Observations per year for annualising a series sampled at ``interval``.

    One definition for every consumer (backtest metrics, portfolio combining),
    so a 1H run on the A-share session (240 minutes) annualises with
    252 × 4 = 1008 bars, not the daily 252.
    """
    spec = get_market(market)
    if interval == "1d":
        return spec.bars_per_year
    if interval == "1w":
        return max(1, round(spec.bars_per_year / spec.trading_days_per_week))
    minutes = INTERVAL_MINUTES.get(interval)
    if not minutes:
        return spec.bars_per_year
    bars_per_session = spec.session_minutes / minutes
    return max(1, round(spec.bars_per_year * bars_per_session))


def is_intraday(interval: str) -> bool:
    return interval not in ("1d", "1w")


__all__ = [
    "DEFAULT_MARKET",
    "Exchange",
    "INGESTIBLE",
    "EASTMONEY_INTERVALS",
    "INTERVALS",
    "LIVE",
    "MARKET_TYPES",
    "MarketError",
    "MarketSpec",
    "PLANNED",
    "REGISTRY",
    "SOURCE_BARS",
    "SOURCE_DAILY_BAR",
    "available_fields",
    "bars_per_year",
    "daily_only_fields",
    "check_interval",
    "get_market",
    "instrument_id",
    "is_intraday",
    "market_keys",
    "normalize_symbol",
    "panel_fields",
    "parse_instrument_id",
    "periods_per_year",
]
