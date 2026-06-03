<script setup lang="ts">
import { ref, watch, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { factorsApi } from '@/services/factors'
import * as echarts from 'echarts'

const route = useRoute()
const router = useRouter()

const factorName = ref('')
const libId = ref('')
const libName = ref('')
const loading = ref(false)
const error = ref('')
const showFormula = ref(false)

function createPortfolio() {
  router.push({ path: '/factor-portfolio', query: { factors: factorName.value } })
}

function runBacktest() {
  router.push(`/factor-backtest/${encodeURIComponent(factorName.value)}`)
}

let icChart: echarts.ECharts | null = null
let navChart: echarts.ECharts | null = null
let lsChart: echarts.ECharts | null = null

interface AnalysisResult {
  id?: string; analysis_id?: string; library_id?: string; library_name?: string
  stock_pool?: string; factor_pool?: string; factor_name?: string
  category: string; description: string; formula: string
  symbol_count: number; date_count: number
  ic_stats: {
    ic_mean: number; ic_ir: number; ic_std: number; ic_positive_ratio: number
    ic_abs_mean: number; t_stat: number; monotonicity: number; quality_score: number
    ic_min: number; ic_max: number
  }
  ic_series: Array<{ date: string; ic: number }>
  ic_histogram: Array<{ bin: string; count: number }>
  decay: Array<{ lag: number; ic: number }>
  period_stats: Array<{ period: string; ic: number; ir: number; rankIC: number }>
  peer_correlation: Array<{ factor: string; correlation: number }>
  n_groups: number
  nav: Array<{ date: string; LS: number; [key: string]: string | number }>
  ls_cumulative: Array<{ date: string; ls_return: number; cumulative: number }>
  group_summary: Array<{ group: string; mean_return: number; annualized: number; sharpe: number }>
  stats: { total_dates: number; n_groups: number; mean_ls_return: number; ls_annualized: number; ls_sharpe: number; max_drawdown: number }
  signal_stability: { avg_rank_corr: number; avg_turnover: number; top10_turnover: number }
  computed_at?: string
}

const result = ref<AnalysisResult | null>(null)

function getParams() {
  const fn = (route.params.factor as string) || ''
  const lid = (route.query.lib as string) || ''
  return { factorName: fn, libId: lid }
}

async function runAnalysis() {
  const { factorName: fn, libId: lid } = getParams()
  factorName.value = fn
  libId.value = lid
  if (!fn) return

  loading.value = true; error.value = ''; result.value = null; libName.value = ''
  disposeCharts()

  try {
    if (lid) {
      const resp = await factorsApi.analysis(fn, '', lid)
      result.value = resp as any
      if ((resp as any)?.library_name) libName.value = (resp as any).library_name
    } else {
      const resp = await factorsApi.analysis(fn)
      result.value = resp as any
    }
    await nextTick()
    setTimeout(renderAllCharts, 50)
  } catch (e: any) {
    error.value = e.response?.data?.detail || 'Analysis failed'
  } finally {
    loading.value = false
  }
}

watch(() => [route.params.factor, route.query.lib], () => { runAnalysis() })

onMounted(() => { runAnalysis(); window.addEventListener('resize', handleResize) })
onUnmounted(() => { disposeCharts(); window.removeEventListener('resize', handleResize) })

function goBack() {
  router.push('/factor-registry')
}

function fmtPct(v: number) { return (v * 100).toFixed(2) + '%' }
function icClass(v: number) { return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : '' }
function fmtDate(d: string) { return d.slice(5, 10) }
function scoreClass(v: number) { if (v >= 70) return 'score-good'; if (v >= 40) return 'score-ok'; return 'score-weak' }
function monoClass(v: number) { if (v >= 0.6) return 'positive'; if (v <= 0.3) return 'negative'; return '' }
function corrColor(c: number) { if (c > 0) return `rgba(5, 150, 105, ${Math.min(Math.abs(c), 1)})`; return `rgba(220, 38, 38, ${Math.min(Math.abs(c), 1)})` }

// ── Charts ──

function renderAllCharts() { renderIcChart(); renderNavChart(); renderLsChart() }

function renderIcChart() {
  const el = document.getElementById('ic-chart')
  if (!el || !result.value) return
  if (icChart) icChart.dispose()
  icChart = echarts.init(el)
  const data = result.value.ic_series.slice(-60)
  if (!data.length) return
  const dates = data.map(d => fmtDate(d.date))
  const icVals = data.map(d => +(d.ic * 100).toFixed(2))
  const cumVals = data.map((_, i) => { let sum = 0; for (let j = 0; j <= i; j++) sum += data[j].ic; return +sum.toFixed(4) })
  icChart.setOption({
    grid: { top: 8, right: 50, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: [
      { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => v.toFixed(0) + '%' } },
      { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9 } },
    ],
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => { const idx = arr[0]?.dataIndex; if (idx == null) return ''; return `${dates[idx]}<br/>IC: ${icVals[idx].toFixed(2)}%<br/>Cum IC: ${cumVals[idx].toFixed(4)}` } },
    series: [
      { name: 'IC', type: 'bar', data: icVals, barMaxWidth: 10, yAxisIndex: 0, itemStyle: { color: (p: any) => p.value > 0 ? '#059669' : '#dc2626' } },
      { name: 'Cum IC', type: 'line', data: cumVals, smooth: true, lineStyle: { width: 1.5, color: '#3b82f6' }, yAxisIndex: 1, showSymbol: false },
    ],
  })
}

function renderNavChart() {
  const el = document.getElementById('nav-chart')
  if (!el || !result.value) return
  if (navChart) navChart.dispose()
  navChart = echarts.init(el)
  const nav = result.value.nav
  if (!nav.length) return
  const step = Math.max(1, Math.floor(nav.length / 80))
  const data = nav.filter((_: any, i: number) => i % step === 0)
  const dates = data.map((d: any) => fmtDate(d.date))
  const allColors = ['#dc2626', '#f59e0b', '#6b7280', '#059669', '#3b82f6', '#8b5cf6', '#06b6d4']
  const n = result.value.n_groups
  const groups = Array.from({ length: n }, (_: unknown, i: number) => `Q${i + 1}`).filter((g: string) => data[0] && g in data[0])
  const colors = allColors.slice(0, groups.length)
  navChart.setOption({
    grid: { top: 8, right: 16, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9 } },
    tooltip: { trigger: 'axis' },
    series: [
      ...groups.map((g: string, i: number) => ({ name: g, type: 'line', data: data.map((d: any) => (d as Record<string, unknown>)[g] ?? 1), smooth: true, lineStyle: { width: 1.5, color: colors[i] }, showSymbol: false })),
      { name: 'LS', type: 'line', data: data.map((d: any) => d.LS ?? 1), smooth: true, lineStyle: { width: 2, color: '#8b5cf6', type: 'dashed' }, showSymbol: false },
    ],
  })
}

function renderLsChart() {
  const el = document.getElementById('ls-chart')
  if (!el || !result.value) return
  if (lsChart) lsChart.dispose()
  lsChart = echarts.init(el)
  const ls = result.value.ls_cumulative
  if (!ls.length) return
  const step = Math.max(1, Math.floor(ls.length / 80))
  const data = ls.filter((_: unknown, i: number) => i % step === 0)
  const dates = data.map((d: any) => fmtDate(d.date))
  lsChart.setOption({
    grid: { top: 8, right: 16, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => (v * 100).toFixed(0) + '%' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => `${arr[0]?.name}<br/>LS: ${((arr[0]?.value ?? 0) * 100).toFixed(2)}%` },
    series: [{ type: 'line', data: data.map((d: any) => d.cumulative), smooth: true, lineStyle: { width: 2, color: '#8b5cf6' }, showSymbol: false }],
  })
}

function disposeCharts() {
  icChart?.dispose(); icChart = null
  navChart?.dispose(); navChart = null
  lsChart?.dispose(); lsChart = null
}

function handleResize() {
  icChart?.resize()
  navChart?.resize()
  lsChart?.resize()
}
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <button class="back-btn" @click="goBack">← Back</button>
        <h2 class="inline">{{ factorName }}</h2>
        <span v-if="libName" class="lib-tag">{{ libName }}</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-sm" @click="runBacktest">Backtest</button>
        <button class="btn btn-primary btn-sm" @click="createPortfolio">+ Portfolio</button>
      </div>
    </div>

    <div v-if="error" class="error-banner">{{ error }}</div>
    <div v-else-if="loading" class="loading">Loading...</div>

    <template v-else-if="result">
      <!-- ═══ IC Analysis ═══ -->
      <div class="section-title" style="margin-top: 16px">IC Analysis</div>

      <div class="summary-bar">
        <div class="summary-factor">
          <span class="summary-name" :title="result.description || result.factor_name">{{ result.factor_name || factorName }}</span>
          <span v-if="result.category" class="summary-badge">{{ result.category }}</span>
          <span v-if="result.stock_pool" class="summary-badge">Stocks: {{ result.stock_pool }}</span>
          <span v-if="result.factor_pool" class="summary-badge">Factors: {{ result.factor_pool }}</span>
          <button v-if="result.formula" class="formula-btn" @click="showFormula = !showFormula">
            {{ showFormula ? 'Hide' : 'Show' }} Formula
          </button>
        </div>
        <div class="summary-metrics">
          <div class="summary-item"><span class="summary-label">IC Mean</span><span class="summary-val" :class="icClass(result.ic_stats.ic_mean)">{{ fmtPct(result.ic_stats.ic_mean) }}</span></div>
          <div class="summary-item"><span class="summary-label">IC IR</span><span class="summary-val">{{ result.ic_stats.ic_ir.toFixed(2) }}</span></div>
          <div class="summary-item"><span class="summary-label">Hit Rate</span><span class="summary-val">{{ (result.ic_stats.ic_positive_ratio * 100).toFixed(1) }}%</span></div>
          <div class="summary-item"><span class="summary-label">Monotonicity</span><span class="summary-val" :class="monoClass(result.ic_stats.monotonicity)">{{ (result.ic_stats.monotonicity * 100).toFixed(1) }}%</span></div>
          <div class="summary-item"><span class="summary-label">Score</span><span class="summary-val" :class="scoreClass(result.ic_stats.quality_score)">{{ result.ic_stats.quality_score.toFixed(1) }}</span></div>
        </div>
      </div>

      <div v-show="showFormula && result.formula" class="formula-inline mono">{{ result.formula }}</div>

      <div class="card card-chart" style="margin-top: 12px">
        <div id="ic-chart" style="height: 220px;"></div>
      </div>

      <div class="grid grid-3" style="margin-top: 12px">
        <div class="card">
          <div class="card-title">Statistics</div>
          <table class="af stat-table">
            <tbody>
              <tr><td class="label">IC Mean</td><td :class="icClass(result.ic_stats.ic_mean)">{{ fmtPct(result.ic_stats.ic_mean) }}</td></tr>
              <tr><td class="label">IC Std</td><td>{{ fmtPct(result.ic_stats.ic_std) }}</td></tr>
              <tr><td class="label">|IC| Mean</td><td>{{ fmtPct(result.ic_stats.ic_abs_mean) }}</td></tr>
              <tr><td class="label">IC Range</td><td>{{ fmtPct(result.ic_stats.ic_min) }} ~ {{ fmtPct(result.ic_stats.ic_max) }}</td></tr>
              <tr><td class="label">IC IR</td><td>{{ result.ic_stats.ic_ir.toFixed(2) }}</td></tr>
              <tr><td class="label">t-stat</td><td>{{ result.ic_stats.t_stat.toFixed(2) }}</td></tr>
              <tr><td class="label">Hit Rate</td><td>{{ (result.ic_stats.ic_positive_ratio * 100).toFixed(1) }}%</td></tr>
              <tr><td class="label">Monotonicity</td><td :class="monoClass(result.ic_stats.monotonicity)">{{ (result.ic_stats.monotonicity * 100).toFixed(1) }}%</td></tr>
              <tr><td class="label">Score</td><td :class="scoreClass(result.ic_stats.quality_score)">{{ result.ic_stats.quality_score.toFixed(1) }} / 100</td></tr>
            </tbody>
          </table>
        </div>
        <div class="card">
          <div class="card-title">IC Decay</div>
          <table class="af stat-table">
            <thead><tr><th>Lag</th><th>IC</th></tr></thead>
            <tbody>
              <tr v-for="d in result.decay" :key="d.lag">
                <td>{{ d.lag }}D</td>
                <td :class="icClass(d.ic)">{{ fmtPct(d.ic) }}</td>
              </tr>
            </tbody>
          </table>
          <div class="card-title" style="margin-top: 12px;">Periods</div>
          <table class="af stat-table" v-if="result.period_stats && result.period_stats.length">
            <thead><tr><th>Period</th><th>IC</th><th>IR</th></tr></thead>
            <tbody>
              <tr v-for="p in result.period_stats" :key="p.period">
                <td>{{ p.period }}</td>
                <td :class="icClass(p.ic)">{{ fmtPct(p.ic) }}</td>
                <td>{{ p.ir.toFixed(2) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="card">
          <div class="card-title">IC Distribution</div>
          <div class="histogram" v-if="result.ic_histogram.length">
            <div v-for="b in result.ic_histogram" :key="b.bin" class="hist-bar-row">
              <span class="hist-label">{{ b.bin }}</span>
              <div class="hist-bar-track">
                <div class="hist-bar-fill" :style="{ width: Math.max((b.count / Math.max(...result.ic_histogram.map(x => x.count))) * 100, 3) + '%' }"></div>
              </div>
              <span class="hist-count">{{ b.count }}</span>
            </div>
          </div>
          <div v-else class="placeholder">No data</div>
        </div>
      </div>

      <!-- ═══ Economic Value ═══ -->
      <div class="section-title">Economic Value</div>

      <div class="summary-bar summary-metric-bar" v-if="result.nav && result.nav.length">
        <div class="summary-factor">
          <span class="summary-badge">{{ result.n_groups }} Groups</span>
          <span class="summary-coverage">{{ result.stats.total_dates }} trading days</span>
        </div>
        <div class="summary-metrics">
          <div class="summary-item"><span class="summary-label">LS Mean</span><span class="summary-val">{{ fmtPct(result.stats.mean_ls_return) }}</span></div>
          <div class="summary-item"><span class="summary-label">LS Ann.</span><span class="summary-val">{{ fmtPct(result.stats.ls_annualized) }}</span></div>
          <div class="summary-item"><span class="summary-label">LS Sharpe</span><span class="summary-val">{{ result.stats.ls_sharpe.toFixed(2) }}</span></div>
          <div class="summary-item"><span class="summary-label">Max DD</span><span class="summary-val neg">{{ (result.stats.max_drawdown * 100).toFixed(2) }}%</span></div>
        </div>
      </div>

      <div class="grid grid-2" v-if="result.nav && result.nav.length" style="margin-top: 12px">
        <div class="card card-chart">
          <div class="card-title">Group NAV</div>
          <div id="nav-chart" style="height: 260px;"></div>
        </div>
        <div class="card card-chart">
          <div class="card-title">Long-Short Cumulative</div>
          <div id="ls-chart" style="height: 260px;"></div>
        </div>
      </div>

      <div class="grid grid-2" v-if="result.nav && result.nav.length" style="margin-top: 12px">
        <div class="card card-table">
          <div class="card-title">Group Performance</div>
          <table class="af stat-table" v-if="result.group_summary && result.group_summary.length">
            <thead><tr><th>Group</th><th>Mean Ret</th><th>Ann.</th><th>Sharpe</th></tr></thead>
            <tbody>
              <tr v-for="g in result.group_summary" :key="g.group">
                <td class="mono">{{ g.group }}</td>
                <td :class="g.mean_return > 0 ? 'positive' : g.mean_return < 0 ? 'negative' : ''">{{ fmtPct(g.mean_return) }}</td>
                <td>{{ (g.annualized * 100).toFixed(2) }}%</td>
                <td>{{ g.sharpe.toFixed(2) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="card card-table">
          <div class="card-title">Signal Stability</div>
          <table class="af stat-table">
            <tbody>
              <tr><td class="label">Avg Rank Corr</td><td>{{ result.signal_stability.avg_rank_corr.toFixed(3) }}</td></tr>
              <tr><td class="label">Avg Turnover</td><td>{{ (result.signal_stability.avg_turnover * 100).toFixed(1) }}%</td></tr>
              <tr><td class="label">Top-10 Turnover</td><td>{{ (result.signal_stability.top10_turnover * 100).toFixed(1) }}%</td></tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- ═══ Robustness ═══ -->
      <div class="section-title">Robustness</div>

      <div class="card card-table" v-if="result.peer_correlation && result.peer_correlation.length">
        <div class="card-title">Factor Correlation</div>
        <div class="heatmap">
          <div v-for="p in result.peer_correlation" :key="p.factor" class="heatmap-row">
            <span class="heatmap-label mono" :title="p.factor">{{ p.factor }}</span>
            <div class="heatmap-bar-track">
              <div class="heatmap-bar-fill"
                   :style="{ width: (Math.abs(p.correlation) * 100) + '%', background: corrColor(p.correlation) }">
              </div>
            </div>
            <span class="heatmap-value" :class="icClass(p.correlation)">{{ p.correlation.toFixed(3) }}</span>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; font-family: var(--mono); }
.back-btn { background: none; border: none; color: var(--text2); cursor: pointer; font-size: 12px; padding: 0; }
.back-btn:hover { color: var(--text); }
.lib-tag { font-size: 11px; color: var(--text2); background: var(--hover); padding: 2px 8px; border-radius: 4px; }

.section-title {
  font-size: 13px; font-weight: 600; color: var(--text2);
  text-transform: uppercase; letter-spacing: 0.04em;
  margin: 20px 0 10px; padding-bottom: 6px;
  border-bottom: 1px solid var(--border);
}

.summary-bar {
  display: flex; align-items: center; justify-content: space-between;
  padding: 10px 16px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
}
.summary-metric-bar { margin-bottom: 12px; }
.summary-factor { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.summary-name { font-size: 14px; font-weight: 600; font-family: var(--mono); }
.summary-badge { font-size: 11px; padding: 1px 6px; border-radius: 4px; background: var(--hover); color: var(--text2); }
.summary-coverage { font-size: 11px; color: var(--text2); }
.summary-metrics { display: flex; align-items: center; gap: 20px; }
.summary-item { display: flex; flex-direction: column; align-items: center; }
.summary-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.summary-val { font-size: 14px; font-weight: 600; }
.summary-val.neg { color: var(--red); }
.formula-btn {
  padding: 2px 8px; font-size: 10px; border: 1px solid var(--border);
  border-radius: 4px; background: var(--bg); color: var(--text2); cursor: pointer;
}
.formula-btn:hover { background: var(--hover); }
.formula-inline {
  font-size: 11px; color: var(--text2); padding: 8px 16px; margin-top: 8px;
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
  white-space: pre-wrap; line-height: 1.6;
}

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-title { font-size: 10px; text-transform: uppercase; color: var(--text2); font-weight: 600; margin-bottom: 10px; }
.card-chart { min-height: 0; margin-bottom: 12px; }
.card-table { padding: 10px; }

.grid { display: grid; gap: 12px; margin-bottom: 12px; }
.grid-3 { grid-template-columns: repeat(3, 1fr); }
.grid-2 { grid-template-columns: repeat(2, 1fr); }
@media (max-width: 1100px) { .grid-3 { grid-template-columns: repeat(2, 1fr); } }
@media (max-width: 800px) { .grid-3, .grid-2 { grid-template-columns: 1fr; } }

.stat-table td { padding: 4px 8px; }
.stat-table td.label { color: var(--text2); font-size: 11px; width: 120px; }

.histogram { display: flex; flex-direction: column; gap: 2px; }
.hist-bar-row { display: flex; align-items: center; gap: 6px; }
.hist-label { font-size: 10px; color: var(--text2); font-family: var(--mono); min-width: 65px; text-align: right; }
.hist-bar-track { flex: 1; height: 14px; background: var(--bg); border-radius: 2px; overflow: hidden; }
.hist-bar-fill { height: 100%; background: var(--primary); border-radius: 2px; }
.hist-count { font-size: 10px; color: var(--text2); min-width: 20px; }

.heatmap { display: flex; flex-direction: column; gap: 3px; }
.heatmap-row { display: flex; align-items: center; gap: 6px; }
.heatmap-label { font-size: 9px; color: var(--text2); font-family: var(--mono); min-width: 100px; text-align: right; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.heatmap-bar-track { flex: 1; height: 16px; background: var(--bg); border-radius: 2px; overflow: hidden; }
.heatmap-bar-fill { height: 100%; border-radius: 2px; transition: width 0.3s; }
.heatmap-value { font-size: 10px; font-family: var(--mono); min-width: 42px; text-align: right; }

.positive { color: var(--green); font-weight: 500; }
.negative { color: var(--red); font-weight: 500; }
.score-good { color: var(--green); }
.score-ok { color: var(--amber); }
.score-weak { color: var(--red); }

.error-banner { background: #fef2f2; color: #dc2626; padding: 10px 14px; border-radius: 8px; margin-bottom: 16px; font-size: 13px; }
.loading { text-align: center; color: var(--text2); padding: 30px; }
.placeholder { text-align: center; color: var(--text2); padding: 20px; font-size: 12px; }
</style>
