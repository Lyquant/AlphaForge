"""Per-bar execution context for user-authored Python indicators."""

from __future__ import annotations

import math
import types
from dataclasses import dataclass
from datetime import date as _date
from typing import Any

import numpy as np

from backend.runtime.outputs import OutputCollector, OutputLimits


@dataclass(frozen=True)
class Bar:
    index: int
    time: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float
    symbol: str
    timeframe: str

    @property
    def hl2(self) -> float:
        return (self.high + self.low) / 2.0

    @property
    def hlc3(self) -> float:
        return (self.high + self.low + self.close) / 3.0

    @property
    def ohlc4(self) -> float:
        return (self.open + self.high + self.low + self.close) / 4.0

    @property
    def weekday(self) -> int:
        return _date.fromisoformat(self.time).weekday()


class SeriesView:
    """A read-only view of one field up to the current bar.

    Negative indexes count back from the current bar (`view[-1]` is the current
    value), non-negative indexes are absolute. Future bars are unreachable.
    """

    __slots__ = ("_values", "_ctx")

    def __init__(self, values: np.ndarray, ctx: Context):
        self._values = values
        self._ctx = ctx

    def _resolve(self, index: int) -> int:
        position = self._ctx.index + 1 + index if index < 0 else index
        if position < 0 or position > self._ctx.index:
            raise IndexError("series index is outside the available history")
        return position

    def __getitem__(self, index: int) -> float:
        return float(self._values[self._resolve(index)])

    def __len__(self) -> int:
        return self._ctx.index + 1

    def to_numpy(self) -> np.ndarray:
        return self._values[: self._ctx.index + 1]

    def window(self, period: int) -> np.ndarray:
        period = max(1, int(period))
        start = max(0, self._ctx.index - period + 1)
        return self._values[start : self._ctx.index + 1]

    @property
    def last(self) -> float:
        return float(self._values[self._ctx.index])


def _rolling_mean(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    if len(values) < period:
        return out
    cumsum = np.cumsum(np.insert(values, 0, 0.0))
    out[period - 1 :] = (cumsum[period:] - cumsum[:-period]) / period
    return out


def _rolling_max(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    for i in range(period - 1, len(values)):
        out[i] = np.max(values[i - period + 1 : i + 1])
    return out


def _rolling_min(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    for i in range(period - 1, len(values)):
        out[i] = np.min(values[i - period + 1 : i + 1])
    return out


def _rolling_std(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    for i in range(period - 1, len(values)):
        out[i] = np.std(values[i - period + 1 : i + 1], ddof=0)
    return out


def _ema(values: np.ndarray, period: int) -> np.ndarray:
    alpha = 2.0 / (period + 1.0)
    out = np.empty(len(values))
    if len(values) == 0:
        return out
    out[0] = values[0]
    for i in range(1, len(values)):
        out[i] = alpha * values[i] + (1.0 - alpha) * out[i - 1]
    return out


def _rsi(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    delta = np.diff(values)
    gain = np.where(delta > 0, delta, 0.0)
    loss = np.where(delta < 0, -delta, 0.0)
    avg_gain = 0.0
    avg_loss = 0.0
    for i in range(1, len(values)):
        if i <= period:
            avg_gain += gain[i - 1] / period
            avg_loss += loss[i - 1] / period
        else:
            avg_gain = (avg_gain * (period - 1) + gain[i - 1]) / period
            avg_loss = (avg_loss * (period - 1) + loss[i - 1]) / period
        if i >= period:
            if avg_loss == 0.0:
                out[i] = 100.0
            else:
                rs = avg_gain / avg_loss
                out[i] = 100.0 - 100.0 / (1.0 + rs)
    return out


def _rolling_sum(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    if len(values) < period:
        return out
    cumsum = np.cumsum(np.insert(values, 0, 0.0))
    out[period - 1 :] = cumsum[period:] - cumsum[:-period]
    return out


def _rolling_variance(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    for i in range(period - 1, len(values)):
        out[i] = np.var(values[i - period + 1 : i + 1], ddof=0)
    return out


def _rolling_median(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    for i in range(period - 1, len(values)):
        out[i] = np.median(values[i - period + 1 : i + 1])
    return out


def _wma(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    weights = np.arange(1, period + 1, dtype=float)
    weights /= weights.sum()
    for i in range(period - 1, len(values)):
        out[i] = float(np.dot(values[i - period + 1 : i + 1], weights))
    return out


def _hma(values: np.ndarray, period: int) -> np.ndarray:
    half = max(1, period // 2)
    root = max(1, int(round(np.sqrt(period))))
    return _wma(2.0 * _wma(values, half) - _wma(values, period), root)


def _rma(values: np.ndarray, period: int) -> np.ndarray:
    alpha = 1.0 / period
    out = np.empty(len(values))
    if len(values) == 0:
        return out
    out[0] = values[0]
    for i in range(1, len(values)):
        out[i] = alpha * values[i] + (1.0 - alpha) * out[i - 1]
    return out


def _percentile_nearest_rank(values: np.ndarray, period: int, percent: float) -> np.ndarray:
    out = np.full(len(values), np.nan)
    rank = int(np.ceil(percent / 100.0 * period))
    rank = max(1, min(period, rank))
    for i in range(period - 1, len(values)):
        window = np.sort(values[i - period + 1 : i + 1])
        out[i] = float(window[rank - 1])
    return out


def _pivot(values: np.ndarray, left: int, right: int, high: bool) -> np.ndarray:
    out = np.full(len(values), np.nan)
    for i in range(left, len(values) - right):
        window = values[i - left : i + right + 1]
        if np.isnan(window).any():
            continue
        extreme = np.max(window) if high else np.min(window)
        if extreme == values[i]:
            out[i + right] = float(values[i])
    return out


class _TA:
    def __init__(self, ctx: Context):
        self._ctx = ctx
        self._cache: dict[tuple[Any, ...], np.ndarray] = {}

    def _field(self, source: Any) -> tuple[np.ndarray, bool]:
        ctx = self._ctx
        if isinstance(source, SeriesView):
            return source.to_numpy(), True
        name = "close" if source is None else str(source)
        if name in ("open", "high", "low", "close", "volume"):
            return getattr(ctx, name)._values, False
        if name == "hl2":
            return ctx.hl2._values, False
        if name == "hlc3":
            return ctx.hlc3._values, False
        if name == "ohlc4":
            return ctx.ohlc4._values, False
        raise ValueError(f"unknown source '{name}'")

    def _compute(self, key: tuple[Any, ...], values: np.ndarray, builder: Any) -> float:
        if key[-1] is True:
            result = builder(values)
            return float(result[-1]) if len(result) else math.nan
        if key not in self._cache:
            self._cache[key] = builder(values)
        result = self._cache[key]
        index = self._ctx.index
        return float(result[index]) if index < len(result) else math.nan

    @staticmethod
    def _args(period: Any, source: Any) -> tuple[int, Any]:
        if isinstance(period, SeriesView):
            period, source = source, period
        return max(1, int(period)), source

    def sma(self, period: Any, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)
        return self._compute(
            ("sma", n, id(src) if isinstance(src, SeriesView) else src, prefix),
            values,
            lambda v: _rolling_mean(v, n),
        )

    def ema(self, period: Any, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)
        return self._compute(
            ("ema", n, id(src) if isinstance(src, SeriesView) else src, prefix),
            values,
            lambda v: _ema(v, n),
        )

    def highest(self, period: Any, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)
        return self._compute(
            ("highest", n, id(src) if isinstance(src, SeriesView) else src, prefix),
            values,
            lambda v: _rolling_max(v, n),
        )

    def lowest(self, period: Any, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)
        return self._compute(
            ("lowest", n, id(src) if isinstance(src, SeriesView) else src, prefix),
            values,
            lambda v: _rolling_min(v, n),
        )

    def stdev(self, period: Any, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)
        return self._compute(
            ("stdev", n, id(src) if isinstance(src, SeriesView) else src, prefix),
            values,
            lambda v: _rolling_std(v, n),
        )

    def atr(self, period: int) -> float:
        ctx = self._ctx
        if ("atr", period) not in self._cache:
            high = ctx.high._values
            low = ctx.low._values
            close = ctx.close._values
            previous = np.roll(close, 1)
            previous[0] = close[0]
            true_range = np.maximum(
                high - low, np.maximum(np.abs(high - previous), np.abs(low - previous))
            )
            self._cache[("atr", period)] = _ema(true_range, period)
        return float(self._cache[("atr", period)][ctx.index])

    def rsi(self, period: int) -> float:
        ctx = self._ctx
        if ("rsi", period) not in self._cache:
            self._cache[("rsi", period)] = _rsi(ctx.close._values, period)
        return float(self._cache[("rsi", period)][ctx.index])

    def rma(self, period: Any, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)
        key = ("rma", n, id(src) if isinstance(src, SeriesView) else src, prefix)
        return self._compute(key, values, lambda v: _rma(v, n))

    def wma(self, period: Any, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)
        key = ("wma", n, id(src) if isinstance(src, SeriesView) else src, prefix)
        return self._compute(key, values, lambda v: _wma(v, n))

    def hma(self, period: Any, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)
        key = ("hma", n, id(src) if isinstance(src, SeriesView) else src, prefix)
        return self._compute(key, values, lambda v: _hma(v, n))

    def variance(self, period: Any, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)
        key = ("variance", n, id(src) if isinstance(src, SeriesView) else src, prefix)
        return self._compute(key, values, lambda v: _rolling_variance(v, n))

    def median(self, period: Any, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)
        key = ("median", n, id(src) if isinstance(src, SeriesView) else src, prefix)
        return self._compute(key, values, lambda v: _rolling_median(v, n))

    def percentile_nearest_rank(self, period: Any, percent: float, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)
        key = ("pnr", n, float(percent), id(src) if isinstance(src, SeriesView) else src, prefix)
        return self._compute(key, values, lambda v: _percentile_nearest_rank(v, n, float(percent)))

    def change(self, period: Any = 1, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)

        def build(v: np.ndarray) -> np.ndarray:
            out = np.full(len(v), np.nan)
            if n < len(v):
                out[n:] = v[n:] - v[:-n]
            return out

        key = ("change", n, id(src) if isinstance(src, SeriesView) else src, prefix)
        return self._compute(key, values, build)

    def roc(self, period: Any, source: Any = None) -> float:
        n, src = self._args(period, source)
        values, prefix = self._field(src)

        def build(v: np.ndarray) -> np.ndarray:
            out = np.full(len(v), np.nan)
            if n < len(v):
                previous = np.where(v[:-n] == 0.0, np.nan, v[:-n])
                out[n:] = 100.0 * (v[n:] / previous - 1.0)
            return out

        key = ("roc", n, id(src) if isinstance(src, SeriesView) else src, prefix)
        return self._compute(key, values, build)

    def cum(self, source: Any = None) -> float:
        values, _ = self._field(source)
        return float(np.nansum(values))

    def vwma(self, period: int) -> float:
        ctx = self._ctx
        if ("vwma", period) not in self._cache:
            volume = ctx.volume._values
            price_volume = _rolling_sum(ctx.close._values * volume, period)
            total = _rolling_sum(volume, period)
            self._cache[("vwma", period)] = price_volume / np.where(total == 0.0, np.nan, total)
        return float(self._cache[("vwma", period)][ctx.index])

    def pivothigh(self, left: int, right: int, source: Any = None) -> float:
        values, prefix = self._field(source or "high")
        key = ("pivothigh", int(left), int(right), str(source), prefix)
        return self._compute(key, values, lambda v: _pivot(v, int(left), int(right), True))

    def pivotlow(self, left: int, right: int, source: Any = None) -> float:
        values, prefix = self._field(source or "low")
        key = ("pivotlow", int(left), int(right), str(source), prefix)
        return self._compute(key, values, lambda v: _pivot(v, int(left), int(right), False))

    def crossover(self, first: Any, second: Any) -> bool:
        a = self._pair(first)
        b = self._pair(second)
        if len(a) < 2 or len(b) < 2:
            return False
        return bool(a[-1] > b[-1] and a[-2] <= b[-2])

    def crossunder(self, first: Any, second: Any) -> bool:
        a = self._pair(first)
        b = self._pair(second)
        if len(a) < 2 or len(b) < 2:
            return False
        return bool(a[-1] < b[-1] and a[-2] >= b[-2])

    def _pair(self, value: Any) -> np.ndarray:
        if isinstance(value, SeriesView):
            return value.window(2)
        if isinstance(value, (int, float)):
            return np.array([value, value], dtype=float)
        array = np.asarray(value, dtype=float)
        return array[-2:] if len(array) >= 2 else array


class _Drawing:
    def __init__(self, collector: OutputCollector, kind: str):
        self._collector = collector
        self._kind = kind

    def new(self, *args: Any, **kwargs: Any) -> str:
        payload = dict(kwargs)
        if self._kind == "line" and len(args) >= 4:
            payload.update(x1=args[0], y1=args[1], x2=args[2], y2=args[3])
        elif self._kind == "box" and len(args) >= 4:
            payload.update(left=args[0], top=args[1], right=args[2], bottom=args[3])
        elif self._kind == "label" and len(args) >= 2:
            payload.setdefault("x", args[0])
            payload.setdefault("y", args[1])
            if len(args) >= 3:
                payload.setdefault("text", args[2])
        elif self._kind == "table":
            if args:
                payload.setdefault("position", args[0])
            payload.setdefault("position", "top_right")
            payload.setdefault("rows", 1)
            payload.setdefault("columns", 1)
        return self._collector.add_object(self._kind, payload)

    def update(self, object_id: str, **kwargs: Any) -> None:
        self._collector.update_object(object_id, kwargs)

    def delete(self, object_id: str) -> None:
        self._collector.delete_object(object_id)


class _Table(_Drawing):
    def cell(
        self,
        table_id: str,
        row: int,
        column: int,
        text: Any = "",
        **style: Any,
    ) -> None:
        self._collector.table_cell(table_id, row, column, text, **style)


class _Position:
    size = 0.0
    average_price = math.nan


class Context:
    def __init__(
        self,
        fields: dict[str, np.ndarray],
        timestamps: list[str],
        *,
        symbol: str,
        timeframe: str,
        inputs: dict[str, Any],
        security: dict[str, Any] | None = None,
        syminfo: dict[str, Any] | None = None,
        limits: OutputLimits | None = None,
    ):
        self.symbol = symbol
        self.timeframe = timeframe
        self.index = 0
        self.inputs = inputs
        self.security_data = security or {}
        self.syminfo = types.SimpleNamespace(**(syminfo or {}))
        self._security_cache: dict[tuple[str, str], np.ndarray] = {}
        self._timestamps = timestamps
        size = len(timestamps)
        self._fields = fields
        self.open = SeriesView(fields["open"], self)
        self.high = SeriesView(fields["high"], self)
        self.low = SeriesView(fields["low"], self)
        self.close = SeriesView(fields["close"], self)
        self.volume = SeriesView(fields["volume"], self)
        self.amount = SeriesView(fields.get("amount", np.zeros(size)), self)
        self.hl2 = SeriesView((fields["high"] + fields["low"]) / 2.0, self)
        self.hlc3 = SeriesView((fields["high"] + fields["low"] + fields["close"]) / 3.0, self)
        self.ohlc4 = SeriesView(
            (fields["open"] + fields["high"] + fields["low"] + fields["close"]) / 4.0, self
        )
        self.ta = _TA(self)
        self.outputs = OutputCollector(size, limits)
        self.logs: list[str] = []
        self.line = _Drawing(self.outputs, "line")
        self.box = _Drawing(self.outputs, "box")
        self.label = _Drawing(self.outputs, "label")
        self.table = _Table(self.outputs, "table")
        self.position = _Position()

    def bar(self) -> Bar:
        index = self.index
        return Bar(
            index=index,
            time=self._timestamps[index],
            open=float(self._fields["open"][index]),
            high=float(self._fields["high"][index]),
            low=float(self._fields["low"][index]),
            close=float(self._fields["close"][index]),
            volume=float(self._fields["volume"][index]),
            amount=float(self._fields.get("amount", np.zeros(len(self._timestamps)))[index]),
            symbol=self.symbol,
            timeframe=self.timeframe,
        )

    def plot(self, name: str, value: Any, **kwargs: Any) -> None:
        self.outputs.index = self.index
        self.outputs.plot(name, value, **kwargs)

    def alert(self, message: str, when: Any = True) -> None:
        self.outputs.index = self.index
        self.outputs.alert(message, when)

    def log(self, message: Any) -> None:
        if len(self.logs) < 200:
            self.logs.append(str(message)[:500])

    def security(self, timeframe: str, field: str = "close", lookahead: bool = False) -> SeriesView:
        if lookahead:
            raise NotImplementedError("lookahead=True is not supported; request closed bars")
        key = (str(timeframe), str(field))
        cached = self._security_cache.get(key)
        if cached is not None:
            return SeriesView(cached, self)
        block = self.security_data.get(str(timeframe))
        if block is None:
            raise ValueError(
                f"timeframe '{timeframe}' was not provided; declare "
                f"requires=['security:{timeframe}'] on the indicator"
            )
        raw = block.get(str(field))
        if raw is None:
            raise ValueError(f"timeframe '{timeframe}' has no field '{field}'")
        if len(raw) != len(self._timestamps):
            raise ValueError(f"timeframe '{timeframe}' is not aligned to the current bars")
        array = np.array([np.nan if value is None else float(value) for value in raw], dtype=float)
        self._security_cache[key] = array
        return SeriesView(array, self)

    @property
    def length(self) -> int:
        return len(self._timestamps)

    @property
    def time(self) -> str:
        return self._timestamps[self.index]

    @property
    def dayofweek(self) -> int:
        return _date.fromisoformat(self.time).weekday()

    @property
    def session(self) -> str:
        return str(getattr(self.syminfo, "session", "") or "")

    def buy(self, *args: Any, **kwargs: Any) -> None:
        raise NotImplementedError("strategies land in milestone M5")

    def sell(self, *args: Any, **kwargs: Any) -> None:
        raise NotImplementedError("strategies land in milestone M5")


__all__ = ["Bar", "Context", "SeriesView"]
