<script setup lang="ts">
import { t } from '../../i18n'

defineProps<{
  metrics: Record<string, any>
  pct: (value: number | undefined) => string
  num: (value: number | undefined, digits?: number) => string
  money: (value: number | undefined) => string
}>()
</script>

<template>
    <div class="metric-grid">
      <div class="card stat-card" :class="metrics.total_return >= 0 ? 'stat-green' : 'stat-red'">
        <div class="stat-value">{{ pct(metrics.total_return) }}</div>
        <div class="stat-label">{{ t('Total return') }}</div>
      </div>
      <div class="card stat-card stat-blue">
        <div class="stat-value">{{ num(metrics.sharpe) }}</div>
        <div class="stat-label">{{ t('Sharpe') }}</div>
      </div>
      <div class="card stat-card stat-red">
        <div class="stat-value">{{ pct(metrics.max_drawdown) }}</div>
        <div class="stat-label">{{ t('Max drawdown') }}</div>
      </div>
      <div class="card stat-card stat-purple">
        <div class="stat-value">{{ pct(metrics.cagr) }}</div>
        <div class="stat-label">{{ t('CAGR') }}</div>
      </div>
      <div class="card stat-card stat-amber">
        <div class="stat-value">{{ pct(metrics.win_rate) }}</div>
        <div class="stat-label">{{ t('Win rate') }}</div>
      </div>
      <div class="card stat-card">
        <div class="stat-value">{{ pct(metrics.alpha) }}</div>
        <div class="stat-label">{{ t('Alpha (annual)') }}</div>
      </div>
      <div class="card stat-card">
        <div class="stat-value">{{ money(metrics.end_value) }}</div>
        <div class="stat-label">{{ t('End value') }}</div>
      </div>
      <div class="card stat-card">
        <div class="stat-value">{{ metrics.trade_count || 0 }}</div>
        <div class="stat-label">{{ t('Trades') }}</div>
      </div>
    </div>
</template>

<style scoped>
.metric-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
@media (max-width: 900px) { .metric-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
