<script setup lang="ts">
import ModulePlan from '../components/ModulePlan.vue'
</script>

<template>
  <ModulePlan
    title="Trading"
    subtitle="Paper and live execution: accounts, positions, orders, runs"
    status="planned"
    status-tone="amber"
    summary="The Trading module turns a strategy into orders and tracks the resulting account state. It starts in paper mode against the same market data the backtest uses, and only moves to a real broker adapter after the simulation results have been reviewed. Execution keeps the safety rails QuantDinger uses: authorization, human confirmation, position limits and an audit trail."
    :capabilities="[
      'Account and broker abstraction with a paper-trading adapter first',
      'Order lifecycle: submit, fill, partial fill, cancel, reject',
      'Positions and cash ledger reconciled on every run',
      'Live strategy runs with heartbeat, state and an operator run log',
      'Risk guardrails: position limits, order rate limits, kill switch',
      'Audit trail of every decision and manual override',
    ]"
    :dependencies="['Strategies', 'Backtest', 'Data']"
  />
</template>
