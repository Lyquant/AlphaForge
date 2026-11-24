"""Pine → Python ports for imported TradingView entries.

A port is only claimed when the script's logic reduces to daily OHLCV series.
Scripts that draw boxes, lines or tables, read other timeframes with
``request.security``, or lean on Pine arrays cannot be expressed by this engine
and are deliberately left unported: the library still shows their source, but
the compute endpoint refuses them.

Keys are the imported ``script_key`` values; built-ins are matched by name
because their keys are generated slugs.
"""

from __future__ import annotations

import html
import re

# Community scripts whose logic is reproduced by a catalog implementation.
COMMUNITY_PORTS: dict[str, str] = {
    "tv-squeeze-momentum-indicator-lazybear": "squeeze_momentum",
    "tv-supertrend": "supertrend",
    "tv-macd-custom-indicator-multiple-time-frame-all-available-opti": "macd",
    "tv-cm-williams-vix-fix-finds-market-bottoms": "vixfix",
    "tv-ut-bot-alerts": "utbot",
    "tv-indicator-wavetrend-oscillator-wt": "wavetrend",
    "tv-adx-and-di": "adx",
    "tv-bollinger-rsi-double-strategy-by-chartart-v1-1": "boll",
    "tv-macd-sma-200-strategy-by-chartart": "macd",
    "tv-ema-20-50-100-200": "ema",
    "tv-madrid-moving-average-ribbon": "ma",
    "tv-chandelier-exit-everget": "chandelier_exit",
    "tv-tma-overlay": "tma",
    "tv-fibonacci-bollinger-bands": "fib_bollinger",
    "tv-nadaraya-watson-envelope-luxalgo": "nadaraya_watson",
    "tv-divergence-for-many-indicators-v4": "divergence",
    "tv-alphatrend": "alphatrend",
    "tv-cm-ultimate-ma-mtf-v2": "ema",
    "tv-ultimate-moving-average-multi-timeframe-7-ma-types": "ma",
    "tv-redk-dualtf-volume-accelerated-cci-redk-va-cci": "cci",
    "tv-rsi-smc-signals": "rsi",
}

# Built-in TradingView names (normalised) to catalog keys.
BUILTIN_ALIASES: dict[str, str] = {
    "accumulation distribution": "ad",
    "aroon": "aroon",
    "aroon oscillator": "aroon",
    "average directional index": "adx",
    "average true range": "atr",
    "awesome oscillator": "ao",
    "bollinger bands": "boll",
    "bollinger bands b": "bbpct",
    "bollinger bandwidth": "bbwidth",
    "chaikin money flow": "cmf",
    "chandelier exit": "chandelier_exit",
    "chande momentum oscillator": "cmo",
    "choppiness index": "choppiness",
    "commodity channel index": "cci",
    "coppock curve": "coppock",
    "detrended price oscillator": "dpo",
    "directional movement index": "adx",
    "donchian channels": "donchian",
    "double exponential moving average": "dema",
    "ease of movement": "emv",
    "elder s force index": "force",
    "exponential moving average": "ema",
    "hull moving average": "hma",
    "ichimoku cloud": "ichimoku",
    "keltner channels": "keltner",
    "momentum": "roc",
    "money flow index": "mfi",
    "moving average convergence divergence": "macd",
    "moving average ribbon": "ma",
    "on balance volume": "obv",
    "parabolic sar": "psar",
    "price oscillator": "ppo",
    "rate of change": "roc",
    "relative strength index": "rsi",
    "rsi divergence indicator": "divergence",
    "simple moving average": "ma",
    "stochastic": "stoch",
    "supertrend": "supertrend",
    "triple exponential moving average": "tema",
    "trix": "trix",
    "true strength index": "tsi",
    "ultimate oscillator": "uo",
    "volume weighted average price": "vwap",
    "volume weighted moving average": "vwma",
    "weighted moving average": "wma",
    "williams percent range": "wr",
}


def _normalize(name: str) -> str:
    text = html.unescape(name or "").lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def resolve(key: str, name: str, catalog_kind: str) -> str | None:
    """The catalog key that computes this imported script, or None."""
    if key in COMMUNITY_PORTS:
        return COMMUNITY_PORTS[key]
    if catalog_kind == "standard":
        return BUILTIN_ALIASES.get(_normalize(name))
    return None


__all__ = ["BUILTIN_ALIASES", "COMMUNITY_PORTS", "resolve"]
