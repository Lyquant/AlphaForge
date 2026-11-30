# Six ways a backtest quietly cheats, and what we changed

**2026-11-30**

Every backtest is a claim about the future backed by a story about the past. Most of the ways that claim goes wrong are not in the strategy — they're in the accounting. This week we fixed six of them in AlphaForge.

## 1. Rounding shares instead of lots

Quantities were being rounded like prices. Real venues trade in lot sizes, and the lot depends on the instrument — A-share round lots of 100, HK boards with their own bands, futures contracts with a multiplier. We now round to raw-share lots, factor-aware, and apply tick rounding and HK price bands in raw space.

The effect is small per trade and large over a year: a strategy that "works" at fractional sizes can be a loser once every order is legally sized.

## 2. Index membership that already knew the answer

We were reading the universe as it exists *today*. That is look-ahead bias in its purest form: you can't pick stocks in 2024 using an index that was reconstituted in 2026.

Point-in-time membership is now enforced. For non-A markets we also read delist dates from `market_instruments` — a stock that disappeared in March can't be held in April.

## 3. A generic ±10% instead of the venue's real limit

Price limits were modelled as a percentage. Real exchanges publish actual limit prices, and they differ — by board, by day, and by whether the stock is coming off a suspension.

A-share daily limit and suspension flags are now merged into intraday panels, so the engine fills or refuses against the venue's real limit price rather than a rule of thumb.

## 4. Stamp duty charged one way

Hong Kong charges stamp duty on both sides. Ours was charged on sells only. That's a straight subsidy to every round trip.

## 5. Free shorting

Borrow costs and financing carry were absent. A strategy that shorts and holds now pays for it, annualised, on both short and margin exposure. Again: invisible per trade, decisive per year.

## 6. A deployment that wasn't the thing you tested

Deploying a finished backtest to paper used to re-resolve the strategy, which could pick up a version that had moved since.

Now deploying pins the source version and carries the sweep overrides with it; `resolve_spec` restores the full pinned spec, and code strategies see the account book projected into research (adjusted) units. What you tested is what runs.

## The pattern

None of these are exotic. They're the standard ways a research platform flatters itself: fractional quantities, today's universe, approximate limits, one-sided fees, free leverage, and a deployment step that drifts.

The strategy layer is the interesting part of quant research. The accounting layer is the part that decides whether the interesting part is real.
