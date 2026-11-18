"""Market layer — asset classes, instruments, universes and bars.

QuantDinger vocabulary: `market` is the asset class, `symbol` is the code
inside it, `universe` is a named basket within one market, `interval` is the
bar frequency, and `instrument_id` is ``market:SYMBOL``.
"""

from backend.markets import bars, instruments, spec, universes

__all__ = ["bars", "instruments", "spec", "universes"]
