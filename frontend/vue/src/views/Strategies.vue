<script setup lang="ts">
import ModulePlan from '../components/ModulePlan.vue'
</script>

<template>
  <ModulePlan
    title="Strategies"
    subtitle="Signal generators: factor expressions and indicators turned into rules"
    status="planned"
    status-tone="amber"
    summary="A strategy is the bridge between research and trading: it takes a factor expression or an indicator from the library and turns it into a position rule (rank, threshold, top-N) over a universe. The same strategy definition will be replayed by the Backtest module and executed by the Trading module, so it is stored once, in the registry, with its parameters versioned."
    :capabilities="[
      'Strategy registry: name, market, universe, rebalance frequency, parameters',
      'Signal rules built from factor expressions and indicator outputs',
      'Position sizing: equal weight, score weighted, inverse-volatility',
      'Constraints: max position, industry neutrality, liquidity filter',
      'Strategy version history and reuse across backtest and live runs',
    ]"
    :dependencies="['Factors', 'Indicators', 'Data']"
  />
</template>
