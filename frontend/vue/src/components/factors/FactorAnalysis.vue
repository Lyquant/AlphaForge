<script setup lang="ts">
import { t } from '../../i18n'

defineProps<{ analysis: any; loading: boolean; error: string }>()

function fmtPct(value: number | null, digits = 2) {
  return value == null ? '—' : `${(value * 100).toFixed(digits)}%`
}
function fmtNum(value: number | null, digits = 2) {
  return value == null ? '—' : value.toFixed(digits)
}
function when(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value).slice(0, 19).replace('T', ' ') : date.toLocaleString()
}
function icClass(value: number | null) {
  if (value == null) return ''
  return value > 0.03 ? 'pos' : value < -0.03 ? 'neg' : ''
}
</script>

<template>
      <div v-if="loading" class="placeholder"><p>{{ t('Running analysis…') }}</p></div>
      <div v-else-if="error" class="placeholder"><p class="neg">{{ error }}</p></div>
      <div v-else-if="!analysis" class="placeholder"><p>{{ t('No analysis for this market yet — compute the factor first.') }}</p></div>

      <template v-else>
        <div class="sub analysis-provenance">
          {{ t('Live recompute · {dates} dates · {symbols} symbols · {when}', {
            dates: analysis.date_count ?? analysis.stats?.total_dates ?? '—',
            symbols: analysis.symbol_count ?? '—',
            when: when(analysis.computed_at),
          }) }}
        </div>
        <div class="metric-grid">
          <div class="card stat-card"><div class="stat-value" :class="icClass(analysis.ic_stats.ic_mean)">{{ fmtNum(analysis.ic_stats.ic_mean, 4) }}</div><div class="stat-label">{{ t('IC Mean') }}</div></div>
          <div class="card stat-card"><div class="stat-value">{{ fmtNum(analysis.ic_stats.ic_ir, 4) }}</div><div class="stat-label">{{ t('ICIR') }}</div></div>
          <div class="card stat-card"><div class="stat-value">{{ fmtPct(analysis.ic_stats.ic_positive_ratio, 1) }}</div><div class="stat-label">{{ t('Positive Ratio') }}</div></div>
          <div class="card stat-card"><div class="stat-value">{{ fmtNum(analysis.ic_stats.quality_score, 1) }}</div><div class="stat-label">{{ t('Quality Score') }}</div></div>
        </div>

        <div class="grid grid-2">
          <div class="card">
            <h3>{{ t('IC over time') }}</h3>
            <div id="factor-ic-chart" class="chart"></div>
          </div>
          <div class="card">
            <h3>{{ t('IC decay by horizon') }}</h3>
            <div id="factor-decay-chart" class="chart"></div>
          </div>
        </div>

        <div class="grid grid-2">
          <div class="card">
            <h3>{{ t('Long / short cumulative') }}</h3>
            <div id="factor-ls-chart" class="chart"></div>
          </div>
          <div class="card">
            <h3>{{ t('Summary') }}</h3>
            <div class="table-scroll">
            <table class="af">
              <tbody>
                <tr><td class="lbl">{{ t('IC Std') }}</td><td>{{ fmtNum(analysis.ic_stats.ic_std, 4) }}</td></tr>
                <tr><td class="lbl">{{ t('IC Range') }}</td><td>{{ fmtNum(analysis.ic_stats.ic_min, 4) }} ~ {{ fmtNum(analysis.ic_stats.ic_max, 4) }}</td></tr>
                <tr><td class="lbl">{{ t('t-stat') }}</td><td>{{ fmtNum(analysis.ic_stats.t_stat) }}</td></tr>
                <tr><td class="lbl">{{ t('Trading Days') }}</td><td>{{ analysis.stats.total_dates }}</td></tr>
                <tr><td class="lbl">{{ t('Universe') }}</td><td>{{ t('{n} symbols', { n: analysis.symbol_count }) }}</td></tr>
                <tr><td class="lbl">{{ t('LS Sharpe') }}</td><td>{{ fmtNum(analysis.stats.ls_sharpe) }}</td></tr>
                <tr><td class="lbl">{{ t('Max Drawdown') }}</td><td class="neg">{{ fmtPct(analysis.stats.max_drawdown) }}</td></tr>
              </tbody>
            </table>
            </div>
          </div>
        </div>

        <div v-if="analysis.group_summary?.length" class="card">
          <h3>{{ t('Leg performance') }}</h3>
          <div class="table-scroll">
          <table class="af">
            <thead><tr><th>{{ t('Leg') }}</th><th>{{ t('Mean') }}</th><th>{{ t('Annualized') }}</th><th>{{ t('Sharpe') }}</th></tr></thead>
            <tbody>
              <tr v-for="g in analysis.group_summary" :key="g.group">
                <td>{{ g.group }}</td>
                <td :class="icClass(g.mean_return)">{{ fmtPct(g.mean_return) }}</td>
                <td :class="icClass(g.annualized)">{{ fmtPct(g.annualized) }}</td>
                <td>{{ fmtNum(g.sharpe) }}</td>
              </tr>
            </tbody>
          </table>
          </div>
        </div>

      </template>
</template>

<style scoped>
.analysis-provenance { margin: 2px 0 8px; }
.metric-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.chart { height: 240px; }
.metric-grid .stat-card { margin: 0; }
.lbl { color: var(--text2); width: 130px; }
@media (max-width: 900px) { .metric-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 560px) { .metric-grid { grid-template-columns: 1fr; } }
</style>
