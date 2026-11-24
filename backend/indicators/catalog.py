"""The technical-indicator library.

An indicator is a named, parameterised series computed from one instrument's
daily bars. The catalog is the audit surface: key, category, parameters,
outputs and the formula behind each one, so the UI can render a parameter form
without hard-coding anything.

Indicators live beside the factor engine rather than inside it: the factor
engine's operator set is pinned to Qlib semantics by the parity gate, and
technical indicators are a different language with their own conventions
(TDX-style recursive SMA, Wilder smoothing, Chinese KDJ/PSI conventions).
"""

from __future__ import annotations

from dataclasses import dataclass

TREND = "trend"
MOMENTUM = "momentum"
VOLATILITY = "volatility"
VOLUME = "volume"

OVERLAY = "overlay"
SUBPANEL = "subpanel"

CATEGORIES = [
    (TREND, "Trend"),
    (MOMENTUM, "Momentum"),
    (VOLATILITY, "Volatility"),
    (VOLUME, "Volume"),
]


@dataclass(frozen=True)
class Param:
    """One tunable parameter of an indicator."""

    name: str
    label: str
    default: int | float
    minimum: int | float
    maximum: int | float
    step: int | float = 1

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "label": self.label,
            "default": self.default,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "step": self.step,
        }


@dataclass(frozen=True)
class Indicator:
    """A technical indicator definition."""

    key: str
    label: str
    category: str
    description: str
    params: tuple[Param, ...]
    outputs: tuple[str, ...]
    panel: str = SUBPANEL
    formula: str = ""

    @property
    def defaults(self) -> dict[str, int | float]:
        return {p.name: p.default for p in self.params}

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "category": self.category,
            "description": self.description,
            "params": [p.as_dict() for p in self.params],
            "outputs": list(self.outputs),
            "panel": self.panel,
            "formula": self.formula,
            "defaults": self.defaults,
        }


def _window(
    name: str = "window",
    label: str = "Window",
    default: int = 20,
    minimum: int = 2,
    maximum: int = 250,
) -> Param:
    return Param(name, label, default, minimum, maximum)


CATALOG: tuple[Indicator, ...] = (
    Indicator(
        key="ma",
        label="MA",
        category=TREND,
        description="Simple moving average of the close.",
        params=(_window(default=20),),
        outputs=("ma",),
        panel=OVERLAY,
        formula="MA(CLOSE, N)",
    ),
    Indicator(
        key="ema",
        label="EMA",
        category=TREND,
        description="Exponential moving average (alpha = 2/(N+1), TDX style).",
        params=(_window(default=20),),
        outputs=("ema",),
        panel=OVERLAY,
        formula="EMA(CLOSE, N)",
    ),
    Indicator(
        key="wma",
        label="WMA",
        category=TREND,
        description="Linearly weighted moving average (weight 1..N, newest heaviest).",
        params=(_window(default=20),),
        outputs=("wma",),
        panel=OVERLAY,
        formula="WMA(CLOSE, N)",
    ),
    Indicator(
        key="boll",
        label="BOLL",
        category=TREND,
        description="Bollinger bands around the moving average.",
        params=(
            _window(default=20),
            Param("k", "Std deviations", 2, 0.5, 5, 0.5),
        ),
        outputs=("upper", "middle", "lower"),
        panel=OVERLAY,
        formula="MID = MA(CLOSE, N); UPPER = MID + K*STD; LOWER = MID - K*STD",
    ),
    Indicator(
        key="macd",
        label="MACD",
        category=TREND,
        description="Moving average convergence divergence.",
        params=(
            Param("fast", "Fast period", 12, 2, 100),
            Param("slow", "Slow period", 26, 3, 200),
            Param("signal", "Signal period", 9, 2, 100),
        ),
        outputs=("dif", "dea", "macd"),
        formula="DIF = EMA(C, FAST) - EMA(C, SLOW); DEA = EMA(DIF, SIGNAL); MACD = 2*(DIF-DEA)",
    ),
    Indicator(
        key="rsi",
        label="RSI",
        category=MOMENTUM,
        description="Relative strength index with Wilder smoothing.",
        params=(_window(default=14, minimum=2, maximum=100),),
        outputs=("rsi",),
        formula="RSI = 100 - 100/(1 + AVG_GAIN/AVG_LOSS)",
    ),
    Indicator(
        key="kdj",
        label="KDJ",
        category=MOMENTUM,
        description="Stochastic oscillator with TDX recursive smoothing.",
        params=(
            _window("n", "RSV period", 9, 2, 250),
            Param("k_period", "K smoothing", 3, 1, 100),
            Param("d_period", "D smoothing", 3, 1, 100),
        ),
        outputs=("k", "d", "j"),
        formula=(
            "RSV = (C - LLV(L,N))/(HHV(H,N) - LLV(L,N))*100; "
            "K = SMA(RSV, M1); D = SMA(K, M2); J = 3K - 2D"
        ),
    ),
    Indicator(
        key="wr",
        label="WR",
        category=MOMENTUM,
        description="Williams %R.",
        params=(_window(default=14, minimum=2, maximum=250),),
        outputs=("wr",),
        formula="WR = -100*(HHV(H,N) - C)/(HHV(H,N) - LLV(L,N))",
    ),
    Indicator(
        key="cci",
        label="CCI",
        category=MOMENTUM,
        description="Commodity channel index over the typical price.",
        params=(_window(default=14, minimum=2, maximum=250),),
        outputs=("cci",),
        formula="CCI = (TP - MA(TP,N)) / (0.015 * MD)",
    ),
    Indicator(
        key="roc",
        label="ROC",
        category=MOMENTUM,
        description="Rate of change over N periods, in percent.",
        params=(_window(default=12, minimum=1, maximum=250),),
        outputs=("roc",),
        formula="ROC = (C / REF(C, N) - 1) * 100",
    ),
    Indicator(
        key="psy",
        label="PSY",
        category=MOMENTUM,
        description="Percentage of up days over the last N periods.",
        params=(_window(default=12, minimum=1, maximum=250),),
        outputs=("psy",),
        formula="PSY = COUNT(C > REF(C,1), N) / N * 100",
    ),
    Indicator(
        key="mfi",
        label="MFI",
        category=MOMENTUM,
        description="Money flow index over the typical price.",
        params=(_window(default=14, minimum=2, maximum=250),),
        outputs=("mfi",),
        formula="MFI = 100 - 100/(1 + POSITIVE_MONEY_FLOW/NEGATIVE_MONEY_FLOW)",
    ),
    Indicator(
        key="bias",
        label="BIAS",
        category=MOMENTUM,
        description="Percentage deviation of the close from its moving average.",
        params=(_window(default=6, minimum=2, maximum=250),),
        outputs=("bias",),
        formula="BIAS = (C - MA(C,N)) / MA(C,N) * 100",
    ),
    Indicator(
        key="atr",
        label="ATR",
        category=VOLATILITY,
        description="Average true range with Wilder smoothing, seeded by the first N-bar mean.",
        params=(_window(default=14, minimum=2, maximum=250),),
        outputs=("atr",),
        formula="TR = MAX(H-L, |H-REF(C,1)|, |L-REF(C,1)|); ATR = Wilder(TR, N), seeded with SMA(TR, N)",
    ),
    Indicator(
        key="std",
        label="STD",
        category=VOLATILITY,
        description="Rolling population standard deviation of the close.",
        params=(_window(default=20),),
        outputs=("std",),
        formula="STD(CLOSE, N)",
    ),
    Indicator(
        key="obv",
        label="OBV",
        category=VOLUME,
        description="On-balance volume.",
        params=(),
        outputs=("obv",),
        formula="OBV = SUM(SIGN(C - REF(C,1)) * VOL)",
    ),
    Indicator(
        key="vol_ma",
        label="Volume MA",
        category=VOLUME,
        description="Moving average of the traded volume.",
        params=(_window("window", "Window", 5, 2, 250),),
        outputs=("vol_ma",),
        panel=OVERLAY,
        formula="MA(VOL, N)",
    ),
)

_BY_KEY = {ind.key: ind for ind in CATALOG}


def get(key: str) -> Indicator | None:
    return _BY_KEY.get(key)


def all_indicators() -> list[dict]:
    return [ind.as_dict() for ind in CATALOG]


__all__ = [
    "CATALOG",
    "CATEGORIES",
    "Indicator",
    "OVERLAY",
    "Param",
    "SUBPANEL",
    "all_indicators",
    "get",
]
