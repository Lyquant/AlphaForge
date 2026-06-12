<script setup lang="ts">
/**
 * Factor Backtest Detail — comprehensive backtest view for a single factor.
 * Shows metrics, equity curve, drawdown, monthly/annual returns, trade log.
 */
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'
import * as echarts from 'echarts'
import { factorsApi, factorBacktestApi } from '@/services/factors'

const route = useRoute()
const router = useRouter()

const factorName = ref(route.params.factor as string || '')
const loading = ref(false)
const error = ref('')

// Config
const stockPool = ref('')
const pools = ref<any[]>([])
const startDate = ref('')
const endDate = ref('')
const topN = ref(30)
const initialCapital = ref(1000000)
const rebalanceFreq = ref<'daily'|'weekly'|'monthly'>('monthly')

// ── Config Presets ──
const showSavePreset = ref(false)
const showPresetList = ref(false)
const presetName = ref('')
const presetError = ref('')
const presets = ref<Array<{ name: string; pool: string; topN: number; capital: number; freq: string }>>([])

function loadPresets() {
  try {
    const raw = localStorage.getItem('af-bt-presets')
    presets.value = raw ? JSON.parse(raw) : []
  } catch(_e) { presets.value = [] }
}

function savePresets() {
  localStorage.setItem('af-bt-presets', JSON.stringify(presets.value))
}

function saveCurrentAsPreset() {
  if (!presetName.value.trim()) { presetError.value = 'Name is required'; return }
  presets.value.push({
    name: presetName.value.trim(),
    pool: stockPool.value,
    topN: topN.value,
    capital: initialCapital.value,
    freq: rebalanceFreq.value,
  })
  savePresets()
  showSavePreset.value = false
  presetName.value = ''
}

function applyPreset(p: typeof presets.value[0]) {
  stockPool.value = p.pool
  topN.value = p.topN
  initialCapital.value = p.capital
  rebalanceFreq.value = p.freq as any
}

function deletePreset(idx: number) {
  presets.value.splice(idx, 1)
  savePresets()
}

// Results
const btResult = ref<any>(null)
const analysisResult = ref<any>(null)

// Computed: monthly returns from portfolio value
const monthlyReturns = computed(() => {
  if (!btResult.value?.portfolio_value?.length) return []
  const pv = btResult.value.portfolio_value
  const monthly: Record<string, { dates: string[]; values: number[] }> = {}
  pv.forEach((p: any) => {
    const key = p.date.slice(0, 7) // YYYY-MM
    if (!monthly[key]) monthly[key] = { dates: [], values: [] }
    monthly[key].dates.push(p.date)
    monthly[key].values.push(p.value)
  })
  const entries = Object.entries(monthly).sort(([a], [b]) => a.localeCompare(b))
  const result: Array<{ month: string; return: number; startVal: number; endVal: number }> = []
  for (let i = 0; i < entries.length; i++) {
    const [month, data] = entries[i]
    const startVal = data.values[0]
    const endVal = data.values[data.values.length - 1]
    const ret = (endVal - startVal) / startVal
    result.push({ month, return: ret, startVal: Math.round(startVal), endVal: Math.round(endVal) })
  }
  return result
})

// Computed: annual returns from monthly
const annualReturns = computed(() => {
  const annual: Record<string, number[]> = {}
  monthlyReturns.value.forEach(m => {
    const year = m.month.slice(0, 4)
    if (!annual[year]) annual[year] = []
    annual[year].push(m.return)
  })
  return Object.entries(annual).map(([year, rets]) => {
    const total = rets.reduce((acc, r) => acc * (1 + r), 1) - 1
    return { year, return: total }
  })
})

// Computed: drawdown details
const drawdownDetails = computed(() => {
  if (!btResult.value?.portfolio_value?.length) return []
  const pv = btResult.value.portfolio_value.map((p: any) => p.value)
  const dates = btResult.value.portfolio_value.map((p: any) => p.date)
  const drawdowns: Array<{ start: string; end: string; depth: number; duration: number }> = []
  let peak = pv[0]; let peakIdx = 0
  let ddStart = 0

  for (let i = 1; i < pv.length; i++) {
    if (pv[i] > peak) {
      if (i - ddStart > 10) {
        const depth = (pv[ddStart] - peak) / peak
        if (depth < -0.01) {
          drawdowns.push({
            start: dates[peakIdx],
            end: dates[ddStart],
            depth,
            duration: ddStart - peakIdx,
          })
        }
      }
      peak = pv[i]; peakIdx = i
      ddStart = i
    } else {
      ddStart = i
    }
  }
  // Last drawdown
  if (pv.length - peakIdx > 10) {
    const lastVal = pv[pv.length - 1]
    const depth = (lastVal - peak) / peak
    if (depth < -0.01) {
      drawdowns.push({ start: dates[peakIdx], end: dates[pv.length - 1], depth, duration: pv.length - 1 - peakIdx })
    }
  }
  return drawdowns.sort((a, b) => a.depth - b.depth).slice(0, 5)
})

// Computed: cost analysis (approximate from metrics)
const costAnalysis = computed(() => {
  if (!btResult.value) return null
  const m = btResult.value.metrics || {}
  const totalTrades = m.total_trades || 0
  // Approximate cost: 0.1% per trade round-trip
  const avgValue = btResult.value.portfolio_value?.length
    ? btResult.value.portfolio_value.reduce((s: number, p: any) => s + p.value, 0) / btResult.value.portfolio_value.length
    : initialCapital.value
  const estCommission = totalTrades * avgValue * 0.001
  const estStampDuty = totalTrades * 0.5 * avgValue * 0.0005 // sell only, ~50% of trades are sells
  const estSlippage = totalTrades * avgValue * 0.001
  return {
    totalTrades,
    totalEstCost: estCommission + estStampDuty + estSlippage,
    commission: estCommission,
    stampDuty: estStampDuty,
    slippage: estSlippage,
    costPct: (estCommission + estStampDuty + estSlippage) / initialCapital.value * 100,
  }
})

// Charts
let equityChart: echarts.ECharts | null = null
let drawdownChart: echarts.ECharts | null = null

function renderCharts() {
  renderEquityChart()
  renderDrawdownChart()
}

function renderEquityChart() {
  const el = document.getElementById('bt-equity-chart')
  if (!el || !btResult.value?.portfolio_value?.length) return
  equityChart?.dispose()
  equityChart = echarts.init(el)

  const pv = btResult.value.portfolio_value
  const step = Math.max(1, Math.floor(pv.length / 200))
  const data = pv.filter((_: any, i: number) => i % step === 0)
  const dates = data.map((d: any) => d.date.slice(5, 10))
  const values = data.map((d: any) => d.value)

  equityChart.setOption({
    title: { text: 'Portfolio Equity', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 28, right: 20, bottom: 28, left: 60 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9 } },
    tooltip: { trigger: 'axis' },
    series: [{
      type: 'line', data: values, smooth: true, showSymbol: false,
      lineStyle: { width: 2, color: '#3b82f6' },
      areaStyle: { color: 'rgba(59,130,246,0.15)' },
    }],
  })
}

function renderDrawdownChart() {
  const el = document.getElementById('bt-drawdown-chart')
  if (!el || !btResult.value?.portfolio_value?.length) return
  drawdownChart?.dispose()
  drawdownChart = echarts.init(el)

  const pv = btResult.value.portfolio_value
  const step = Math.max(1, Math.floor(pv.length / 200))
  const data = pv.filter((_: any, i: number) => i % step === 0)
  const dates = data.map((d: any) => d.date.slice(5, 10))

  let peak = data[0].value
  const dd = data.map((d: any) => {
    if (d.value > peak) peak = d.value
    return (d.value - peak) / peak
  })

  drawdownChart.setOption({
    title: { text: 'Drawdown', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 28, right: 20, bottom: 28, left: 60 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', max: 0, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => (v * 100).toFixed(1) + '%' } },
    tooltip: { trigger: 'axis' },
    series: [{
      type: 'line', data: dd, smooth: true, showSymbol: false,
      lineStyle: { width: 2, color: '#ef4444' },
      areaStyle: { color: 'rgba(239,68,68,0.15)' },
    }],
  })
}

function disposeCharts() { equityChart?.dispose(); equityChart = null; drawdownChart?.dispose(); drawdownChart = null }
function handleResize() { equityChart?.resize(); drawdownChart?.resize() }

async function runBacktest() {
  loading.value = true; error.value = ''; btResult.value = null; analysisResult.value = null
  disposeCharts()
  try {
    // Run portfolio backtest (single factor as a "portfolio")
    const resp = await factorsApi.buildPortfolio({
      factors: [factorName.value],
      stock_pool: stockPool.value || undefined,
      method: 'equal_weight',
      top_n: topN.value,
      initial_capital: initialCapital.value,
      start_date: startDate.value || undefined,
      end_date: endDate.value || undefined,
      rebalance_freq: rebalanceFreq.value,
    }) as any
    btResult.value = resp.data || resp

    // Also get IC analysis for context
    try {
      const aResp = await factorsApi.analysis(factorName.value)
      analysisResult.value = aResp as any
    } catch(_e) { /* ignore */ }

    await nextTick()
    setTimeout(renderCharts, 100)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Backtest failed'
  } finally { loading.value = false }
}

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch(_e) { pools.value = [] }
}

function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function fmtNum(v: number | null, d = 2) { return v != null ? v.toFixed(d) : '—' }
function fmtDate(d: string) { return d ? d.slice(5, 10) : '—' }

onMounted(async () => {
  await loadPools()
  loadPresets()

  // Restore params from URL query
  if (route.query.pool) stockPool.value = route.query.pool as string
  if (route.query.topN) topN.value = Number(route.query.topN)
  if (route.query.capital) initialCapital.value = Number(route.query.capital)
  if (route.query.freq) rebalanceFreq.value = route.query.freq as any

  if (factorName.value) {
    // Pre-fill from analysis result if available
    try {
      const aResp = await factorsApi.analysis(factorName.value)
      analysisResult.value = aResp as any
    } catch(_e) { /* ignore */ }

    // Auto-run backtest when navigated from Registry/Analysis BT button
    await runBacktest()
  }
  window.addEventListener('resize', handleResize)
})
onUnmounted(() => { disposeCharts(); window.removeEventListener('resize', handleResize) })
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <!-- Header -->
    <div class="page-header">
      <div>
        <button class="back-btn" @click="router.push(`/factor/${encodeURIComponent(factorName)}`)">← Back</button>
        <h2 class="inline">Backtest: {{ factorName }}</h2>
      </div>
    </div>

    <!-- Config -->
    <div class="card config-card">
      <div class="config-row">
        <label>Pool</label>
        <select v-model="stockPool">
          <option value="">All</option>
          <option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option>
        </select>
        <label style="margin-left:12px">From</label>
        <input v-model="startDate" type="date" />
        <label style="margin-left:12px">To</label>
        <input v-model="endDate" type="date" />
      </div>
      <div class="config-row">
        <label>Top N</label>
        <input v-model.number="topN" type="number" min="1" max="200" />
        <label style="margin-left:12px">Capital</label>
        <input v-model.number="initialCapital" type="number" min="100000" step="100000" />
        <label style="margin-left:12px">Rebalance</label>
        <select v-model="rebalanceFreq">
          <option value="daily">Daily</option>
          <option value="weekly">Weekly</option>
          <option value="monthly">Monthly</option>
        </select>
        <button class="btn btn-primary btn-sm" :disabled="loading" @click="runBacktest">
          {{ loading ? 'Running...' : '▶ Run Backtest' }}
        </button>
        <button class="btn btn-xs" @click="showSavePreset = true; presetName = ''" title="Save current config as preset">💾 Save</button>
        <div v-if="presets.length" class="preset-dropdown" @click.outside="showPresetList = false">
          <button class="btn btn-xs" @click="showPresetList = !showPresetList">📋 Presets</button>
          <div v-if="showPresetList" class="preset-list">
            <div v-for="(p, i) in presets" :key="i" class="preset-item" @click="applyPreset(p); showPresetList = false">
              <span>{{ p.name }} <span class="preset-hint">· {{ p.freq }} · Top {{ p.topN }} · {{ p.capital.toLocaleString() }}</span></span>
              <button class="preset-del" @click.stop="deletePreset(i)">×</button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- Save Preset Modal -->
    <div v-if="showSavePreset" class="modal-overlay" @click.self="showSavePreset = false">
      <div class="preset-modal">
        <h3>Save Backtest Config</h3>
        <div class="form-group"><label>Name</label><input v-model="presetName" placeholder="e.g., Monthly Top 30" /></div>
        <div v-if="presetError" class="error-msg">{{ presetError }}</div>
        <div class="modal-actions">
          <button class="btn btn-sm" @click="showSavePreset = false">Cancel</button>
          <button class="btn btn-primary btn-sm" @click="saveCurrentAsPreset">Save</button>
        </div>
      </div>
    </div>

    <!-- Loading -->
    <div v-if="loading" class="placeholder">
      <div class="spinner"></div>
      <p>Running backtest...</p>
    </div>

    <!-- Error -->
    <div v-if="error" class="error-banner">{{ error }}</div>

    <!-- Results -->
    <template v-if="btResult && !loading">
      <!-- Metrics -->
      <div class="metrics-grid">
        <div class="metric-card"><span class="metric-label">Total Return</span><span class="metric-value" :class="(btResult.metrics?.total_return ?? 0) >= 0 ? 'pos' : 'neg'">{{ fmtPct(btResult.metrics?.total_return) }}</span></div>
        <div class="metric-card"><span class="metric-label">Ann. Return</span><span class="metric-value">{{ fmtPct(btResult.metrics?.annual_return) }}</span></div>
        <div class="metric-card"><span class="metric-label">Sharpe</span><span class="metric-value" :class="(btResult.metrics?.sharpe_ratio ?? 0) >= 0 ? 'pos' : 'neg'">{{ fmtNum(btResult.metrics?.sharpe_ratio) }}</span></div>
        <div class="metric-card"><span class="metric-label">Max DD</span><span class="metric-value neg">{{ fmtPct(btResult.metrics?.max_drawdown) }}</span></div>
        <div class="metric-card"><span class="metric-label">Win Rate</span><span class="metric-value">{{ fmtPct(btResult.metrics?.win_rate) }}</span></div>
        <div class="metric-card"><span class="metric-label">Trades</span><span class="metric-value">{{ btResult.metrics?.total_trades ?? '—' }}</span></div>
      </div>

      <!-- IC Context (if available) -->
      <div v-if="analysisResult" class="ic-context-bar">
        <span class="ic-label">IC Mean:</span><span class="ic-val" :class="analysisResult.ic_stats?.ic_mean > 0.03 ? 'pos' : analysisResult.ic_stats?.ic_mean < -0.03 ? 'neg' : ''">{{ fmtPct(analysisResult.ic_stats?.ic_mean) }}</span>
        <span class="ic-label">IC IR:</span><span class="ic-val">{{ fmtNum(analysisResult.ic_stats?.ic_ir) }}</span>
        <span class="ic-label">Hit Rate:</span><span class="ic-val">{{ fmtPct(analysisResult.ic_stats?.ic_positive_ratio) }}</span>
        <span class="ic-label">Score:</span><span class="ic-val">{{ fmtNum(analysisResult.ic_stats?.quality_score, 1) }}</span>
      </div>

      <!-- Charts -->
      <div class="charts-grid">
        <div class="card chart-card"><div id="bt-equity-chart" style="height: 240px;"></div></div>
        <div class="card chart-card"><div id="bt-drawdown-chart" style="height: 240px;"></div></div>
      </div>

      <!-- Monthly Returns Heatmap -->
      <div class="card" style="margin-bottom:12px">
        <div class="card-title">Monthly Returns</div>
        <div v-if="monthlyReturns.length" class="monthly-heatmap">
          <div class="heatmap-header">
            <span></span>
            <span v-for="m in monthLabels" :key="m" class="month-label">{{ m }}</span>
          </div>
          <div v-for="yr in annualReturns" :key="yr.year" class="heatmap-row">
            <span class="year-label">{{ yr.year }}</span>
            <template v-for="mi in 12" :key="mi">
              <span v-if="monthlyReturns.find(r => r.month === `${yr.year}-${String(mi).padStart(2, '0')}`)"
                    class="month-cell"
                    :class="monthlyReturns.find(r => r.month === `${yr.year}-${String(mi).padStart(2, '0')}`)?.return ?? 0 >= 0 ? 'pos' : 'neg'"
                    :style="{ opacity: Math.min(Math.abs(monthlyReturns.find(r => r.month === `${yr.year}-${String(mi).padStart(2, '0')}`)?.return ?? 0) * 10, 1) }">
                {{ fmtPct(monthlyReturns.find(r => r.month === `${yr.year}-${String(mi).padStart(2, '0')}`)?.return) }}
              </span>
              <span v-else class="month-cell empty"></span>
            </template>
            <span class="ann-total" :class="yr.return >= 0 ? 'pos' : 'neg'">{{ fmtPct(yr.return) }}</span>
          </div>
        </div>
        <div v-else class="empty">No monthly data available.</div>
      </div>

      <!-- Annual Returns -->
      <div class="card" style="margin-bottom:12px">
        <div class="card-title">Annual Returns</div>
        <table class="af ann-table" v-if="annualReturns.length">
          <thead><tr><th>Year</th><th>Return</th></tr></thead>
          <tbody>
            <tr v-for="yr in annualReturns" :key="yr.year">
              <td class="mono">{{ yr.year }}</td>
              <td :class="yr.return >= 0 ? 'pos' : 'neg'">{{ fmtPct(yr.return) }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Cost Analysis -->
      <div class="card" style="margin-bottom:12px">
        <div class="card-title">Cost Analysis (Estimated)</div>
        <div v-if="costAnalysis" class="cost-grid">
          <div class="cost-item"><span class="cost-label">Total Trades</span><span class="cost-val">{{ costAnalysis.totalTrades }}</span></div>
          <div class="cost-item"><span class="cost-label">Commission</span><span class="cost-val">¥{{ costAnalysis.commission.toFixed(0) }}</span></div>
          <div class="cost-item"><span class="cost-label">Stamp Duty</span><span class="cost-val">¥{{ costAnalysis.stampDuty.toFixed(0) }}</span></div>
          <div class="cost-item"><span class="cost-label">Slippage</span><span class="cost-val">¥{{ costAnalysis.slippage.toFixed(0) }}</span></div>
          <div class="cost-item"><span class="cost-label">Total Est. Cost</span><span class="cost-val neg">¥{{ costAnalysis.totalEstCost.toFixed(0) }}</span></div>
          <div class="cost-item"><span class="cost-label">Cost % of Capital</span><span class="cost-val">{{ costAnalysis.costPct.toFixed(2) }}%</span></div>
        </div>
      </div>

      <!-- Drawdown Details -->
      <div class="card" style="margin-bottom:12px">
        <div class="card-title">Top Drawdowns</div>
        <table class="af dd-table" v-if="drawdownDetails.length">
          <thead><tr><th>#</th><th>Start</th><th>End</th><th>Depth</th><th>Duration (days)</th></tr></thead>
          <tbody>
            <tr v-for="(dd, i) in drawdownDetails" :key="i">
              <td class="mono">{{ i + 1 }}</td>
              <td class="mono">{{ fmtDate(dd.start) }}</td>
              <td class="mono">{{ fmtDate(dd.end) }}</td>
              <td class="neg mono">{{ fmtPct(dd.depth) }}</td>
              <td class="mono">{{ dd.duration }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Recent Signals -->
      <div v-if="btResult.recent_signals?.length" class="card">
        <div class="card-title">Recent Signals (Top {{ topN }} stocks)</div>
        <table class="af signals-table">
          <thead>
            <tr><th style="width:40px">#</th><th v-for="day in btResult.recent_signals.slice(0, 10)" :key="day.date" class="sig-date">{{ day.date }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="rank in Math.min(10, (btResult.recent_signals[0]?.stocks?.length ?? 0))" :key="rank">
              <td class="mono rank-cell">{{ rank }}</td>
              <td v-for="day in btResult.recent_signals.slice(0, 10)" :key="day.date" class="mono stock-cell">
                {{ day.stocks?.[rank - 1]?.symbol || '—' }}
                <span class="score">{{ day.stocks?.[rank - 1]?.score?.toFixed(3) }}</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Portfolio Info -->
      <div class="info-bar">
        <span class="info-label">Config:</span>
        <span>Equal Weight · Top {{ btResult.top_n ?? topN }} · {{ btResult.rebalance_freq ?? rebalanceFreq }} rebalance</span>
        <span v-if="btResult.pool_universe_size" class="info-label" style="margin-left:12px">Universe:</span>
        <span v-if="btResult.pool_universe_size">{{ btResult.pool_universe_size }} stocks</span>
      </div>
    </template>

    <!-- Empty -->
    <div v-if="!btResult && !loading" class="placeholder">
      <p>Configure parameters and click <strong>Run Backtest</strong> to start.</p>
    </div>
  </div>
</template>

<script lang="ts">
const monthLabels = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
</script>

<style scoped>
.page-header { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; font-family: var(--mono); }
.back-btn { background: none; border: none; color: var(--text2); cursor: pointer; font-size: 12px; padding: 0; }
.back-btn:hover { color: var(--text); }

.config-card { margin-bottom: 12px; }
.config-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 6px; }
.config-row label { font-size: 11px; color: var(--text2); min-width: 50px; }
.config-row select, .config-row input { padding: 4px 8px; background: var(--bg); border: 1px solid var(--border); border-radius: 4px; color: var(--text); font-size: 11px; }
.config-row input[type="number"] { width: 80px; }

/* Presets */
.preset-dropdown { position: relative; display: inline-block; }
.preset-list { position: absolute; top: 100%; right: 0; z-index: 100; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); box-shadow: 0 8px 32px rgba(0,0,0,0.4); padding: 4px 0; min-width: 220px; }
.preset-item { display: flex; justify-content: space-between; align-items: center; padding: 4px 10px; font-size: 11px; cursor: pointer; }
.preset-item:hover { background: var(--hover); }
.preset-hint { color: var(--text2); font-size: 10px; }
.preset-del { background: none; border: none; color: var(--text2); cursor: pointer; font-size: 14px; padding: 0 4px; }
.preset-del:hover { color: var(--red); }

/* Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.6); display: flex; align-items: center; justify-content: center; z-index: 200; }
.preset-modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; width: 360px; max-width: 90vw; }
.preset-modal h3 { margin: 0 0 16px; font-size: 15px; }
.form-group { margin-bottom: 14px; }
.form-group label { display: block; font-size: 12px; color: var(--text2); margin-bottom: 6px; }
.form-group input { width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 13px; box-sizing: border-box; }
.form-group input:focus { outline: none; border-color: var(--primary); }
.modal-actions { display: flex; justify-content: flex-end; gap: 8px; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; margin-bottom: 12px; }
.card-title { font-size: 11px; text-transform: uppercase; color: var(--text2); font-weight: 600; margin-bottom: 10px; }

/* Metrics */
.metrics-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 12px; }
@media (max-width: 1000px) { .metrics-grid { grid-template-columns: repeat(2, 1fr); } }
.metric-card { text-align: center; padding: 14px 10px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.metric-label { font-size: 10px; color: var(--text2); text-transform: uppercase; display: block; margin-bottom: 4px; }
.metric-value { font-size: 20px; font-weight: 700; display: block; }
.metric-value.pos { color: #059669; }
.metric-value.neg { color: #dc2626; }

/* IC Context Bar */
.ic-context-bar { display: flex; align-items: center; gap: 12px; padding: 8px 16px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); margin-bottom: 12px; font-size: 12px; }
.ic-label { color: var(--text2); font-size: 10px; text-transform: uppercase; }
.ic-val { font-weight: 600; font-family: var(--mono); }

/* Charts */
.charts-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 12px; }
@media (max-width: 900px) { .charts-grid { grid-template-columns: 1fr; } }
.chart-card { margin-bottom: 0; }

/* Monthly Heatmap */
.monthly-heatmap { font-size: 11px; font-family: var(--mono); }
.heatmap-header { display: grid; grid-template-columns: 50px repeat(12, 1fr) 60px; gap: 2px; margin-bottom: 2px; }
.month-label { text-align: center; font-size: 9px; color: var(--text2); }
.heatmap-row { display: grid; grid-template-columns: 50px repeat(12, 1fr) 60px; gap: 2px; margin-bottom: 2px; }
.year-label { font-size: 11px; color: var(--text2); }
.month-cell { text-align: center; padding: 3px 2px; border-radius: 2px; font-size: 10px; }
.month-cell.pos { background: rgba(5, 150, 105, 0.3); color: #059669; }
.month-cell.neg { background: rgba(220, 38, 38, 0.3); color: #dc2626; }
.month-cell.empty { background: var(--bg); color: var(--text2); }
.ann-total { font-weight: 600; text-align: center; }
.ann-total.pos { color: #059669; }
.ann-total.neg { color: #dc2626; }

/* Cost Grid */
.cost-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.cost-item { display: flex; flex-direction: column; align-items: center; padding: 8px; background: var(--bg); border-radius: 4px; }
.cost-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.cost-val { font-size: 14px; font-weight: 600; font-family: var(--mono); }
.cost-val.neg { color: #dc2626; }

/* Tables */
.af { width: 100%; border-collapse: collapse; font-size: 11px; }
.af th { text-align: left; padding: 5px 6px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.af td { padding: 4px 6px; border-bottom: 1px solid var(--border); }
.ann-table { width: auto; }
.dd-table { }
.dd-table .neg { color: #dc2626; font-weight: 600; }
.signals-table { }
.rank-cell { text-align: center; color: var(--text2); }
.stock-cell { font-size: 10px; }
.score { color: var(--text2); font-size: 9px; margin-left: 2px; }

/* Info Bar */
.info-bar { display: flex; align-items: center; gap: 4px; font-size: 11px; color: var(--text2); }
.info-label { font-weight: 600; }

/* Common */
.pos { color: #059669; }
.neg { color: #dc2626; }
.mono { font-family: var(--mono); }

.error-banner { background: #fef2f2; color: #dc2626; padding: 10px 14px; border-radius: 8px; margin-bottom: 16px; font-size: 13px; }
.placeholder { text-align: center; padding: 60px; color: var(--text2); }
.placeholder p { margin: 4px 0; font-size: 13px; }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
</style>
