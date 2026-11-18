<script setup lang="ts">
import ModulePlan from '../components/ModulePlan.vue'
</script>

<template>
  <ModulePlan
    title="Backtest"
    subtitle="Historical simulation of a strategy: equity, drawdown, trades, attribution"
    status="planned"
    status-tone="amber"
    summary="Backtesting replays a strategy over the market history in the Data module and reports what would have happened: the equity curve, drawdown, turnover, trade list and the factor-level attribution of the result. A-share realities are first-class: T+1, lot size 100, ±10% price limits, suspension handling and a configurable commission/slippage/stamp-duty model."
    :capabilities="[
      'Vectorized daily rebalance simulation over a chosen market and window',
      'Cost model: commission, stamp duty, slippage, minimum lot rounding',
      'Constraint handling: price limits, suspensions, T+1 sell restriction',
      'Metrics: CAGR, volatility, Sharpe, max drawdown, win rate, turnover',
      'Trade list with entry/exit reason, plus per-factor return attribution',
      'Stored runs, comparison between runs, and export to the factor registry',
    ]"
    :dependencies="['Strategies', 'Factors', 'Data']"
  />
</template>
