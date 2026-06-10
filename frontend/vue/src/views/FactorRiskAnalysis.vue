<script setup lang="ts">
/**
 * Factor Risk Analysis — production-grade risk evaluation page.
 * Combines transaction cost modeling, walk-forward validation,
 * risk metrics (VaR/CVaR/drawdown), and multiple testing correction.
 */
import { ref, computed, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { factorsApi, riskApi } from '@/services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const route = useRoute()
const router = useRouter()

const factorName = ref('')
const stockPool = ref('')
const pools = ref<any[]>([])
const error = ref('')
const activeTab = ref('costs')

// Track which tabs have been loaded
const loadedTabs = ref(new Set<string>())

// ── Transaction Costs ──
const costResult = ref<any>(null)
const costLoading = ref(false)
const costConfig = ref({
  commission_rate: 0.0003,
  stamp_duty_rate: 0.0005,
  slippage_bps: 3.0,
  market_impact_coeff: 0.1,
})

// ── Walk-Forward ──
const wfResult = ref<any>(null)
const wfLoading = ref(false)
const wfConfig = ref({
  scheme: 'expanding',
  train_months: 12,
  test_months: 3,
  embargo_days: 5,
})

// ── Batch Walk-Forward ──
const batchMode = ref(false)
const wfBatchSelected = ref<string[]>([])
const wfBatchLoading = ref(false)
const wfBatchResults = ref<any[]>([])
const wfBatchProgress = ref({ status: 'idle', total: 0, completed: 0, current: '' })
const wfBatchSelectAll = ref(false)

const wfBatchSelectedCount = computed(() => wfBatchSelected.value.length)
const sortedBatchResults = computed(() =>
  [...wfBatchResults.value].sort((a, b) => b.mean_oos_ic - a.mean_oos_ic)
)

function selectAllFactors() {
  if (wfBatchSelectAll.value) {
    wfBatchSelected.value = []
    wfBatchSelectAll.value = false
  } else {
    wfBatchSelected.value = factorList.value.map(f => f.factor_name)
    wfBatchSelectAll.value = true
  }
}

async function runBatchWalkForward() {
  if (wfBatchSelected.value.length === 0) return
  wfBatchLoading.value = true
  wfBatchResults.value = []
  try {
    await riskApi.batchWalkForward({
      factors: wfBatchSelected.value,
      stock_pool: stockPool.value || undefined,
      ...wfConfig.value,
    }) as any
    // Poll progress
    const pollInterval = setInterval(async () => {
      const resp = await riskApi.batchWalkForwardProgress() as any
      wfBatchProgress.value = resp
      if (resp.status === 'completed' || resp.status === 'failed') {
        clearInterval(pollInterval)
        wfBatchLoading.value = false
        if (resp.results) wfBatchResults.value = resp.results
      }
    }, 1000)
  } catch (e: any) {
    wfBatchLoading.value = false
  }
}

// ── Risk Analysis ──
const riskResult = ref<any>(null)
const riskLoading = ref(false)
const riskConfig = ref({
  max_drawdown_pct: 0.15,
  max_single_weight: 0.10,
  var_confidence: 0.95,
})

// ── Multiple Testing ──
const mtResult = ref<any>(null)
const mtLoading = ref(false)
const mtAlpha = ref(0.05)

// ── Benchmark Comparison ──
const benchResult = ref<any>(null)
const benchLoading = ref(false)
const benchConfig = ref({
  benchmark: '000300',
  start_date: '',
  end_date: '',
})
const benchmarks = [
  { code: '000300', name: 'CSI 300', color: '#3b82f6' },
  { code: '000905', name: 'CSI 500', color: '#059669' },
  { code: '000852', name: 'CSI 1000', color: '#f59e0b' },
]

// ── Factor Switcher ──
const factorList = ref<any[]>([])

// ── Portfolio Mode (from Combination/Editor) ──
const portfolioMode = ref(false)
const portfolioData = ref<any>(null)
const portfolioResult = ref<any>(null)
const portfolioLoading = ref(false)

let portEquityChart: echarts.ECharts | null = null
let portDDChart: echarts.ECharts | null = null

async function loadFactorList() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    factorList.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch { /* ignore */ }
}

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch { pools.value = [] }
}

/** Load a specific tab on first access. */
async function loadTab(tab: string) {
  if (loadedTabs.value.has(tab)) return
  if (!factorName.value) { error.value = 'Enter a factor name first'; return }
  loadedTabs.value.add(tab)

  if (tab === 'costs') await runCostAnalysis()
  else if (tab === 'walkforward') await runWalkForward()
  else if (tab === 'risk') await runRiskAnalysis()
  else if (tab === 'multipletesting') await runMultipleTesting()
  else if (tab === 'benchmark') await runBenchmark()
}

// Watch tab changes to lazy-load
watch(activeTab, (tab) => loadTab(tab))

const tabLoading = computed(() => {
  if (activeTab.value === 'costs') return costLoading.value
  if (activeTab.value === 'walkforward') return wfLoading.value
  if (activeTab.value === 'risk') return riskLoading.value
  if (activeTab.value === 'multipletesting') return mtLoading.value
  if (activeTab.value === 'benchmark') return benchLoading.value
  return false
})

async function runCostAnalysis() {
  costLoading.value = true
  try {
    const resp = await riskApi.transactionCosts({
      factor_name: factorName.value,
      stock_pool: stockPool.value || undefined,
      ...costConfig.value,
    }) as any
    costResult.value = resp
  } catch (e: any) { /* ignored */ }
  finally { costLoading.value = false }
}

async function runWalkForward() {
  wfLoading.value = true
  try {
    const resp = await riskApi.walkForward({
      factor_name: factorName.value,
      stock_pool: stockPool.value || undefined,
      ...wfConfig.value,
    }) as any
    wfResult.value = resp
  } catch (e: any) { /* ignored */ }
  finally { wfLoading.value = false }
}

async function runRiskAnalysis() {
  riskLoading.value = true
  try {
    const resp = await riskApi.riskAnalysis({
      factor_name: factorName.value,
      stock_pool: stockPool.value || undefined,
      ...riskConfig.value,
    }) as any
    riskResult.value = resp
  } catch (e: any) { /* ignored */ }
  finally { riskLoading.value = false }
}

async function runMultipleTesting() {
  mtLoading.value = true
  try {
    const resp = await riskApi.significanceTest({
      factor_name: factorName.value,
      stock_pool: stockPool.value || undefined,
      alpha: mtAlpha.value,
    }) as any
    mtResult.value = resp
  } catch (e: any) { /* ignored */ }
  finally { mtLoading.value = false }
}

async function runBenchmark() {
  benchLoading.value = true
  try {
    // Fetch benchmark data via data API
    const api = (await import('@/services/client')).default
    const resp = await api.get('/factor/backtest/benchmark', {
      params: {
        factor_name: factorName.value,
        stock_pool: stockPool.value || undefined,
        benchmark: benchConfig.value.benchmark,
        start_date: benchConfig.value.start_date || undefined,
        end_date: benchConfig.value.end_date || undefined,
      },
    }) as any
    benchResult.value = resp
  } catch (e: any) { /* ignored */ }
  finally { benchLoading.value = false }
}

// ── Charts ──
let costChart: echarts.ECharts | null = null
let wfChart: echarts.ECharts | null = null
let drawdownChart: echarts.ECharts | null = null
let returnDistChart: echarts.ECharts | null = null
let benchChart: echarts.ECharts | null = null

function renderCostChart() {
  const el = document.getElementById('cost-compare-chart')
  if (!el || !costResult.value) return
  costChart?.dispose()
  costChart = echarts.init(el)

  const gross = costResult.value.cost_adjusted_curve || []
  const net = costResult.value.net_daily_returns || []
  const dates = gross.map((g: any) => g.date?.slice(5, 10) || '')

  costChart.setOption({
    title: { text: 'Gross vs Cost-Adjusted Equity', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 30, right: 16, bottom: 28, left: 56 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9 } },
    tooltip: { trigger: 'axis' },
    legend: { top: 0, textStyle: { fontSize: 10 } },
    series: [
      {
        name: 'Gross', type: 'line', data: gross.map((g: any) => g.value),
        smooth: true, showSymbol: false, lineStyle: { width: 1.5, color: '#3b82f6', type: 'dashed' },
      },
      {
        name: 'Cost-Adjusted', type: 'line', data: gross.map((g: any, i: number) => {
          // Recompute from net returns if available
          if (net.length > i) {
            let cum = 1.0
            for (let j = 0; j <= i; j++) cum *= (1 + (net[j] || 0))
            return cum
          }
          return g.value
        }),
        smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#059669' },
        areaStyle: { color: 'rgba(5,150,105,0.1)' },
      },
    ],
  })
}

function renderWFChart() {
  const el = document.getElementById('wf-chart')
  if (!el || !wfResult.value || !wfResult.value.splits) return
  wfChart?.dispose()
  wfChart = echarts.init(el)

  const splits = wfResult.value.splits
  const labels = splits.map((_: any, i: number) => `Split ${i + 1}`)
  const isIC = splits.map((s: any) => s.is_ic || 0)
  const oosIC = splits.map((s: any) => s.oos_ic || 0)

  wfChart.setOption({
    title: { text: 'In-Sample vs Out-of-Sample IC', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 30, right: 16, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: labels, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => (v * 100).toFixed(1) + '%' } },
    tooltip: { trigger: 'axis' },
    legend: { top: 0, textStyle: { fontSize: 10 } },
    series: [
      {
        name: 'IS IC', type: 'bar', data: isIC.map((v: number) => +(v * 100).toFixed(2)),
        barMaxWidth: 20, itemStyle: { color: '#3b82f6' },
      },
      {
        name: 'OOS IC', type: 'bar', data: oosIC.map((v: number) => +(v * 100).toFixed(2)),
        barMaxWidth: 20, itemStyle: { color: '#059669' },
      },
    ],
  })
}

function renderDrawdownChart() {
  const el = document.getElementById('drawdown-visual-chart')
  if (!el || !costResult.value) return
  drawdownChart?.dispose()
  drawdownChart = echarts.init(el)

  const curve = costResult.value.cost_adjusted_curve || []
  if (!curve.length) return

  const values = curve.map((c: any) => c.value)
  const dates = curve.map((c: any) => c.date?.slice(5, 10) || '')
  const runningMax = values.map((_: any, i: number) => Math.max(...values.slice(0, i + 1)))
  const dd = values.map((v: number, i: number) => (v - runningMax[i]) / (runningMax[i] + 1e-8))

  drawdownChart.setOption({
    title: { text: 'Drawdown', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 30, right: 16, bottom: 28, left: 56 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', max: 0, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => (v * 100).toFixed(1) + '%' } },
    tooltip: { trigger: 'axis' },
    series: [{
      type: 'line', data: dd, smooth: true, showSymbol: false,
      lineStyle: { width: 2, color: '#ef4444' },
      areaStyle: { color: 'rgba(239,68,68,0.2)' },
    }],
  })
}

function renderReturnDistChart() {
  const el = document.getElementById('return-dist-chart')
  if (!el || !costResult.value) return
  returnDistChart?.dispose()
  returnDistChart = echarts.init(el)

  const net = costResult.value.net_daily_returns || []
  if (!net.length) return

  const bins = 50
  const min = Math.min(...net)
  const max = Math.max(...net)
  const step = (max - min) / bins
  const histogram = new Array(bins).fill(0)
  net.forEach((v: number) => {
    const idx = Math.min(Math.floor((v - min) / step), bins - 1)
    histogram[idx]++
  })
  const labels = histogram.map((_, i) => (min + i * step).toFixed(3))

  returnDistChart.setOption({
    title: { text: 'Return Distribution', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 30, right: 16, bottom: 28, left: 56 },
    xAxis: { type: 'category', data: labels, axisLabel: { fontSize: 8, rotate: 45 } },
    yAxis: { type: 'value', splitLine: { show: false }, axisLabel: { fontSize: 9 } },
    series: [{
      type: 'bar', data: histogram, barMaxWidth: 8,
      itemStyle: { color: (p: any) => p.dataIndex < bins / 2 ? '#ef4444' : '#3b82f6' },
    }],
  })
}

function renderBenchChart() {
  const el = document.getElementById('bench-chart')
  if (!el || !benchResult.value) return
  benchChart?.dispose()
  benchChart = echarts.init(el)

  const factorCurve = benchResult.value.factor_curve || []
  const benchCurve = benchResult.value.benchmark_curve || []
  if (!factorCurve.length || !benchCurve.length) return

  const dates = factorCurve.map((c: any) => c.date?.slice(5, 10) || '')
  const benchInfo = benchmarks.find(b => b.code === benchConfig.value.benchmark)

  benchChart.setOption({
    title: { text: `${benchInfo?.name || 'Benchmark'} vs Factor LS`, left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 30, right: 16, bottom: 28, left: 56 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => (v * 100).toFixed(0) + '%' } },
    tooltip: { trigger: 'axis' },
    legend: { top: 0, textStyle: { fontSize: 10 } },
    series: [
      {
        name: 'Factor LS', type: 'line', data: factorCurve.map((c: any) => c.value || 0),
        smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#8b5cf6' },
      },
      {
        name: benchInfo?.name || 'Benchmark', type: 'line', data: benchCurve.map((c: any) => c.value || 0),
        smooth: true, showSymbol: false, lineStyle: { width: 1.5, color: benchInfo?.color || '#3b82f6', type: 'dashed' },
      },
    ],
  })
}

function disposeCharts() {
  costChart?.dispose(); costChart = null
  wfChart?.dispose(); wfChart = null
  drawdownChart?.dispose(); drawdownChart = null
  returnDistChart?.dispose(); returnDistChart = null
  benchChart?.dispose(); benchChart = null
}
function handleResize() {
  costChart?.resize(); wfChart?.resize(); drawdownChart?.resize(); returnDistChart?.resize(); benchChart?.resize()
}

// ── Formatting ──
function fmtPct(v: number) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function fmtNum(v: number, d = 2) { return v != null ? v.toFixed(d) : '—' }
function riskClass(v: number, thresholds: [number, number] = [0.05, 0.10]) {
  if (v < thresholds[0]) return 'positive'
  if (v < thresholds[1]) return ''
  return 'negative'
}

onMounted(async () => {
  await loadPools()
  await loadFactorList()

  const preFactor = route.query.factor as string
  if (preFactor) {
    factorName.value = preFactor
    // Auto-load all tabs when navigated from another page
    await nextTick()
    // Trigger all tabs to load concurrently (loadTab marks them in loadedTabs internally)
    loadTab('costs')
    loadTab('walkforward')
    loadTab('risk')
    loadTab('multipletesting')
    loadTab('benchmark')
  }

  // Portfolio mode: loaded from Combination or Editor
  if (route.query.portfolio) {
    const raw = sessionStorage.getItem('af-portfolio-risk')
    if (raw) {
      portfolioData.value = JSON.parse(raw)
      portfolioMode.value = true
      await runPortfolioRisk()
    }
  }

  window.addEventListener('resize', handleResize)
})

async function runPortfolioRisk() {
  if (!portfolioData.value?.portfolio_value) return
  portfolioLoading.value = true; error.value = ''
  try {
    const resp = await riskApi.portfolioRisk({
      portfolio_value: portfolioData.value.portfolio_value,
    }) as any
    portfolioResult.value = resp
    await nextTick()
    setTimeout(renderPortfolioCharts, 100)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Portfolio risk analysis failed'
  } finally {
    portfolioLoading.value = false
  }
}

function createStrategyFromPortfolio() {
  if (!portfolioData.value) return
  router.push({
    path: '/factor-strategies',
    query: {
      factors: (portfolioData.value.factors || []).join(','),
    },
  })
}

function backToCombination() {
  router.push('/factor-combination')
}

function renderPortfolioCharts() {
  if (!portfolioResult.value || !portfolioData.value) return
  renderPortEquityChart()
  renderPortDDChart()
}

function renderPortEquityChart() {
  const el = document.getElementById('port-equity-chart')
  if (!el || !portfolioResult.value?.cost_adjusted) return
  portEquityChart?.dispose()
  portEquityChart = echarts.init(el)

  const gross = portfolioResult.value.cost_adjusted.cost_adjusted_curve || []
  const dates = gross.map((p: any) => p.date?.slice(5, 10) || '')
  const values = gross.map((p: any) => p.value || 1)

  portEquityChart.setOption({
    title: { text: 'Portfolio Equity Curve', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 30, right: 16, bottom: 28, left: 56 },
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

function renderPortDDChart() {
  const el = document.getElementById('port-dd-chart')
  if (!el || !portfolioResult.value?.cost_adjusted) return
  portDDChart?.dispose()
  portDDChart = echarts.init(el)

  const gross = portfolioResult.value.cost_adjusted.cost_adjusted_curve || []
  if (!gross.length) return
  const dates = gross.map((p: any) => p.date?.slice(5, 10) || '')
  const values = gross.map((p: any) => p.value || 1)

  let runningMax = 1
  const dd = values.map((v: number) => {
    if (v > runningMax) runningMax = v
    return (v - runningMax) / (runningMax + 1e-8)
  })

  portDDChart.setOption({
    title: { text: 'Drawdown', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 30, right: 16, bottom: 28, left: 56 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', max: 0, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => (v * 100).toFixed(1) + '%' } },
    tooltip: { trigger: 'axis' },
    series: [{
      type: 'line', data: dd, smooth: true, showSymbol: false,
      lineStyle: { width: 2, color: '#ef4444' },
      areaStyle: { color: 'rgba(239,68,68,0.2)' },
    }],
  })
}

onUnmounted(() => { disposeCharts(); window.removeEventListener('resize', handleResize) })
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Risk & Validation</h2>
        <span class="stats">Transaction costs · Walk-forward · Risk metrics · Multiple testing</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-sm btn-success" v-if="factorName" @click="router.push({ path: '/factor-strategies', query: { factors: factorName } })" title="Create strategy from this factor">🚀 Strategy</button>
        <button class="btn btn-sm" @click="router.push('/factor-screening')">← Screening</button>
      </div>
    </div>

    <!-- Controls -->
    <div class="controls">
      <div class="factor-select">
        <input v-model="factorName" type="text" class="af-input" placeholder="Factor name (e.g. roc_5)" list="factor-datalist" />
        <datalist id="factor-datalist">
          <option v-for="f in factorList" :key="f.factor_name" :value="f.factor_name" />
        </datalist>
      </div>
      <select v-model="stockPool" class="af-select">
        <option value="">All Stocks</option>
        <option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option>
      </select>
      <button class="btn btn-primary btn-sm" :disabled="tabLoading || !factorName" @click="loadTab(activeTab)">
        {{ tabLoading ? 'Analyzing...' : 'Run Analysis' }}
      </button>
    </div>

    <div v-if="error" class="error-banner">{{ error }}</div>

    <!-- Portfolio Mode Banner -->
    <template v-if="portfolioMode">
      <div class="portfolio-banner">
        <div class="portfolio-info">
          <h3>📊 Portfolio Risk Analysis</h3>
          <span class="portfolio-label">{{ portfolioData?.label || 'Multi-Factor Combination' }}</span>
          <span v-if="portfolioData?.factors" class="portfolio-factors">
            {{ (portfolioData.factors as string[]).join(', ') }}
          </span>
        </div>
        <div class="portfolio-actions">
          <button class="btn btn-sm" @click="backToCombination">← Back to Combination</button>
          <button class="btn btn-sm btn-success" @click="createStrategyFromPortfolio">🚀 Create Strategy</button>
        </div>
      </div>

      <!-- Portfolio Results -->
      <div v-if="portfolioLoading" class="placeholder"><div class="spinner"></div><p>Analyzing portfolio risk...</p></div>
      <template v-else-if="portfolioResult">
        <!-- Summary Metrics -->
        <div class="metrics-grid" style="margin-bottom: 12px;">
          <div class="metric-card">
            <span class="metric-label">Total Return</span>
            <span class="metric-value">{{ fmtPct(portfolioResult.total_return) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Annual Return</span>
            <span class="metric-value">{{ fmtPct(portfolioResult.annual_return) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Sharpe</span>
            <span class="metric-value" :class="portfolioResult.sharpe > 1 ? 'positive' : ''">{{ fmtNum(portfolioResult.sharpe) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Max Drawdown</span>
            <span class="metric-value neg">{{ fmtPct(portfolioResult.risk_metrics?.max_drawdown) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">VaR 95%</span>
            <span class="metric-value neg">{{ fmtPct(portfolioResult.risk_metrics?.var_95) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">CVaR 95%</span>
            <span class="metric-value neg">{{ fmtPct(portfolioResult.risk_metrics?.cvar_95) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Gross Sharpe</span>
            <span class="metric-value">{{ fmtNum(portfolioResult.cost_adjusted?.gross_sharpe) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Net Sharpe (after costs)</span>
            <span class="metric-value">{{ fmtNum(portfolioResult.cost_adjusted?.net_sharpe) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Cost Drag</span>
            <span class="metric-value neg">{{ fmtPct(portfolioResult.cost_adjusted?.cost_drag) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Calmar</span>
            <span class="metric-value">{{ fmtNum(portfolioResult.risk_metrics?.calmar_ratio) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Sortino</span>
            <span class="metric-value">{{ fmtNum(portfolioResult.risk_metrics?.sortino_ratio) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Trading Days</span>
            <span class="metric-value">{{ portfolioResult.n_trading_days ?? 0 }}</span>
          </div>
        </div>

        <!-- Charts -->
        <div class="charts-grid" style="margin-top: 12px;">
          <div class="card">
            <div id="port-equity-chart" class="chart"></div>
          </div>
          <div class="card">
            <div id="port-dd-chart" class="chart"></div>
          </div>
        </div>

        <!-- Stop-loss warning -->
        <div v-if="portfolioResult.stop_loss?.triggered" class="stop-loss-alert">
          ⚠️ <strong>Stop-Loss Triggered!</strong>
          Max drawdown reached {{ fmtPct(portfolioResult.stop_loss.max_drawdown) }}
          on {{ portfolioResult.stop_loss.trigger_date }}.
        </div>

        <!-- Next steps -->
        <div class="card" style="margin-top: 12px;">
          <div class="card-title">Next Steps</div>
          <div class="next-actions">
            <button class="btn btn-success btn-sm" @click="createStrategyFromPortfolio">🚀 Create Strategy</button>
            <button class="btn btn-sm" @click="backToCombination">← Back to Combination</button>
          </div>
        </div>
      </template>
    </template>

    <!-- Regular Factor Mode (hidden in portfolio mode) -->
    <template v-if="!portfolioMode">
    <div class="tabs">
      <button class="tab" :class="{ active: activeTab === 'costs' }" @click="activeTab = 'costs'">
        💰 Transaction Costs
      </button>
      <button class="tab" :class="{ active: activeTab === 'walkforward' }" @click="activeTab = 'walkforward'">
        📊 Walk-Forward
      </button>
      <button class="tab" :class="{ active: activeTab === 'risk' }" @click="activeTab = 'risk'">
        🛡️ Risk Metrics
      </button>
      <button class="tab" :class="{ active: activeTab === 'multipletesting' }" @click="activeTab = 'multipletesting'">
        🔬 Multiple Testing
      </button>
      <button class="tab" :class="{ active: activeTab === 'benchmark' }" @click="activeTab = 'benchmark'">
        📈 Benchmark
      </button>
    </div>

    <!-- ═══ Tab 1: Transaction Costs ═══ -->
    <div v-if="activeTab === 'costs'">
      <!-- Config -->
      <div class="card" style="margin-bottom: 12px;">
        <div class="card-header">
          <span class="card-title">Cost Configuration (A-share defaults)</span>
          <button class="btn btn-xs" :disabled="costLoading || !factorName" @click="runCostAnalysis">
            {{ costLoading ? 'Computing...' : 'Recompute' }}
          </button>
        </div>
        <div class="config-grid">
          <div class="config-item">
            <label>Commission</label>
            <input v-model.number="costConfig.commission_rate" type="number" step="0.0001" min="0" />
            <span class="config-hint">{{ (costConfig.commission_rate * 100).toFixed(2) }}%</span>
          </div>
          <div class="config-item">
            <label>Stamp Duty (sell)</label>
            <input v-model.number="costConfig.stamp_duty_rate" type="number" step="0.0001" min="0" />
            <span class="config-hint">{{ (costConfig.stamp_duty_rate * 100).toFixed(2) }}%</span>
          </div>
          <div class="config-item">
            <label>Slippage</label>
            <input v-model.number="costConfig.slippage_bps" type="number" step="0.5" min="0" />
            <span class="config-hint">{{ costConfig.slippage_bps }} bps</span>
          </div>
          <div class="config-item">
            <label>Impact Coeff</label>
            <input v-model.number="costConfig.market_impact_coeff" type="number" step="0.01" min="0" />
            <span class="config-hint">sqrt model</span>
          </div>
        </div>
      </div>

      <!-- Results -->
      <template v-if="costResult">
        <div class="metrics-grid">
          <div class="metric-card">
            <span class="metric-label">Gross Return</span>
            <span class="metric-value pos">{{ fmtPct(costResult.metrics?.gross_return ?? costResult.gross_total_return) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Net Return</span>
            <span class="metric-value">{{ fmtPct(costResult.metrics?.net_return ?? costResult.cost_adjusted_return) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Cost Drag</span>
            <span class="metric-value neg">{{ fmtPct(costResult.metrics?.cost_drag) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Gross Sharpe</span>
            <span class="metric-value">{{ fmtNum(costResult.metrics?.gross_sharpe ?? costResult.gross_sharpe) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Net Sharpe</span>
            <span class="metric-value">{{ fmtNum(costResult.metrics?.net_sharpe ?? costResult.cost_adjusted_sharpe) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Avg Daily Cost</span>
            <span class="metric-value">{{ costResult.avg_daily_cost_bps ?? 0 }} bps</span>
          </div>
        </div>

        <div class="charts-grid">
          <div class="card">
            <div id="cost-compare-chart" class="chart"></div>
          </div>
          <div class="card">
            <div id="drawdown-visual-chart" class="chart"></div>
          </div>
        </div>

        <div class="charts-grid" style="margin-top: 12px;">
          <div class="card">
            <div id="return-dist-chart" class="chart"></div>
          </div>
          <div class="card">
            <div class="card-title">Cost Breakdown</div>
            <table class="af stat-table" v-if="costResult.cost_breakdown">
              <tbody>
                <tr><td class="label">Commission</td><td class="mono">{{ fmtPct(costResult.cost_breakdown.commission) }}</td></tr>
                <tr><td class="label">Stamp Duty</td><td class="mono">{{ fmtPct(costResult.cost_breakdown.stamp_duty) }}</td></tr>
                <tr><td class="label">Slippage</td><td class="mono">{{ fmtPct(costResult.cost_breakdown.slippage) }}</td></tr>
                <tr><td class="label">Market Impact</td><td class="mono">{{ fmtPct(costResult.cost_breakdown.market_impact) }}</td></tr>
                <tr><td class="label"><strong>Total</strong></td><td class="mono"><strong>{{ fmtPct((costResult.cost_breakdown.commission || 0) + (costResult.cost_breakdown.stamp_duty || 0) + (costResult.cost_breakdown.slippage || 0) + (costResult.cost_breakdown.market_impact || 0)) }}</strong></td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </template>

      <div v-else-if="costLoading" class="placeholder"><div class="spinner"></div><p>Computing transaction costs...</p></div>
      <div v-else class="placeholder">
        <p>Enter a factor name and click <strong>Run Analysis</strong> to see cost-adjusted performance.</p>
      </div>
    </div>

    <!-- ═══ Tab 2: Walk-Forward Validation ═══ -->
    <div v-if="activeTab === 'walkforward'">

      <!-- Batch Mode Toggle -->
      <div class="wf-mode-toggle">
        <button class="mode-btn" :class="{ active: !batchMode }" @click="batchMode = false">Single Factor</button>
        <button class="mode-btn" :class="{ active: batchMode }" @click="batchMode = true">Batch Mode</button>
      </div>

      <!-- Batch Mode -->
      <template v-if="batchMode">
        <div class="card" style="margin-bottom: 12px;">
          <div class="card-header">
            <span class="card-title">Batch Walk-Forward</span>
            <div>
              <button class="btn btn-xs" @click="selectAllFactors">{{ wfBatchSelectAll ? 'Deselect All' : 'Select All' }}</button>
              <button class="btn btn-xs btn-primary" :disabled="wfBatchLoading || wfBatchSelected.length === 0" @click="runBatchWalkForward" style="margin-left: 4px;">
                {{ wfBatchLoading ? 'Running...' : `Run Batch (${wfBatchSelected.length})` }}
              </button>
            </div>
          </div>

          <!-- Factor Selection -->
          <div class="factor-checkbox-grid">
            <label v-for="f in factorList" :key="f.factor_name" class="factor-checkbox" :class="{ selected: wfBatchSelected.includes(f.factor_name) }">
              <input type="checkbox" :value="f.factor_name" v-model="wfBatchSelected" />
              <span class="factor-name">{{ f.factor_name }}</span>
              <span class="factor-ic">IC={{ (f.ic_mean ?? 0).toFixed(3) }}</span>
            </label>
          </div>

          <!-- Progress -->
          <div v-if="wfBatchLoading || wfBatchProgress.status === 'running'" class="progress-bar-compact" style="margin-top: 8px;">
            <div class="progress-fill" :style="{ width: (wfBatchProgress.total > 0 ? (wfBatchProgress.completed / wfBatchProgress.total * 100) : 0) + '%' }"></div>
            <span class="progress-pct">{{ wfBatchProgress.completed }}/{{ wfBatchProgress.total }}</span>
          </div>
        </div>

        <!-- Batch Results -->
        <template v-if="wfBatchResults.length">
          <div class="card card-table">
            <div class="card-title">Batch Results (sorted by OOS IC ↓)</div>
            <table class="af stat-table">
              <thead>
                <tr>
                  <th>Factor</th>
                  <th>Splits</th>
                  <th>IS IC</th>
                  <th>OOS IC</th>
                  <th>OOS IR</th>
                  <th>Degradation</th>
                  <th>Consistency</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="r in sortedBatchResults" :key="r.factor_name">
                  <td class="mono">{{ r.factor_name }}</td>
                  <td>{{ r.n_splits }}</td>
                  <td class="mono" :class="r.mean_is_ic > 0.02 ? 'positive' : ''">{{ fmtPct(r.mean_is_ic) }}</td>
                  <td class="mono" :class="r.mean_oos_ic > 0.02 ? 'positive' : r.mean_oos_ic < -0.02 ? 'negative' : ''">{{ fmtPct(r.mean_oos_ic) }}</td>
                  <td class="mono">{{ fmtNum(r.mean_oos_ir) }}</td>
                  <td class="mono" :class="r.mean_degradation < 0.3 ? 'positive' : r.mean_degradation > 0.7 ? 'negative' : ''">{{ fmtPct(r.mean_degradation) }}</td>
                  <td class="mono" :class="r.oos_consistency > 0.6 ? 'positive' : 'negative'">{{ fmtPct(r.oos_consistency) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </template>

      <!-- Single Factor Mode -->
      <template v-else>
      <!-- Config -->
      <div class="card" style="margin-bottom: 12px;">
        <div class="card-header">
          <span class="card-title">Walk-Forward Configuration</span>
          <button class="btn btn-xs" :disabled="wfLoading || !factorName" @click="runWalkForward">
            {{ wfLoading ? 'Running...' : 'Recompute' }}
          </button>
        </div>
        <div class="config-grid">
          <div class="config-item">
            <label>Scheme</label>
            <select v-model="wfConfig.scheme">
              <option value="expanding">Expanding Window</option>
              <option value="rolling">Rolling Window</option>
              <option value="purged_kfold">Purged K-Fold</option>
            </select>
          </div>
          <div class="config-item">
            <label>Train (months)</label>
            <input v-model.number="wfConfig.train_months" type="number" min="3" max="60" />
          </div>
          <div class="config-item">
            <label>Test (months)</label>
            <input v-model.number="wfConfig.test_months" type="number" min="1" max="24" />
          </div>
          <div class="config-item">
            <label>Embargo (days)</label>
            <input v-model.number="wfConfig.embargo_days" type="number" min="0" max="20" />
          </div>
        </div>
      </div>

      <!-- Results -->
      <template v-if="wfResult">
        <div class="metrics-grid">
          <div class="metric-card">
            <span class="metric-label">IS IC Mean</span>
            <span class="metric-value" :class="wfResult.mean_is_ic > 0.02 ? 'positive' : ''">{{ fmtPct(wfResult.mean_is_ic) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">OOS IC Mean</span>
            <span class="metric-value" :class="wfResult.mean_oos_ic > 0.02 ? 'positive' : ''">{{ fmtPct(wfResult.mean_oos_ic) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">OOS IR</span>
            <span class="metric-value">{{ fmtNum(wfResult.mean_oos_ir) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">IC Degradation</span>
            <span class="metric-value" :class="wfResult.mean_degradation < 0.3 ? 'positive' : wfResult.mean_degradation > 0.7 ? 'negative' : ''">{{ fmtPct(wfResult.mean_degradation) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">OOS Hit Rate</span>
            <span class="metric-value">{{ fmtPct(wfResult.mean_oos_hit_rate) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">OOS Consistency</span>
            <span class="metric-value" :class="wfResult.oos_consistency > 0.6 ? 'positive' : 'negative'">{{ fmtPct(wfResult.oos_consistency) }}</span>
          </div>
        </div>

        <div class="card" style="margin-top: 12px;">
          <div id="wf-chart" class="chart"></div>
        </div>

        <!-- Split details -->
        <div class="card card-table" style="margin-top: 12px;">
          <div class="card-title">Per-Split Details</div>
          <table class="af stat-table" v-if="wfResult.splits">
            <thead>
              <tr>
                <th>Split</th>
                <th>Train Period</th>
                <th>Test Period</th>
                <th>IS IC</th>
                <th>OOS IC</th>
                <th>OOS IR</th>
                <th>OOS Hit Rate</th>
                <th>Degradation</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="s in wfResult.splits" :key="s.split_idx">
                <td class="mono">{{ s.split_idx + 1 }}</td>
                <td class="mono text-xs">{{ s.train_start?.slice(5, 10) }} → {{ s.train_end?.slice(5, 10) }}</td>
                <td class="mono text-xs">{{ s.test_start?.slice(5, 10) }} → {{ s.test_end?.slice(5, 10) }}</td>
                <td class="mono" :class="s.is_ic > 0.02 ? 'positive' : ''">{{ fmtPct(s.is_ic) }}</td>
                <td class="mono" :class="s.oos_ic > 0.02 ? 'positive' : s.oos_ic < -0.02 ? 'negative' : ''">{{ fmtPct(s.oos_ic) }}</td>
                <td class="mono">{{ fmtNum(s.oos_ir) }}</td>
                <td class="mono">{{ fmtPct(s.oos_hit_rate) }}</td>
                <td class="mono" :class="s.degradation < 0.3 ? 'positive' : s.degradation > 0.7 ? 'negative' : ''">{{ fmtPct(s.degradation) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>

      <div v-else-if="wfLoading" class="placeholder"><div class="spinner"></div><p>Running walk-forward validation...</p></div>
      <div v-else class="placeholder">
        <p>Select a factor and configure the validation scheme, then click <strong>Run Analysis</strong>.</p>
      </div>
      </template>
    </div>

    <!-- ═══ Tab 3: Risk Metrics ═══ -->
    <div v-if="activeTab === 'risk'">
      <div class="card" style="margin-bottom: 12px;">
        <div class="card-header">
          <span class="card-title">Risk Configuration</span>
          <button class="btn btn-xs" :disabled="riskLoading || !factorName" @click="runRiskAnalysis">
            {{ riskLoading ? 'Analyzing...' : 'Recompute' }}
          </button>
        </div>
        <div class="config-grid">
          <div class="config-item">
            <label>Max Drawdown</label>
            <input v-model.number="riskConfig.max_drawdown_pct" type="number" step="0.01" min="0" max="1" />
            <span class="config-hint">{{ (riskConfig.max_drawdown_pct * 100).toFixed(0) }}% stop-loss</span>
          </div>
          <div class="config-item">
            <label>Max Single Weight</label>
            <input v-model.number="riskConfig.max_single_weight" type="number" step="0.01" min="0" max="1" />
            <span class="config-hint">{{ (riskConfig.max_single_weight * 100).toFixed(0) }}%</span>
          </div>
          <div class="config-item">
            <label>VaR Confidence</label>
            <input v-model.number="riskConfig.var_confidence" type="number" step="0.01" min="0.9" max="0.99" />
            <span class="config-hint">{{ (riskConfig.var_confidence * 100).toFixed(0) }}%</span>
          </div>
        </div>
      </div>

      <template v-if="riskResult">
        <!-- Stop-loss alert -->
        <div v-if="riskResult.stop_loss?.triggered" class="stop-loss-alert">
          ⚠️ <strong>Stop-Loss Triggered!</strong>
          Max drawdown reached {{ fmtPct(riskResult.stop_loss.max_drawdown) }}
          on {{ riskResult.stop_loss.trigger_date }} (threshold: {{ fmtPct(riskResult.stop_loss.threshold) }}).
          This strategy would have been liquidated.
        </div>

        <div class="metrics-grid">
          <div class="metric-card">
            <span class="metric-label">Max Drawdown</span>
            <span class="metric-value neg">{{ fmtPct(riskResult.metrics?.max_drawdown) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Current DD</span>
            <span class="metric-value" :class="riskResult.metrics?.current_drawdown < -0.05 ? 'negative' : ''">{{ fmtPct(riskResult.metrics?.current_drawdown) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">VaR 95%</span>
            <span class="metric-value neg">{{ fmtPct(riskResult.metrics?.var_95) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">CVaR 95%</span>
            <span class="metric-value neg">{{ fmtPct(riskResult.metrics?.cvar_95) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Calmar Ratio</span>
            <span class="metric-value" :class="(riskResult.metrics?.calmar_ratio || 0) > 1 ? 'positive' : ''">{{ fmtNum(riskResult.metrics?.calmar_ratio) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Sortino Ratio</span>
            <span class="metric-value">{{ fmtNum(riskResult.metrics?.sortino_ratio) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Omega Ratio</span>
            <span class="metric-value">{{ fmtNum(riskResult.metrics?.omega_ratio) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Skewness</span>
            <span class="metric-value">{{ fmtNum(riskResult.metrics?.skewness, 3) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Worst Day</span>
            <span class="metric-value neg">{{ fmtPct(riskResult.metrics?.worst_day) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Worst 5-Day</span>
            <span class="metric-value neg">{{ fmtPct(riskResult.metrics?.worst_5day) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Max DD Duration</span>
            <span class="metric-value">{{ riskResult.metrics?.max_drawdown_duration ?? 0 }} days</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Excess Kurtosis</span>
            <span class="metric-value">{{ fmtNum(riskResult.metrics?.excess_kurtosis, 3) }}</span>
          </div>
        </div>
      </template>

      <div v-else-if="riskLoading" class="placeholder"><div class="spinner"></div><p>Analyzing risk metrics...</p></div>
      <div v-else class="placeholder">
        <p>Select a factor and click <strong>Run Analysis</strong> to see risk metrics.</p>
      </div>
    </div>

    <!-- ═══ Tab 4: Multiple Testing Correction ═══ -->
    <div v-if="activeTab === 'multipletesting'">
      <div class="card" style="margin-bottom: 12px;">
        <div class="card-header">
          <span class="card-title">Multiple Testing Correction</span>
          <button class="btn btn-xs" :disabled="mtLoading || !factorName" @click="runMultipleTesting">
            {{ mtLoading ? 'Testing...' : 'Recompute' }}
          </button>
        </div>
        <div class="config-grid">
          <div class="config-item">
            <label>Significance Level (α)</label>
            <input v-model.number="mtAlpha" type="number" step="0.01" min="0.001" max="0.1" />
          </div>
        </div>
      </div>

      <template v-if="mtResult">
        <div v-if="mtResult.raw_p_value != null">
          <div class="metrics-grid">
            <div class="metric-card">
              <span class="metric-label">IC Mean</span>
              <span class="metric-value">{{ fmtPct(mtResult.ic_mean) }}</span>
            </div>
            <div class="metric-card">
              <span class="metric-label">Raw p-value</span>
              <span class="metric-value" :class="mtResult.raw_p_value < mtAlpha ? 'positive' : 'negative'">{{ mtResult.raw_p_value?.toFixed(6) ?? '—' }}</span>
            </div>
            <div class="metric-card">
              <span class="metric-label">n Factors Tested</span>
              <span class="metric-value">{{ mtResult.n_factors_tested ?? mtResult.n_factors_tested ?? '—' }}</span>
            </div>
          </div>

          <div class="grid grid-2" style="margin-top: 12px;">
            <div class="card">
              <div class="card-title">Bonferroni Correction</div>
              <table class="af stat-table">
                <tbody>
                  <tr><td class="label">Adjusted p-value</td><td class="mono">{{ mtResult.bonferroni?.adjusted_p?.toFixed(6) ?? '—' }}</td></tr>
                  <tr><td class="label">Significant?</td><td><span class="status-badge" :class="mtResult.bonferroni?.significant ? 'status-pass' : 'status-fail'">{{ mtResult.bonferroni?.significant ? '✅ Yes' : '❌ No' }}</span></td></tr>
                  <tr><td class="label">Total significant</td><td class="mono">{{ mtResult.bonferroni?.n_significant ?? 0 }} / {{ mtResult.n_factors_tested ?? '—' }}</td></tr>
                </tbody>
              </table>
            </div>
            <div class="card">
              <div class="card-title">FDR (Benjamini-Hochberg)</div>
              <table class="af stat-table">
                <tbody>
                  <tr><td class="label">q-value</td><td class="mono">{{ mtResult.fdr_bh?.q_value?.toFixed(6) ?? '—' }}</td></tr>
                  <tr><td class="label">Significant?</td><td><span class="status-badge" :class="mtResult.fdr_bh?.significant ? 'status-pass' : 'status-fail'">{{ mtResult.fdr_bh?.significant ? '✅ Yes' : '❌ No' }}</span></td></tr>
                  <tr><td class="label">Total significant</td><td class="mono">{{ mtResult.fdr_bh?.n_significant ?? 0 }} / {{ mtResult.n_factors_tested ?? '—' }}</td></tr>
                </tbody>
              </table>
            </div>
          </div>

          <!-- All factors p-values -->
          <div class="card card-table" style="margin-top: 12px;" v-if="mtResult.all_factor_p_values">
            <div class="card-title">All Factor p-Values</div>
            <table class="af stat-table">
              <thead><tr><th>Factor</th><th>Raw p-value</th><th>Significant</th></tr></thead>
              <tbody>
                <tr v-for="[name, pVal] in Object.entries(mtResult.all_factor_p_values).sort((a, b) => (a[1] as number) - (b[1] as number))" :key="name">
                  <td class="mono">{{ name }}</td>
                  <td class="mono" :class="(pVal as number) < mtAlpha ? 'positive' : ''">{{ (pVal as number).toFixed(6) }}</td>
                  <td><span class="status-badge" :class="(pVal as number) < mtAlpha ? 'status-pass' : 'status-fail'">{{ (pVal as number) < mtAlpha ? '✅' : '❌' }}</span></td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div v-else class="placeholder">
          <p>Insufficient data for significance test. Run factor analysis first to generate IC time series.</p>
        </div>
      </template>

      <div v-else-if="mtLoading" class="placeholder"><div class="spinner"></div><p>Running significance test...</p></div>
      <div v-else class="placeholder">
        <p>Select a factor and click <strong>Run Analysis</strong> to test statistical significance.</p>
      </div>
    </div>

    <!-- ═══ Tab 5: Benchmark Comparison ═══ -->
    <div v-if="activeTab === 'benchmark'">
      <div class="card" style="margin-bottom: 12px;">
        <div class="card-header">
          <span class="card-title">Benchmark Configuration</span>
          <button class="btn btn-xs" :disabled="benchLoading || !factorName" @click="runBenchmark">
            {{ benchLoading ? 'Loading...' : 'Compare' }}
          </button>
        </div>
        <div class="config-grid">
          <div class="config-item">
            <label>Benchmark</label>
            <select v-model="benchConfig.benchmark">
              <option v-for="b in benchmarks" :key="b.code" :value="b.code">{{ b.name }} ({{ b.code }})</option>
            </select>
          </div>
          <div class="config-item">
            <label>Start Date</label>
            <input v-model="benchConfig.start_date" type="date" />
          </div>
          <div class="config-item">
            <label>End Date</label>
            <input v-model="benchConfig.end_date" type="date" />
          </div>
        </div>
      </div>

      <template v-if="benchResult">
        <div class="metrics-grid">
          <div class="metric-card">
            <span class="metric-label">Factor Annual</span>
            <span class="metric-value">{{ fmtPct(benchResult.factor_annual_return) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Benchmark Annual</span>
            <span class="metric-value">{{ fmtPct(benchResult.benchmark_annual_return) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Alpha</span>
            <span class="metric-value" :class="benchResult.alpha > 0 ? 'positive' : 'negative'">{{ fmtPct(benchResult.alpha) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Factor Sharpe</span>
            <span class="metric-value">{{ fmtNum(benchResult.factor_sharpe) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Benchmark Sharpe</span>
            <span class="metric-value">{{ fmtNum(benchResult.benchmark_sharpe) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Info Ratio</span>
            <span class="metric-value" :class="benchResult.info_ratio > 0 ? 'positive' : 'negative'">{{ fmtNum(benchResult.info_ratio) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Tracking Error</span>
            <span class="metric-value">{{ fmtPct(benchResult.tracking_error) }}</span>
          </div>
          <div class="metric-card">
            <span class="metric-label">Win Rate vs Bench</span>
            <span class="metric-value">{{ fmtPct(benchResult.win_rate_vs_bench) }}</span>
          </div>
        </div>

        <div class="card" style="margin-top: 12px;">
          <div id="bench-chart" class="chart"></div>
        </div>
      </template>

      <div v-else-if="benchLoading" class="placeholder"><div class="spinner"></div><p>Loading benchmark data...</p></div>
      <div v-else class="placeholder">
        <p>Select a factor and click <strong>Compare</strong> to see performance vs benchmark.</p>
        <p class="hint">Supports CSI 300 (000300), CSI 500 (000905), CSI 1000 (000852).</p>
      </div>
    </div>
    </template>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }
.header-actions { display: flex; gap: 8px; }

.controls { display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap; align-items: center; }
.factor-select { flex: 1; min-width: 200px; }
.af-input { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); font-size: 12px; box-sizing: border-box; }
.af-select { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); font-size: 12px; }

/* Tabs */
.tabs { display: flex; gap: 4px; margin-bottom: 16px; border-bottom: 1px solid var(--border); }
.tab { padding: 8px 16px; border: none; background: none; color: var(--text2); cursor: pointer; font-size: 12px; border-bottom: 2px solid transparent; }
.tab:hover { color: var(--text); }
.tab.active { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; }

/* Config */
.config-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
@media (max-width: 800px) { .config-grid { grid-template-columns: repeat(2, 1fr); } }
.config-item { display: flex; flex-direction: column; gap: 2px; }
.config-item label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.config-item input, .config-item select { padding: 4px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 12px; }
.config-hint { font-size: 9px; color: var(--text2); font-family: var(--mono); }

/* Walk-Forward Batch Mode */
.wf-mode-toggle { display: flex; gap: 4px; margin-bottom: 12px; }
.mode-btn { padding: 4px 12px; border: 1px solid var(--border); background: none; color: var(--text2); cursor: pointer; font-size: 11px; border-radius: 4px; }
.mode-btn.active { border-color: var(--primary); color: var(--primary); background: rgba(64,158,255,0.08); }

.factor-checkbox-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 4px; max-height: 200px; overflow-y: auto; }
.factor-checkbox { display: flex; align-items: center; gap: 6px; padding: 4px 8px; font-size: 11px; border-radius: 4px; cursor: pointer; background: var(--bg); }
.factor-checkbox.selected { background: var(--selected-bg); border-left: 2px solid var(--primary); }
.factor-checkbox input { margin: 0; }
.factor-checkbox .factor-name { font-family: var(--mono); flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.factor-checkbox .factor-ic { font-family: var(--mono); font-size: 10px; color: var(--text2); }

/* Progress */
.progress-bar-compact { height: 20px; background: var(--bg); border-radius: 4px; position: relative; overflow: hidden; }
.progress-fill { height: 100%; background: var(--primary); transition: width 0.3s; }
.progress-pct { position: absolute; right: 8px; top: 50%; transform: translateY(-50%); font-size: 10px; font-family: var(--mono); color: var(--text2); }

/* Cards */
.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-title { font-size: 10px; text-transform: uppercase; color: var(--text2); font-weight: 600; margin-bottom: 10px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-table { padding: 10px; }
.chart { height: 260px; width: 100%; }

/* Metrics */
.metrics-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 12px; }
@media (max-width: 1000px) { .metrics-grid { grid-template-columns: repeat(2, 1fr); } }
.metric-card { text-align: center; padding: 12px 8px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.metric-label { font-size: 10px; color: var(--text2); text-transform: uppercase; display: block; margin-bottom: 4px; }
.metric-value { font-size: 18px; font-weight: 700; display: block; }

/* Tables */
.stat-table { width: 100%; border-collapse: collapse; font-size: 11px; }
.stat-table th { text-align: left; padding: 4px 8px; color: var(--text2); font-weight: 600; font-size: 10px; border-bottom: 1px solid var(--border); }
.stat-table td { padding: 3px 8px; border-bottom: 1px solid var(--border); }
.stat-table td.label { color: var(--text2); font-size: 11px; width: 130px; }
.text-xs { font-size: 9px; }

/* Grid */
.grid { display: grid; gap: 12px; margin-bottom: 12px; }
.grid-2 { grid-template-columns: repeat(2, 1fr); }
@media (max-width: 800px) { .grid-2 { grid-template-columns: 1fr; } }

/* Colors */
.positive { color: #059669; }
.negative { color: #dc2626; }

/* Status */
.status-badge { font-size: 10px; padding: 2px 8px; border-radius: 4px; }
.status-pass { background: #dcfce7; color: #15803d; }
.status-fail { background: #fee2e2; color: #991b1b; }

/* Stop-loss alert */
.stop-loss-alert {
  background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px;
  padding: 12px 16px; margin-bottom: 12px; font-size: 13px; color: #991b1b;
}

/* Portfolio banner */
.portfolio-banner {
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 14px 16px; margin-bottom: 12px; display: flex; align-items: center; justify-content: space-between;
}
.portfolio-info { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.portfolio-info h3 { margin: 0; font-size: 15px; }
.portfolio-label { font-size: 12px; color: var(--text2); }
.portfolio-factors { font-size: 11px; color: var(--text2); font-family: var(--mono); }
.portfolio-actions { display: flex; gap: 8px; }
.next-actions { display: flex; gap: 8px; flex-wrap: wrap; }

.error-banner { background: #fef2f2; color: #dc2626; padding: 10px 14px; border-radius: 8px; margin-bottom: 16px; font-size: 13px; }
.placeholder { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

/* Buttons */
.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: var(--primary); }
.btn-success { background: var(--green, #059669); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; }
</style>
