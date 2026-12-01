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
    # Outputs that read bars after the plotting bar (Ichimoku's chikou span).
    # They are fine on a chart but must never drive an alert or a backtest.
    lookahead_outputs: tuple[str, ...] = ()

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
            "lookahead_outputs": list(self.lookahead_outputs),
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
    # ── trend / overlay ────────────────────────────────────────────────
    Indicator(
        key="supertrend",
        label="SuperTrend",
        category=TREND,
        description="ATR trailing-stop trend line with a direction flag (1 up, -1 down).",
        params=(
            _window(default=10),
            Param("multiplier", "ATR multiplier", 3, 0.5, 10, 0.5),
        ),
        outputs=("supertrend", "direction"),
        panel=OVERLAY,
        formula="ST = HL2 ± K*ATR(N), ratcheted while the close stays on one side",
    ),
    Indicator(
        key="psar",
        label="PSAR",
        category=TREND,
        description="Parabolic stop and reverse, with an accelerating extreme-point step.",
        params=(
            Param("step", "Step", 0.02, 0.001, 0.1, 0.001),
            Param("max_step", "Max step", 0.2, 0.01, 1, 0.01),
        ),
        outputs=("psar",),
        panel=OVERLAY,
        formula="SAR(i+1) = SAR(i) + AF*(EP - SAR(i)); AF grows by STEP to MAX_STEP",
    ),
    Indicator(
        key="ichimoku",
        label="Ichimoku",
        category=TREND,
        description=(
            "Ichimoku cloud: tenkan, kijun, senkou A/B projected forward by the "
            "kijun period, and the chikou span drawn back by the same period."
        ),
        params=(
            Param("tenkan", "Tenkan period", 9, 2, 250),
            Param("kijun", "Kijun period", 26, 2, 250),
            Param("senkou", "Senkou B period", 52, 2, 250),
        ),
        outputs=("tenkan", "kijun", "senkou_a", "senkou_b", "chikou"),
        panel=OVERLAY,
        formula=(
            "TENKAN = (HHV(N1)+LLV(N1))/2; KIJUN = (HHV(N2)+LLV(N2))/2; "
            "SENKOU_A = (TENKAN+KIJUN)/2 shifted +N2; SENKOU_B = (HHV(N3)+LLV(N3))/2 "
            "shifted +N2; CHIKOU = CLOSE shifted -N2"
        ),
        lookahead_outputs=("chikou",),
    ),
    Indicator(
        key="donchian",
        label="Donchian",
        category=TREND,
        description="Donchian channels: the highest high and lowest low of the window.",
        params=(_window(default=20),),
        outputs=("upper", "middle", "lower"),
        panel=OVERLAY,
        formula="UPPER = HHV(H,N); LOWER = LLV(L,N); MIDDLE = (UPPER+LOWER)/2",
    ),
    Indicator(
        key="keltner",
        label="Keltner",
        category=TREND,
        description="Keltner channels: an EMA with ATR-scaled bands.",
        params=(
            _window(default=20),
            Param("atr_window", "ATR period", 20, 2, 250),
            Param("multiplier", "ATR multiplier", 2, 0.5, 10, 0.5),
        ),
        outputs=("upper", "middle", "lower"),
        panel=OVERLAY,
        formula="MIDDLE = EMA(C,N); UPPER = MIDDLE + K*ATR(M); LOWER = MIDDLE - K*ATR(M)",
    ),
    Indicator(
        key="vwap",
        label="VWAP",
        category=TREND,
        description="Rolling volume-weighted average price over the window.",
        params=(_window(default=20),),
        outputs=("vwap",),
        panel=OVERLAY,
        formula="VWAP = SUM(TP*VOL, N) / SUM(VOL, N); TP = (H+L+C)/3",
    ),
    Indicator(
        key="dema",
        label="DEMA",
        category=TREND,
        description="Double exponential moving average.",
        params=(_window(default=20),),
        outputs=("dema",),
        panel=OVERLAY,
        formula="DEMA = 2*EMA(C,N) - EMA(EMA(C,N),N)",
    ),
    Indicator(
        key="tema",
        label="TEMA",
        category=TREND,
        description="Triple exponential moving average.",
        params=(_window(default=20),),
        outputs=("tema",),
        panel=OVERLAY,
        formula="TEMA = 3*E1 - 3*E2 + E3, where E1 = EMA(C,N), E2 = EMA(E1,N)",
    ),
    Indicator(
        key="hma",
        label="HMA",
        category=TREND,
        description="Hull moving average: a weighted average with reduced lag.",
        params=(_window(default=20),),
        outputs=("hma",),
        panel=OVERLAY,
        formula="HMA = WMA(2*WMA(C,N/2) - WMA(C,N), SQRT(N))",
    ),
    Indicator(
        key="vwma",
        label="VWMA",
        category=TREND,
        description="Volume-weighted moving average of the close.",
        params=(_window(default=20),),
        outputs=("vwma",),
        panel=OVERLAY,
        formula="VWMA = SUM(C*VOL, N) / SUM(VOL, N)",
    ),
    # ── momentum ───────────────────────────────────────────────────────
    Indicator(
        key="adx",
        label="ADX",
        category=MOMENTUM,
        description="Average directional index with the plus and minus directional indicators.",
        params=(_window(default=14),),
        outputs=("adx", "plus_di", "minus_di"),
        formula="DX = 100*|+DI - -DI|/(+DI + -DI); ADX = Wilder(DX, N)",
    ),
    Indicator(
        key="stoch",
        label="Stochastic",
        category=MOMENTUM,
        description="Stochastic oscillator with smoothed %K and %D.",
        params=(
            _window(default=14),
            Param("k_period", "K smoothing", 3, 1, 100),
            Param("d_period", "D smoothing", 3, 1, 100),
        ),
        outputs=("k", "d"),
        formula="K = SMA((C-LLV(L,N))/(HHV(H,N)-LLV(L,N))*100, M1); D = SMA(K, M2)",
    ),
    Indicator(
        key="cmo",
        label="CMO",
        category=MOMENTUM,
        description="Chande momentum oscillator.",
        params=(_window(default=14),),
        outputs=("cmo",),
        formula="CMO = 100*(SUM(UP,N) - SUM(DOWN,N)) / (SUM(UP,N) + SUM(DOWN,N))",
    ),
    Indicator(
        key="tsi",
        label="TSI",
        category=MOMENTUM,
        description="True strength index: double-smoothed momentum, normalized.",
        params=(
            Param("long", "Long period", 25, 2, 250),
            Param("short", "Short period", 13, 2, 250),
        ),
        outputs=("tsi",),
        formula="TSI = 100*EMA(EMA(ΔC,L),S) / EMA(EMA(|ΔC|,L),S)",
    ),
    Indicator(
        key="uo",
        label="Ultimate Oscillator",
        category=MOMENTUM,
        description="Larry Williams' ultimate oscillator over three timeframes.",
        params=(
            Param("window1", "Short period", 7, 2, 250),
            Param("window2", "Medium period", 14, 2, 250),
            Param("window3", "Long period", 28, 2, 250),
        ),
        outputs=("uo",),
        formula="UO = 100*(4*AVG(7) + 2*AVG(14) + AVG(28))/7; AVG(N) = SUM(BP,N)/SUM(TR,N)",
    ),
    Indicator(
        key="ao",
        label="Awesome Oscillator",
        category=MOMENTUM,
        description="Difference between fast and slow simple averages of the median price.",
        params=(
            Param("fast", "Fast period", 5, 2, 250),
            Param("slow", "Slow period", 34, 2, 250),
        ),
        outputs=("ao",),
        formula="AO = SMA((H+L)/2, FAST) - SMA((H+L)/2, SLOW)",
    ),
    Indicator(
        key="dpo",
        label="DPO",
        category=MOMENTUM,
        description="Detrended price oscillator: the close displaced against its average.",
        params=(_window(default=20),),
        outputs=("dpo",),
        formula="DPO = REF(C, N/2+1) - MA(C, N)",
    ),
    Indicator(
        key="coppock",
        label="Coppock Curve",
        category=MOMENTUM,
        description="Weighted average of two long rate-of-change legs.",
        params=(
            Param("roc1", "First ROC period", 14, 2, 250),
            Param("roc2", "Second ROC period", 11, 2, 250),
            Param("window", "WMA period", 10, 2, 250),
        ),
        outputs=("coppock",),
        formula="COPPOCK = WMA(ROC(C,14) + ROC(C,11), 10)",
    ),
    Indicator(
        key="trix",
        label="TRIX",
        category=MOMENTUM,
        description="Rate of change of a triple-smoothed exponential average.",
        params=(_window(default=15),),
        outputs=("trix",),
        formula="TRIX = 100*(E3 - REF(E3,1))/REF(E3,1), E3 = EMA(EMA(EMA(C,N),N),N)",
    ),
    Indicator(
        key="ppo",
        label="PPO",
        category=MOMENTUM,
        description="Percentage price oscillator with its signal line.",
        params=(
            Param("fast", "Fast period", 12, 2, 250),
            Param("slow", "Slow period", 26, 2, 250),
            Param("signal", "Signal period", 9, 2, 250),
        ),
        outputs=("ppo", "signal"),
        formula="PPO = 100*(EMA(C,FAST) - EMA(C,SLOW))/EMA(C,SLOW); SIGNAL = EMA(PPO, M)",
    ),
    Indicator(
        key="aroon",
        label="Aroon",
        category=MOMENTUM,
        description="Aroon up, down and the oscillator between them.",
        params=(_window(default=25),),
        outputs=("aroon_up", "aroon_down", "aroon_osc"),
        formula="UP = 100*(N - BARS_SINCE(HHV(H,N+1)))/N; DOWN likewise on LLV(L,N+1)",
    ),
    Indicator(
        key="wavetrend",
        label="WaveTrend",
        category=MOMENTUM,
        description="WaveTrend oscillator (LazyBear): two smoothed, normalized channel lines.",
        params=(
            Param("channel", "Channel length", 10, 2, 250),
            Param("average", "Average length", 21, 2, 250),
        ),
        outputs=("wt1", "wt2"),
        formula="CI = (AP-ESA)/(0.015*EMA(|AP-ESA|,N1)); WT1 = EMA(CI,N2); WT2 = SMA(WT1,4)",
    ),
    Indicator(
        key="squeeze_momentum",
        label="Squeeze Momentum",
        category=MOMENTUM,
        description="LazyBear squeeze momentum: TTM squeeze flag plus a regression momentum value.",
        params=(
            _window(default=20),
            Param("bb_mult", "Bollinger multiplier", 2, 0.5, 10, 0.5),
            Param("kc_mult", "Keltner multiplier", 1.5, 0.5, 10, 0.5),
        ),
        outputs=("momentum", "squeeze"),
        formula=("SQUEEZE = BB inside KC; MOMENTUM = LINREG(C - AVG(DONCHIAN_MID, SMA(C,N)), N)"),
    ),
    # ── volatility ─────────────────────────────────────────────────────
    Indicator(
        key="bbwidth",
        label="Bollinger Width",
        category=VOLATILITY,
        description="Bollinger band width as a percentage of the middle band.",
        params=(
            _window(default=20),
            Param("k", "Std deviations", 2, 0.5, 5, 0.5),
        ),
        outputs=("bbwidth",),
        formula="BBW = (UPPER - LOWER)/MIDDLE*100",
    ),
    Indicator(
        key="bbpct",
        label="Bollinger %B",
        category=VOLATILITY,
        description="Position of the close inside the Bollinger bands, in percent.",
        params=(
            _window(default=20),
            Param("k", "Std deviations", 2, 0.5, 5, 0.5),
        ),
        outputs=("bbpct",),
        formula="%B = (C - LOWER)/(UPPER - LOWER)*100",
    ),
    Indicator(
        key="choppiness",
        label="Choppiness",
        category=VOLATILITY,
        description="Choppiness index: 100 means sideways, 0 means a clean trend.",
        params=(_window(default=14),),
        outputs=("chop",),
        formula="CHOP = 100*LOG10(SUM(TR,N)/(HHV(H,N)-LLV(L,N)))/LOG10(N)",
    ),
    Indicator(
        key="natr",
        label="NATR",
        category=VOLATILITY,
        description="Average true range normalized by the close, in percent.",
        params=(_window(default=14),),
        outputs=("natr",),
        formula="NATR = ATR(N)/C*100",
    ),
    Indicator(
        key="vixfix",
        label="Williams Vix Fix",
        category=VOLATILITY,
        description="Williams' volatility fix: distance of the low below the highest close.",
        params=(_window(default=22),),
        outputs=("vixfix",),
        formula="WVF = (HHV(C,N) - L)/HHV(C,N)*100",
    ),
    # ── volume ─────────────────────────────────────────────────────────
    Indicator(
        key="ad",
        label="Accumulation/Distribution",
        category=VOLUME,
        description="Cumulative accumulation/distribution line from the close location value.",
        params=(),
        outputs=("ad",),
        formula="AD = SUM(((C-L)-(H-C))/(H-L) * VOL)",
    ),
    Indicator(
        key="cmf",
        label="Chaikin Money Flow",
        category=VOLUME,
        description="Money flow volume relative to total volume over the window.",
        params=(_window(default=20),),
        outputs=("cmf",),
        formula="CMF = SUM(MFV,N)/SUM(VOL,N); MFV = ((C-L)-(H-C))/(H-L)*VOL",
    ),
    Indicator(
        key="emv",
        label="Ease of Movement",
        category=VOLUME,
        description="Ease of movement: price change per unit of volume.",
        params=(_window(default=14),),
        outputs=("emv",),
        formula="EMV = SMA((MID-REF(MID,1))/((VOL/10000)/(H-L)), N)",
    ),
    Indicator(
        key="force",
        label="Force Index",
        category=VOLUME,
        description="Elder's force index: price change weighted by volume.",
        params=(_window(default=13),),
        outputs=("force",),
        formula="FORCE = EMA((C-REF(C,1))*VOL, N)",
    ),
    # ── popular community scripts ──────────────────────────────────────
    Indicator(
        key="utbot",
        label="UT Bot",
        category=TREND,
        description="UT Bot trailing stop with buy and sell flags (1 on the crossing bar).",
        params=(
            _window(default=10),
            Param("multiplier", "ATR multiplier", 2, 0.5, 10, 0.5),
        ),
        outputs=("trailing_stop", "buy", "sell"),
        panel=OVERLAY,
        formula="STOP = C ± K*ATR(N), ratcheted; BUY/SELL when C crosses the stop",
    ),
    # ── ports of TradingView community scripts ─────────────────────────
    Indicator(
        key="chandelier_exit",
        label="Chandelier Exit",
        category=TREND,
        description="Port of Chandelier Exit [everget]: an ATR trailing stop on the highest close.",
        params=(
            _window(default=22),
            Param("multiplier", "ATR multiplier", 3, 0.5, 10, 0.5),
        ),
        outputs=("long_stop", "short_stop", "direction"),
        panel=OVERLAY,
        formula="LONG = HHV(C,N) - K*ATR(N); SHORT = LLV(C,N) + K*ATR(N); both ratchet",
    ),
    Indicator(
        key="tma",
        label="TMA",
        category=TREND,
        description="Port of TMA Overlay: a triangular moving average, SMA of an SMA.",
        params=(_window(default=20),),
        outputs=("tma",),
        panel=OVERLAY,
        formula="TMA = SMA(SMA(C, CEIL(N/2)), FLOOR(N/2)+1)",
    ),
    Indicator(
        key="fib_bollinger",
        label="Fibonacci Bollinger",
        category=VOLATILITY,
        description="Port of Fibonacci Bollinger Bands: bands at 1.618 and 2.618 deviations.",
        params=(
            _window(default=200, minimum=10, maximum=250),
            Param("mult1", "First multiplier", 1.618, 0.5, 5, 0.001),
            Param("mult2", "Second multiplier", 2.618, 0.5, 5, 0.001),
        ),
        outputs=("upper2", "upper1", "basis", "lower1", "lower2"),
        panel=OVERLAY,
        formula="BASIS = SMA(C,N); BANDS = BASIS ± 1.618*STD and BASIS ± 2.618*STD",
    ),
    Indicator(
        key="nadaraya_watson",
        label="Nadaraya-Watson Envelope",
        category=TREND,
        description=(
            "Port of Nadaraya-Watson Envelope [LuxAlgo]: Gaussian kernel regression bands."
        ),
        params=(
            _window(default=100, minimum=10, maximum=250),
            Param("bandwidth", "Kernel bandwidth", 8, 0.5, 50, 0.5),
            Param("multiplier", "Band multiplier", 3, 0.5, 10, 0.5),
        ),
        outputs=("estimate", "upper", "lower"),
        panel=OVERLAY,
        formula="EST = Σ K(x)*C / Σ K(x); K(x) = exp(-x²/(2*BW²)); BANDS = EST ± M*σ",
    ),
    Indicator(
        key="divergence",
        label="RSI Divergence",
        category=MOMENTUM,
        description=("Port of Divergence for Many Indicators v4: regular RSI pivot divergence."),
        params=(
            _window(default=14, minimum=2, maximum=100),
            Param("lookback", "Pivot lookback", 5, 1, 50),
        ),
        outputs=("bullish", "bearish"),
        formula="BULL at a lower price low with a higher RSI low; BEAR at the mirror",
    ),
    Indicator(
        key="alphatrend",
        label="AlphaTrend",
        category=TREND,
        description=("Port of AlphaTrend (KivancOzbilgic): an ATR channel gated by money flow."),
        params=(
            _window(default=14, minimum=2, maximum=250),
            Param("multiplier", "ATR multiplier", 1, 0.1, 10, 0.1),
            Param("coeff", "MFI threshold", 50, 1, 99),
        ),
        outputs=("alphatrend", "direction"),
        panel=OVERLAY,
        formula="UP = L - K*ATR(N); DOWN = H + K*ATR(N); the line follows the side MFI picks",
    ),
    Indicator(
        key="linreg_channel",
        label="Linear regression channel",
        category=TREND,
        description=(
            "Rolling OLS of close on time: fitted mid line, ±k residual-sigma "
            "bands and the per-bar slope."
        ),
        params=(
            _window(default=100, minimum=10, maximum=250),
            Param("mult", "Band width (sigma)", 2, 0.5, 5, 0.5),
        ),
        outputs=("mid", "upper", "lower", "slope"),
        panel=OVERLAY,
        formula="CLOSE = a + b*t over N bars; MID = a+b*(N-1); BAND = MID ± k*std(resid)",
    ),
    Indicator(
        key="hist_vol",
        label="Historical volatility",
        category=VOLATILITY,
        description="Annualised standard deviation of log returns over the window (252 bars/year).",
        params=(_window(default=20, minimum=2, maximum=250),),
        outputs=("hv",),
        formula="HV = std(ln(C_t/C_{t-1}), N) * sqrt(252) * 100",
    ),
    Indicator(
        key="momentum",
        label="Momentum",
        category=MOMENTUM,
        description="Close minus the close N bars ago (a price difference, not a percentage).",
        params=(_window(default=10, minimum=1, maximum=250),),
        outputs=("momentum",),
        formula="MOM = C - C[N]",
    ),
    Indicator(
        key="stoch_rsi",
        label="Stochastic RSI",
        category=MOMENTUM,
        description="The stochastic oscillator applied to RSI instead of price.",
        params=(
            Param("window", "RSI period", 14, 2, 100),
            Param("k_period", "K smoothing", 3, 1, 100),
            Param("d_period", "D smoothing", 3, 1, 100),
        ),
        outputs=("k", "d"),
        formula="STOCH = 100*(RSI - LLV(RSI,N))/(HHV(RSI,N)-LLV(RSI,N)); K=SMA(STOCH); D=SMA(K)",
    ),
    Indicator(
        key="vortex",
        label="Vortex",
        category=TREND,
        description="Vortex indicator: directional movement normalised by true range.",
        params=(_window(default=14, minimum=2, maximum=250),),
        outputs=("vi_plus", "vi_minus"),
        formula="VI+ = sum(|H-LC|,N)/sum(TR,N); VI- = sum(|L-LC|,N)/sum(TR,N)",
    ),
    Indicator(
        key="kst",
        label="Know Sure Thing",
        category=MOMENTUM,
        description="Weighted sum of four smoothed ROC series with a signal line.",
        params=(
            Param("roc1", "ROC 1", 10, 1, 250),
            Param("roc2", "ROC 2", 15, 1, 250),
            Param("roc3", "ROC 3", 20, 1, 250),
            Param("roc4", "ROC 4", 30, 1, 250),
            Param("sma1", "SMA 1", 10, 1, 250),
            Param("sma2", "SMA 2", 10, 1, 250),
            Param("sma3", "SMA 3", 10, 1, 250),
            Param("sma4", "SMA 4", 15, 1, 250),
            Param("signal", "Signal", 9, 1, 250),
        ),
        outputs=("kst", "signal"),
        formula="KST = SMA(ROC1)+2*SMA(ROC2)+3*SMA(ROC3)+4*SMA(ROC4); SIGNAL=SMA(KST)",
    ),
    Indicator(
        key="ulcer",
        label="Ulcer index",
        category=VOLATILITY,
        description="Root-mean-square drawdown from the rolling high, in percent.",
        params=(_window(default=14, minimum=2, maximum=250),),
        outputs=("ulcer",),
        formula="DD = C/HHV(C,N)-1; UI = sqrt(mean(DD^2,N))*100",
    ),
    Indicator(
        key="mass_index",
        label="Mass index",
        category=VOLATILITY,
        description="Sum of the high-low range ratio of two EMAs; a reversal-width gauge.",
        params=(
            Param("ema", "EMA span", 9, 2, 100),
            Param("window", "Sum window", 25, 2, 250),
        ),
        outputs=("mass",),
        formula="R = EMA(H-L,9)/EMA(EMA(H-L,9),9); MASS = sum(R,25)",
    ),
    Indicator(
        key="pivot_points",
        label="Pivot points",
        category=TREND,
        description="Classic floor-trader pivots from the previous bar's high, low and close.",
        params=(),
        outputs=("p", "r1", "s1", "r2", "s2", "r3", "s3"),
        panel=OVERLAY,
        formula="P=(H+L+C)/3; R1=2P-L; S1=2P-H; R2=P+(H-L); S2=P-(H-L); R3=H+2(P-L); S3=L-2(H-P)",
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
