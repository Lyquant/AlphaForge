<script setup lang="ts">
import { t } from '../../i18n'

defineProps<{
  metrics: Record<string, any>
  spec: Record<string, any>
  skipped: number
  money: (value: number | undefined) => string
  pct: (value: number | undefined) => string
  num: (value: number | undefined, digits?: number) => string
}>()
</script>

<template>
      <div class="result-side">
      <div class="card">
          <h3>{{ t('Risk & benchmark') }}</h3>
          <div class="table-scroll">
          <table class="af kv">
            <tbody>
              <tr><td>{{ t('Volatility (annual)') }}</td><td class="num">{{ pct(metrics.volatility) }}</td></tr>
              <tr><td>{{ t('Sortino') }}</td><td class="num">{{ num(metrics.sortino) }}</td></tr>
              <tr><td>{{ t('Calmar') }}</td><td class="num">{{ num(metrics.calmar) }}</td></tr>
              <tr><td>{{ t('Max drawdown days') }}</td><td class="num">{{ metrics.max_drawdown_days ?? '—' }}</td></tr>
              <tr><td>{{ t('Recovery days') }}</td><td class="num">{{ metrics.recovery_days ?? '—' }}</td></tr>
              <tr><td>{{ t('Positive days') }}</td><td class="num">{{ pct(metrics.positive_days) }}</td></tr>
              <tr><td>{{ t('Information ratio') }}</td><td class="num">{{ num(metrics.information_ratio) }}</td></tr>
              <tr><td>{{ t('Beta') }}</td><td class="num">{{ num(metrics.beta) }}</td></tr>
              <tr><td>{{ t('Benchmark return') }}</td><td class="num">{{ pct(metrics.benchmark_return) }}</td></tr>
              <tr><td>{{ t('Excess return') }}</td><td class="num" :class="(metrics.excess_return ?? 0) >= 0 ? 'pos' : 'neg'">{{ pct(metrics.excess_return) }}</td></tr>
            </tbody>
          </table>
          </div>
        </div>
        <div class="card">
          <h3>{{ t('Execution') }}</h3>
          <div class="table-scroll">
          <table class="af kv">
            <tbody>
              <tr><td>{{ t('Start / end value') }}</td><td class="num">{{ money(metrics.start_value) }} → {{ money(metrics.end_value) }}</td></tr>
              <tr><td>{{ t('Turnover (annual)') }}</td><td class="num">{{ pct(metrics.turnover_annual) }}</td></tr>
              <tr><td>{{ t('Average holdings') }}</td><td class="num">{{ num(metrics.avg_holdings) }}</td></tr>
              <tr><td>{{ t('Trades / skipped') }}</td><td class="num">{{ metrics.trade_count || 0 }} / {{ skipped }}</td></tr>
              <tr><td>{{ t('Rebalance') }}</td><td class="num">{{ t(spec.rebalance) || '—' }}</td></tr>
              <tr><td>{{ t('Weighting') }}</td><td class="num">{{ t(spec.weighting) || '—' }}</td></tr>
            </tbody>
          </table>
          </div>
        </div>
        <div class="card">
          <h3>{{ t('Rules & costs') }}</h3>
          <div class="table-scroll">
          <table class="af kv">
            <tbody>
              <tr><td>{{ t('Selection') }}</td><td class="num">{{ spec.selection?.mode === 'quantile' ? t('quantile {value}', { value: spec.selection?.quantile }) : t('top {n}', { n: spec.selection?.top_n ?? '—' }) }}</td></tr>
              <tr><td>{{ t('Max weight / holdings') }}</td><td class="num">{{ pct(spec.constraints?.max_weight) }} / {{ spec.constraints?.max_holdings ?? '—' }}</td></tr>
              <tr><td>{{ t('Commission') }}</td><td class="num">{{ num(spec.cost_model?.commission_bps) }} bps</td></tr>
              <tr><td>{{ t('Min commission') }}</td><td class="num">{{ money(spec.cost_model?.min_commission) }}</td></tr>
              <tr><td>{{ t('Stamp duty') }}</td><td class="num">{{ num(spec.cost_model?.stamp_duty_bps) }} bps</td></tr>
              <tr><td>{{ t('Slippage') }}</td><td class="num">{{ num(spec.cost_model?.slippage_bps) }} bps</td></tr>
            </tbody>
          </table>
          </div>
        </div>
      </div>
</template>

<style scoped>
.result-side { display: flex; flex-direction: column; gap: 10px; }
.result-side .card { padding: 10px 12px; }
.result-side h3 { font-size: 12px; margin: 0 0 4px; }
</style>
