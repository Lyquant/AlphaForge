<script setup lang="ts">
import { ref, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { factorBacktestApi } from '@/services/factors'
import { poolsApi } from '@/services/data'
import * as echarts from 'echarts'

const route = useRoute()
const router = useRouter()

const selectedPool = ref('')
const startDate = ref('')
const endDate = ref('')
const pools = ref<Array<{ id: string; name: string }>>([])
const loading = ref(false)
const error = ref('')

const factorName = ref((route.params.factor as string) || '')

interface BacktestResult {
  factor_name: string
  n_groups: number
  nav: Array<{ date: string; LS: number; [key: string]: string | number }>
  ls_cumulative: Array<{ date: string; ls_return: number; cumulative: number }>
  group_summary: Array<{ group: string; mean_return: number; annualized: number; sharpe: number }>
  stats: { total_dates: number; n_groups: number; mean_ls_return: number; ls_annualized: number; ls_sharpe: number; max_drawdown: number }
  signal_stability: { avg_rank_corr: number; avg_turnover: number; top10_turnover: number }
}

const result = ref<BacktestResult | null>(null)

let navChart: echarts.ECharts | null = null
let lsChart: echarts.ECharts | null = null

async function loadPools() {
  try {
    const resp = await poolsApi.list()
    pools.value = (resp as any).pools || []
  } catch { pools.value = [] }
}

async function runBacktest() {
  if (!factorName.value) return
  loading.value = true
  error.value = ''
  result.value = null
  disposeCharts()
  try {
    const resp = await factorBacktestApi.run({
      factor_name: factorName.value,
      stock_pool: selectedPool.value || undefined,
      start_date: startDate.value || undefined,
      end_date: endDate.value || undefined,
    })
    result.value = resp as any
    await nextTick()
    setTimeout(renderAllCharts, 50)
  } catch (e: any) {
    error.value = e.response?.data?.detail || 'Backtest failed'
  } finally { loading.value = false }
}

function fmtPct(v: number) { return (v * 100).toFixed(2) + '%' }
function fmtDate(d: string) { return d.slice(5, 10) }

// ── Charts ──

function renderAllCharts() {
  renderNavChart()
  renderLsChart()
}

function renderNavChart() {
  const el = document.getElementById('nav-chart')
  if (!el || !result.value) return
  if (navChart) navChart.dispose()
  navChart = echarts.init(el)
  const nav = result.value.nav
  if (!nav.length) return
  const step = Math.max(1, Math.floor(nav.length / 80))
  const data = nav.filter((_, i) => i % step === 0)
  const dates = data.map(d => fmtDate(d.date))
  const allColors = ['#dc2626', '#f59e0b', '#6b7280', '#059669', '#3b82f6', '#8b5cf6', '#06b6d4']
  const n = result.value.n_groups
  const groups = Array.from({ length: n }, (_, i) => `Q${i + 1}`).filter(g => data[0] && g in data[0])
  const colors = allColors.slice(0, groups.length)
  navChart.setOption({
    grid: { top: 8, right: 16, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9 } },
    tooltip: { trigger: 'axis' },
    series: [
      ...groups.map((g, i) => ({ name: g, type: 'line', data: data.map(d => (d as any)[g] ?? 1), smooth: true, lineStyle: { width: 1.5, color: colors[i] }, showSymbol: false })),
      { name: 'LS', type: 'line', data: data.map(d => d.LS ?? 1), smooth: true, lineStyle: { width: 2, color: '#8b5cf6', type: 'dashed' }, showSymbol: false },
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
  const data = ls.filter((_, i) => i % step === 0)
  const dates = data.map(d => fmtDate(d.date))
  lsChart.setOption({
    grid: { top: 8, right: 16, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => (v * 100).toFixed(0) + '%' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => `${arr[0]?.name}<br/>LS: ${((arr[0]?.value ?? 0) * 100).toFixed(2)}%` },
    series: [{ type: 'line', data: data.map(d => d.cumulative), smooth: true, lineStyle: { width: 2, color: '#8b5cf6' }, showSymbol: false }],
  })
}

function disposeCharts() {
  navChart?.dispose(); navChart = null
  lsChart?.dispose(); lsChart = null
}

function handleResize() {
  navChart?.resize()
  lsChart?.resize()
}

onMounted(() => { loadPools(); if (factorName.value) runBacktest(); window.addEventListener('resize', handleResize) })
onUnmounted(() => { disposeCharts(); window.removeEventListener('resize', handleResize) })
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Backtest: {{ factorName }}</h2>
      <button class="btn btn-sm" @click="router.push('/factor-backtest')">← Back to List</button>
    </div>

    <!-- Controls -->
    <div class="controls">
      <select v-model="selectedPool" class="af-select">
        <option value="">All stocks</option>
        <option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option>
      </select>
      <input v-model="startDate" type="date" class="af-input" placeholder="Start date" />
      <input v-model="endDate" type="date" class="af-input" placeholder="End date" />
      <button class="btn btn-sm" @click="runBacktest" :disabled="loading">
        {{ loading ? 'Running...' : 'Re-run' }}
      </button>
    </div>

    <div v-if="error" class="error-banner">{{ error }}</div>

    <template v-if="result">
      <!-- Summary -->
      <div class="summary-bar">
        <div class="summary-factor">
          <span class="summary-name">{{ result.factor_name }}</span>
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

      <!-- NAV + LS charts -->
      <div class="grid grid-2">
        <div class="card card-chart">
          <div class="card-title">Group NAV</div>
          <div id="nav-chart" style="height: 280px;"></div>
        </div>
        <div class="card card-chart">
          <div class="card-title">Long-Short Cumulative</div>
          <div id="ls-chart" style="height: 280px;"></div>
        </div>
      </div>

      <!-- Group performance + Signal stability -->
      <div class="grid grid-2">
        <div class="card card-table">
          <div class="card-title">Group Performance</div>
          <table class="af stat-table" v-if="result.group_summary.length">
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
    </template>

    <div v-else-if="!loading" class="placeholder" style="padding: 60px; text-align: center;">
      <p style="color: var(--text2);">Loading backtest for {{ factorName }}...</p>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }

.controls { display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap; align-items: center; }
.af-select { padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); min-width: 140px; }
.af-input { padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }

.summary-bar { display: flex; justify-content: space-between; align-items: center; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px 16px; margin-bottom: 12px; }
.summary-factor { display: flex; gap: 10px; align-items: center; }
.summary-name { font-weight: 600; font-size: 14px; }
.summary-badge { background: var(--primary); color: #fff; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 600; }
.summary-coverage { font-size: 11px; color: var(--text2); }
.summary-metrics { display: flex; gap: 16px; }
.summary-item { display: flex; flex-direction: column; align-items: center; }
.summary-label { font-size: 10px; color: var(--text2); }
.summary-val { font-size: 14px; font-weight: 600; }
.summary-val.neg { color: #dc2626; }

.grid { display: flex; gap: 12px; margin-bottom: 12px; }
.grid-2 { flex: 1 1 50%; }
.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-chart { padding: 10px; }
.card-title { font-size: 12px; font-weight: 600; margin-bottom: 8px; color: var(--text2); }

.stat-table { width: 100%; font-size: 12px; border-collapse: collapse; }
.stat-table th { font-weight: 600; color: var(--text2); text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--border); }
.stat-table td { padding: 4px 8px; border-bottom: 1px solid var(--border); }
.stat-table .label { color: var(--text2); font-size: 11px; }
.stat-table .mono { font-family: var(--mono); }
.positive { color: #059669; }
.negative { color: #dc2626; }

.error-banner { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; }
.placeholder { text-align: center; color: var(--text2); font-size: 13px; }
</style>
