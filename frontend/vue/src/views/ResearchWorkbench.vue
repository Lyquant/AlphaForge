<script setup lang="ts">
/**
 * Research Workbench — unified factor research workspace.
 * Three-panel layout:
 *   Left:   Factor list with search, filter, multi-select
 *   Center: Analysis area with tabbed charts (IC / Group Returns / Decay / Correlation / Fama-MacBeth)
 *   Right:  Action panel (add to comparison, combination, backtest, monitor, export)
 */
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { factorsApi, advancedAnalysisApi } from '@/services/factors'
import * as echarts from 'echarts'

const router = useRouter()

// ── Factor List Panel ─────────────────────────────────────────────

interface FactorItem {
  factor_name: string
  category: string
  description: string
  status: string
  source: string
  factor_type: string
  ic_mean: number | null
  ic_ir: number | null
  ic_positive_ratio: number | null
  symbol_count: number | null
  date_count: number | null
  computed_at: string | null
}

const factors = ref<FactorItem[]>([])
const loading = ref(false)
const searchQuery = ref('')
const categoryFilter = ref<string[]>([])
const selectedFactors = ref<Set<string>>(new Set())
const factorTypeFilter = ref<'all' | 'time_series' | 'cross_sectional'>('all')
const stockPool = ref('')

const categories = computed(() => {
  const cats = new Set(factors.value.map(f => f.category))
  return Array.from(cats).sort()
})

const filteredFactors = computed(() => {
  let list = factors.value
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    list = list.filter(f =>
      f.factor_name.toLowerCase().includes(q) || f.category.toLowerCase().includes(q)
    )
  }
  if (categoryFilter.value.length > 0) {
    list = list.filter(f => categoryFilter.value.includes(f.category))
  }
  if (factorTypeFilter.value !== 'all') {
    list = list.filter(f => f.factor_type === factorTypeFilter.value)
  }
  // Sort by |IC| desc
  return list.slice(0, 100)
})

const pools = ref<any[]>([])

async function loadFactors() {
  loading.value = true
  try {
    const resp = await factorsApi.listFactorsWithIC(stockPool.value || undefined) as any
    factors.value = (resp.factors || [])
      .filter((f: any) => f.status !== 'deleted' && f.ic_mean != null)
      .slice(0, 500)
  } catch (e) { console.error('Failed to load factors:', e) }
  finally { loading.value = false }
}

async function loadPools() {
  try {
    const resp = await factorsApi.listStockPools() as any
    pools.value = resp.pools || []
  } catch { /* ignored */ }
}

function toggleSelect(name: string) {
  const s = selectedFactors.value
  if (s.has(name)) s.delete(name); else s.add(name)
  selectedFactors.value = new Set(s)
}

function selectAll() {
  filteredFactors.value.forEach(f => selectedFactors.value.add(f.factor_name))
  selectedFactors.value = new Set(selectedFactors.value)
}

function clearSelection() {
  selectedFactors.value = new Set()
}

// ── Analysis Panel ────────────────────────────────────────────────

const activeTab = ref('ic')
const analysisResult = ref<any>(null)
const analysisLoading = ref(false)
const neutralization = ref<'none' | 'market_cap' | 'industry'>('none')

const tabs = [
  { key: 'ic', label: 'IC Analysis', icon: '📊' },
  { key: 'group', label: 'Group Returns', icon: '📈' },
  { key: 'decay', label: 'Decay', icon: '⏳' },
  { key: 'correlation', label: 'Correlation', icon: '🔗' },
  { key: 'fama-macbeth', label: 'Fama-MacBeth', icon: '📐' },
  { key: 'rolling', label: 'Rolling IC', icon: '🔄' },
  { key: 'attribution', label: 'Attribution', icon: '🎯' },
  { key: 'regime', label: 'Market Regime', icon: '🌤️' },
  { key: 'stress', label: 'Stress Test', icon: '💥' },
]

async function analyzeFactor(name: string) {
  if (!name) return
  analysisLoading.value = true
  analysisResult.value = null
  try {
    const resp = await factorsApi.analysis(name, stockPool.value || undefined) as any
    analysisResult.value = resp
    await nextTick()
    renderAnalysisChart()
  } catch (e: any) {
    console.error('Analysis failed:', e)
  } finally {
    analysisLoading.value = false
  }
}

// ── Charts ──────────────────────────────────────────────────────────

let chart: echarts.ECharts | null = null

function renderAnalysisChart() {
  const el = document.getElementById('workbench-chart')
  if (!el || !analysisResult.value) return
  chart?.dispose()
  chart = echarts.init(el)

  const r = analysisResult.value

  if (activeTab.value === 'ic') {
    renderICChart(chart, r)
  } else if (activeTab.value === 'group') {
    renderGroupChart(chart, r)
  } else if (activeTab.value === 'decay') {
    renderDecayChart(chart, r)
  } else if (activeTab.value === 'correlation') {
    renderCorrelationChart(chart, r)
  }
}

async function loadRegimeData() {
  const selected = Array.from(selectedFactors.value)
  if (selected.length !== 1) return
  analysisLoading.value = true
  try {
    const resp = await advancedAnalysisApi.regimeAnalysis(selected[0], { stock_pool: stockPool.value }) as any
    analysisResult.value = resp
    await nextTick()
    renderRegimeChart()
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Failed to load')
  } finally {
    analysisLoading.value = false
  }
}

function renderRegimeChart() {
  const el = document.getElementById('workbench-chart')
  if (!el || !analysisResult.value) return
  chart?.dispose()
  chart = echarts.init(el)

  const r = analysisResult.value
  const regimes = ['bull', 'bear', 'neutral']
  const labels = ['Bull', 'Bear', 'Neutral']
  const icMeans = regimes.map(reg => r[reg]?.ic_mean || 0)
  const icIRs = regimes.map(reg => r[reg]?.ic_ir || 0)

  chart.setOption({
    title: { text: 'IC by Market Regime', textStyle: { fontSize: 13 } },
    tooltip: { trigger: 'axis' },
    grid: { top: 40, right: 16, bottom: 30, left: 50 },
    xAxis: { type: 'category', data: labels },
    yAxis: { type: 'value', axisLabel: { formatter: (v: number) => v.toFixed(3) } },
    series: [
      { name: 'IC', type: 'bar', data: icMeans, itemStyle: { color: (p: any) => p.value > 0 ? '#059669' : '#dc2626' } },
      { name: 'IR', type: 'line', data: icIRs, itemStyle: { color: '#f59e0b' }, lineStyle: { width: 3 } },
    ],
  })
}

async function loadStressData() {
  const selected = Array.from(selectedFactors.value)
  if (selected.length !== 1) return
  analysisLoading.value = true
  try {
    const resp = await advancedAnalysisApi.stressTest({ factor_name: selected[0], stock_pool: stockPool.value }) as any
    analysisResult.value = resp
    await nextTick()
    renderStressChart()
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Failed to load')
  } finally {
    analysisLoading.value = false
  }
}

function renderStressChart() {
  const el = document.getElementById('workbench-chart')
  if (!el || !analysisResult.value?.scenarios) return
  chart?.dispose()
  chart = echarts.init(el)

  const scenarios = analysisResult.value.scenarios
  const names = Object.keys(scenarios)
  const descs = names.map(n => scenarios[n].description)
  const icVals = names.map(n => scenarios[n].ic_mean ?? 0)

  chart.setOption({
    title: { text: 'Stress Test Results', textStyle: { fontSize: 13 } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => {
      const i = arr[0]?.dataIndex
      return `${descs[i]}<br/>Days: ${scenarios[names[i]]?.n_dates}<br/>IC: ${icVals[i]?.toFixed(4)}`
    }},
    grid: { top: 40, right: 16, bottom: 30, left: 100 },
    xAxis: { type: 'value', axisLabel: { formatter: (v: number) => v.toFixed(3) } },
    yAxis: { type: 'category', data: names, axisLabel: { fontSize: 10 } },
    series: [{
      type: 'bar', data: icVals,
      itemStyle: { color: (p: any) => p.value > 0 ? '#059669' : '#dc2626' },
    }],
  })
}

function renderICChart(chart: echarts.ECharts, r: any) {
  const icData = r.ic_series || []
  chart.setOption({
    title: { text: `IC Time Series — ${r.factor_name || ''}`, textStyle: { fontSize: 13 } },
    tooltip: { trigger: 'axis' },
    grid: { top: 40, right: 16, bottom: 30, left: 50 },
    xAxis: { type: 'category', data: icData.map((d: any) => d.date?.slice(5, 10) || ''), axisLabel: { fontSize: 10, rotate: 45 } },
    yAxis: { type: 'value', scale: true, axisLabel: { fontSize: 10, formatter: (v: number) => v.toFixed(3) } },
    visualMap: { show: false, pieces: [{ gt: 0, color: '#059669' }, { lt: 0, color: '#dc2626' }] },
    series: [{
      type: 'bar', data: icData.map((d: any) => +d.ic.toFixed(4)),
      barMaxWidth: 8,
    }],
    graphic: [{
      type: 'text', left: 52, top: 8, style: { text: `IC=${r.ic_stats?.ic_mean?.toFixed(4) || ''}  IR=${r.ic_stats?.ic_ir?.toFixed(2) || ''}`, fill: '#888', font: '11px sans-serif' }
    }]
  })
}

function renderGroupChart(chart: echarts.ECharts, r: any) {
  const gs = r.group_summary || []
  chart.setOption({
    title: { text: 'Group Returns', textStyle: { fontSize: 13 } },
    tooltip: { trigger: 'axis' },
    grid: { top: 40, right: 16, bottom: 30, left: 50 },
    xAxis: { type: 'category', data: gs.map((g: any) => g.group) },
    yAxis: { type: 'value', axisLabel: { formatter: (v: number) => (v * 100).toFixed(2) + '%' } },
    series: [{
      type: 'bar', data: gs.map((g: any) => +(g.mean_return || 0).toFixed(6)),
      itemStyle: { color: (p: any) => p.value > 0 ? '#059669' : '#dc2626' },
      label: { show: true, position: 'top', formatter: (p: any) => (p.value * 100).toFixed(2) + '%' },
    }],
  })
}

function renderDecayChart(chart: echarts.ECharts, r: any) {
  const decay = r.decay || []
  chart.setOption({
    title: { text: 'IC Decay', textStyle: { fontSize: 13 } },
    tooltip: { trigger: 'axis' },
    grid: { top: 40, right: 16, bottom: 30, left: 50 },
    xAxis: { type: 'category', data: decay.map((d: any) => `lag ${d.lag}`) },
    yAxis: { type: 'value', scale: true },
    series: [{
      type: 'line', data: decay.map((d: any) => +d.ic.toFixed(4)),
      smooth: true, areaStyle: { opacity: 0.2 },
      itemStyle: { color: '#3b82f6' },
    }],
  })
}

function renderCorrelationChart(chart: echarts.ECharts, r: any) {
  const peers = r.peer_correlation || []
  const labels = peers.map((p: any) => p.factor)
  const values = peers.map((p: any) => +p.correlation.toFixed(3))
  chart.setOption({
    title: { text: 'Top Factor Correlations', textStyle: { fontSize: 13 } },
    tooltip: { trigger: 'axis' },
    grid: { top: 40, right: 16, bottom: 30, left: 100 },
    xAxis: { type: 'value', min: -1, max: 1 },
    yAxis: { type: 'category', data: labels, axisLabel: { fontSize: 10 } },
    series: [{
      type: 'bar', data: values,
      itemStyle: { color: (p: any) => p.value > 0 ? 'rgba(5,150,105,0.7)' : 'rgba(220,38,38,0.7)' },
      barMaxWidth: 20,
    }],
  })
}

// ── Action Panel ────────────────────────────────────────────────────

async function batchAnalyze() {
  if (selectedFactors.value.size < 2 || selectedFactors.value.size > 10) {
    alert('Please select 2-10 factors for batch analysis')
    return
  }
  const names = Array.from(selectedFactors.value)
  analysisLoading.value = true
  analysisResult.value = null
  try {
    const resp = await factorsApi.batchAnalyze({ factors: names, stock_pool: stockPool.value }) as any
    analysisResult.value = resp
    await nextTick()
    renderAnalysisChart()
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Batch analysis failed')
  } finally {
    analysisLoading.value = false
  }
}

function addToComparison() {
  if (selectedFactors.value.size < 2) {
    alert('Please select at least 2 factors for comparison')
    return
  }
  const names = Array.from(selectedFactors.value)
  router.push({ path: '/factor-comparison', query: { factors: names.join(',') } })
}

function addToCombination() {
  if (selectedFactors.value.size < 2) {
    alert('Please select at least 2 factors')
    return
  }
  const names = Array.from(selectedFactors.value)
  router.push({ path: '/factor-combination', query: { factors: names.join(',') } })
}

function runBacktest() {
  if (selectedFactors.value.size === 0) return
  if (selectedFactors.value.size === 1) {
    const name = Array.from(selectedFactors.value)[0]
    router.push(`/factor/${encodeURIComponent(name)}/backtest`)
  } else {
    const names = Array.from(selectedFactors.value)
    router.push({ path: '/factor-group-backtest', query: { factors: names.join(',') } })
  }
}

async function runOptimizer(method: string = 'mvo') {
  const selected = Array.from(selectedFactors.value)
  if (selected.length < 2) {
    alert('Please select at least 2 factors')
    return
  }
  try {
    const resp = await advancedAnalysisApi.optimizeWeights({
      factors: selected,
      stock_pool: stockPool.value,
      method,
      risk_aversion: 3.0,
      max_weight: 0.5,
    }) as any
    alert(`Weight Optimization Result (${method}):\n` +
      Object.entries(resp.weights || {}).map(([f, w]) => `  ${f}: ${(w as number * 100).toFixed(1)}%`).join('\n') +
      `\n\nSharpe: ${resp.portfolio_metrics?.sharpe_ratio}`)
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Optimization failed')
  }
}

function addFavorite(name: string) {
  // Add single selected factor to favorites
  if (!name) {
    if (selectedFactors.value.size === 1) {
      name = Array.from(selectedFactors.value)[0]
    } else return
  }
  fetch(`/api/factor/favorites/${encodeURIComponent(name)}`, { method: 'POST', credentials: 'include' })
    .then(() => alert(`Added ${name} to favorites`))
    .catch(() => alert('Failed'))
}

// ── Keyboard shortcuts ─────────────────────────────────────────────

function handleKeydown(e: KeyboardEvent) {
  if (e.key === '/' && !['INPUT', 'TEXTAREA'].includes((e.target as HTMLElement).tagName)) {
    e.preventDefault()
    document.getElementById('factor-search')?.focus()
  }
  if (e.key === 'Enter' && activeTab.value && analysisResult.value) {
    // Re-render on Enter
    renderAnalysisChart()
  }
}

function handleResize() {
  chart?.resize()
}

onMounted(() => {
  loadFactors()
  loadPools()
  window.addEventListener('keydown', handleKeydown)
  window.addEventListener('resize', handleResize)
})

onUnmounted(() => {
  chart?.dispose()
  chart = null
  window.removeEventListener('keydown', handleKeydown)
  window.removeEventListener('resize', handleResize)
})

function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function icClass(v: number | null) { if (v == null) return ''; return v > 0.03 ? 'pos' : v < -0.03 ? 'neg' : '' }
</script>

<template>
  <div class="research-workbench">
    <!-- Header -->
    <div class="wb-header">
      <h2 class="wb-title">🔬 Factor Research Workbench</h2>
      <div class="wb-controls">
        <select v-model="stockPool" @change="loadFactors()" class="wb-select">
          <option value="">All Stocks</option>
          <option v-for="p in pools" :key="p.id" :value="p.id">{{ p.name }}</option>
        </select>
        <select v-model="factorTypeFilter" @change="loadFactors()" class="wb-select">
          <option value="all">All Types</option>
          <option value="time_series">Time-Series</option>
          <option value="cross_sectional">Cross-Sectional</option>
        </select>
      </div>
    </div>

    <!-- Three-panel layout -->
    <div class="wb-body">
      <!-- Left: Factor List -->
      <div class="wb-panel wb-panel-left">
        <div class="panel-header">
          <input id="factor-search" v-model="searchQuery" placeholder="Search factors... (/)" class="wb-search" />
          <div class="wb-category-filters">
            <span v-for="cat in categories" :key="cat"
                  class="cat-chip" :class="{ active: categoryFilter.includes(cat) }"
                  @click="toggleCategory(cat)">
              {{ cat }}
            </span>
          </div>
          <div class="wb-selection">
            <span>Selected: {{ selectedFactors.size }}</span>
            <button @click="selectAll" class="wb-btn-sm">Select All</button>
            <button @click="clearSelection" class="wb-btn-sm">Clear</button>
          </div>
        </div>
        <div class="wb-factor-list">
          <div v-if="loading" class="wb-loading">Loading factors...</div>
          <div v-for="f in filteredFactors" :key="f.factor_name"
               class="wb-factor-item"
               :class="{ selected: selectedFactors.has(f.factor_name), 'is-pos': (f.ic_mean ?? 0) > 0, 'is-neg': (f.ic_mean ?? 0) < 0 }"
               @click="toggleSelect(f.factor_name)"
               @dblclick="analyzeFactor(f.factor_name)">
            <input type="checkbox" :checked="selectedFactors.has(f.factor_name)" @click.stop="toggleSelect(f.factor_name)" />
            <span class="wb-factor-name" :title="f.factor_name">{{ f.factor_name }}</span>
            <span class="wb-factor-ic" :class="icClass(f.ic_mean)">{{ fmtPct(f.ic_mean) }}</span>
          </div>
        </div>
      </div>

      <!-- Center: Analysis -->
      <div class="wb-panel wb-panel-center">
        <!-- Tabs -->
        <div class="wb-tabs">
          <button v-for="tab in tabs" :key="tab.key"
                  class="wb-tab" :class="{ active: activeTab === tab.key }"
                  @click="activeTab = tab.key; renderAnalysisChart()">
            {{ tab.icon }} {{ tab.label }}
          </button>
        </div>

        <!-- Neutralization toggle -->
        <div class="wb-neutralization">
          <label>Neutralization:</label>
          <button :class="{ active: neutralization === 'none' }" @click="neutralization = 'none'">Raw</button>
          <button :class="{ active: neutralization === 'market_cap' }" @click="neutralization = 'market_cap'">Mkt-Cap Neutral</button>
          <button :class="{ active: neutralization === 'industry' }" @click="neutralization = 'industry'">Industry Neutral</button>
        </div>

        <!-- Chart area -->
        <div class="wb-chart-area">
          <div v-if="analysisLoading" class="wb-chart-loading">Loading analysis...</div>
          <div id="workbench-chart" class="wb-chart"></div>
          <div v-if="!analysisResult && !analysisLoading" class="wb-placeholder">
            <p v-if="activeTab === 'regime' || activeTab === 'stress'">
              Select a single factor, then click below to load
            </p>
            <p v-else>
              Double-click a factor on the left to analyze
            </p>
            <p class="hint" v-if="activeTab === 'regime'">
              <button @click="loadRegimeData()" class="wb-btn-sm" :disabled="selectedFactors.size !== 1">Load Regime Analysis</button>
            </p>
            <p class="hint" v-if="activeTab === 'stress'">
              <button @click="loadStressData()" class="wb-btn-sm" :disabled="selectedFactors.size !== 1">Load Stress Test</button>
            </p>
            <p class="hint" v-else>Or select factors and switch tabs to view</p>
            <p class="hint" style="margin-top:12px;color:#64748b;font-size:11px;">
              Tip: Double-click any factor for quick IC analysis. Select 2+ factors for comparison or combination.
            </p>
          </div>
        </div>

        <!-- Key metrics bar -->
        <div v-if="analysisResult" class="wb-metrics">
          <div class="metric" v-if="analysisResult.ic_stats">
            <span class="metric-label">IC</span>
            <span class="metric-value" :class="icClass(analysisResult.ic_stats.ic_mean)">{{ analysisResult.ic_stats.ic_mean?.toFixed(4) }}</span>
          </div>
          <div class="metric" v-if="analysisResult.ic_stats">
            <span class="metric-label">IR</span>
            <span class="metric-value">{{ analysisResult.ic_stats.ic_ir?.toFixed(2) }}</span>
          </div>
          <div class="metric" v-if="analysisResult.ic_stats">
            <span class="metric-label">IC+%</span>
            <span class="metric-value">{{ fmtPct(analysisResult.ic_stats.ic_positive_ratio) }}</span>
          </div>
          <div class="metric" v-if="analysisResult.ic_stats">
            <span class="metric-label">Monotonicity</span>
            <span class="metric-value">{{ analysisResult.ic_stats.monotonicity?.toFixed(2) }}</span>
          </div>
          <div class="metric" v-if="analysisResult.stats">
            <span class="metric-label">LS Sharpe</span>
            <span class="metric-value">{{ analysisResult.stats.ls_sharpe?.toFixed(2) }}</span>
          </div>
          <div class="metric" v-if="analysisResult.stats">
            <span class="metric-label">Max DD</span>
            <span class="metric-value neg">{{ (analysisResult.stats.max_drawdown * 100)?.toFixed(1) }}%</span>
          </div>
          <div class="metric" v-if="analysisResult.ic_stats">
            <span class="metric-label">Quality</span>
            <span class="metric-value good">{{ analysisResult.ic_stats.quality_score?.toFixed(0) }}</span>
          </div>
        </div>
      </div>

      <!-- Right: Actions -->
      <div class="wb-panel wb-panel-right">
        <div class="panel-header">
          <h3>Actions</h3>
        </div>
        <div class="wb-actions">
          <button class="wb-action-btn" @click="batchAnalyze()" :disabled="selectedFactors.size < 2 || selectedFactors.size > 10">
            📈 Batch Analyze
          </button>
          <button class="wb-action-btn" @click="addToComparison()" :disabled="selectedFactors.size < 2">
            📊 Add to Comparison
          </button>
          <button class="wb-action-btn" @click="addToCombination()" :disabled="selectedFactors.size < 2">
            🔗 Add to Combination
          </button>
          <button class="wb-action-btn" @click="runBacktest()" :disabled="selectedFactors.size === 0">
            ⚙️ Run Backtest
          </button>
          <button class="wb-action-btn" @click="addFavorite(selectedFactors.size === 1 ? Array.from(selectedFactors)[0] : '')" :disabled="selectedFactors.size > 1">
            ⭐ Favorite
          </button>
          <hr />
          <!-- Weight Optimization -->
          <div class="action-section-label">Weight Optimization</div>
          <button class="wb-action-btn wb-action-btn-sm" @click="runOptimizer('mvo')" :disabled="selectedFactors.size < 2">
            📐 MVO
          </button>
          <button class="wb-action-btn wb-action-btn-sm" @click="runOptimizer('risk_parity')" :disabled="selectedFactors.size < 2">
            ⚖️ Risk Parity
          </button>
          <button class="wb-action-btn wb-action-btn-sm" @click="runOptimizer('ic_weight')" :disabled="selectedFactors.size < 2">
            🔢 IC-Weighted
          </button>
          <hr />
          <button class="wb-action-btn" @click="router.push(`/factor/${encodeURIComponent(Array.from(selectedFactors)[0])}`)" :disabled="selectedFactors.size !== 1">
            🔍 Deep Analysis
          </button>
          <button class="wb-action-btn" @click="router.push({ path: '/factor-screening' })">
            🔎 Screening
          </button>
          <button class="wb-action-btn" @click="router.push('/factor-editor')">
            ✏️ Factor Editor
          </button>
          <button class="wb-action-btn" @click="router.push('/factor-mining')">
            ⛏️ Factor Mining
          </button>
          <button class="wb-action-btn" @click="router.push('/factor-dashboard')">
            📋 Dashboard
          </button>
          <button class="wb-action-btn" @click="router.push('/factor-monitoring')">
            📡 Monitoring
          </button>
          <button class="wb-action-btn" @click="router.push('/factor-knowledge-graph')">
            🔗 Knowledge Graph
          </button>
        </div>

        <!-- Quick stats for selected -->
        <div v-if="selectedFactors.size > 0" class="wb-selected-summary">
          <h4>Selected Factors</h4>
          <div v-for="name in Array.from(selectedFactors)" :key="name" class="selected-item">
            <span>{{ name }}</span>
            <button @click="toggleSelect(name)" class="remove-btn">×</button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.research-workbench {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: #0f172a;
  color: #e2e8f0;
}

.wb-header {
  display: flex;
  align-items: center;
  padding: 8px 16px;
  background: #1e293b;
  border-bottom: 1px solid #334155;
}

.wb-title {
  font-size: 16px;
  font-weight: 600;
  margin: 0;
}

.wb-controls {
  margin-left: auto;
  display: flex;
  gap: 8px;
}

.wb-select {
  background: #334155;
  border: 1px solid #475569;
  border-radius: 4px;
  padding: 4px 8px;
  color: #e2e8f0;
  font-size: 12px;
}

.wb-body {
  display: flex;
  flex: 1;
  overflow: hidden;
}

.wb-panel {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.wb-panel-left {
  width: 260px;
  min-width: 220px;
  border-right: 1px solid #334155;
}

.wb-panel-center {
  flex: 1;
  min-width: 400px;
}

.wb-panel-right {
  width: 240px;
  min-width: 200px;
  border-left: 1px solid #334155;
}

.panel-header {
  padding: 8px 12px;
  background: #1e293b;
  border-bottom: 1px solid #334155;
}

.wb-search {
  width: 100%;
  background: #334155;
  border: 1px solid #475569;
  border-radius: 4px;
  padding: 6px 10px;
  color: #e2e8f0;
  font-size: 13px;
  outline: none;
}

.wb-search:focus {
  border-color: #3b82f6;
}

.wb-category-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 6px;
}

.cat-chip {
  font-size: 10px;
  padding: 2px 6px;
  border-radius: 10px;
  background: #334155;
  cursor: pointer;
  user-select: none;
}

.cat-chip.active {
  background: #3b82f6;
}

.wb-selection {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
  font-size: 12px;
  color: #94a3b8;
}

.wb-btn-sm {
  background: #334155;
  border: none;
  border-radius: 3px;
  padding: 2px 8px;
  color: #e2e8f0;
  font-size: 11px;
  cursor: pointer;
}

.wb-btn-sm:hover {
  background: #475569;
}

.wb-factor-list {
  flex: 1;
  overflow-y: auto;
  padding: 4px;
}

.wb-factor-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 12px;
  transition: background 0.1s;
}

.wb-factor-item:hover {
  background: #1e293b;
}

.wb-factor-item.selected {
  background: #1e3a5f;
  outline: 1px solid #3b82f6;
}

.wb-factor-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.wb-factor-ic {
  font-family: monospace;
  font-size: 11px;
  min-width: 52px;
  text-align: right;
}

.wb-factor-ic.pos { color: #059669; }
.wb-factor-ic.neg { color: #dc2626; }

.wb-tabs {
  display: flex;
  gap: 2px;
  padding: 8px 12px;
  background: #1e293b;
  border-bottom: 1px solid #334155;
  overflow-x: auto;
}

.wb-tab {
  background: transparent;
  border: none;
  padding: 6px 12px;
  border-radius: 4px;
  color: #94a3b8;
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
}

.wb-tab:hover { background: #334155; }
.wb-tab.active { background: #3b82f6; color: white; }

.wb-neutralization {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  background: #1e293b;
  font-size: 12px;
}

.wb-neutralization button {
  background: #334155;
  border: 1px solid #475569;
  padding: 3px 10px;
  border-radius: 3px;
  color: #e2e8f0;
  font-size: 11px;
  cursor: pointer;
}

.wb-neutralization button.active {
  background: #3b82f6;
  border-color: #3b82f6;
}

.wb-chart-area {
  flex: 1;
  position: relative;
  min-height: 300px;
}

.wb-loading, .wb-chart-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 40px;
  color: #64748b;
  font-size: 13px;
}
.wb-chart-loading {
  position: absolute;
  inset: 0;
  background: rgba(15, 23, 42, 0.8);
  z-index: 10;
}

.wb-chart {
  width: 100%;
  height: 100%;
  min-height: 300px;
}

.wb-placeholder {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  color: #64748b;
  font-size: 14px;
}

.wb-placeholder .hint {
  font-size: 12px;
  margin-top: 8px;
  color: #475569;
}

.wb-metrics {
  display: flex;
  gap: 16px;
  padding: 8px 12px;
  background: #1e293b;
  border-top: 1px solid #334155;
  flex-wrap: wrap;
}

.metric {
  display: flex;
  flex-direction: column;
  align-items: center;
}

.metric-label {
  font-size: 10px;
  color: #64748b;
  text-transform: uppercase;
}

.metric-value {
  font-size: 14px;
  font-weight: 600;
  font-family: monospace;
}

.metric-value.pos { color: #059669; }
.metric-value.neg { color: #dc2626; }
.metric-value.good { color: #3b82f6; }

.wb-actions {
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.wb-action-btn {
  background: #334155;
  border: 1px solid #475569;
  padding: 8px 12px;
  border-radius: 4px;
  color: #e2e8f0;
  font-size: 12px;
  cursor: pointer;
  text-align: left;
}

.wb-action-btn:hover:not(:disabled) {
  background: #3b82f6;
  border-color: #3b82f6;
}

.wb-action-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.wb-action-btn-sm {
  padding: 5px 8px !important;
  font-size: 11px !important;
}

.action-section-label {
  font-size: 10px;
  color: #64748b;
  text-transform: uppercase;
  margin: 4px 0 2px;
  letter-spacing: 0.5px;
}

.wb-selected-summary {
  padding: 8px;
  border-top: 1px solid #334155;
  margin-top: auto;
  max-height: 200px;
  overflow-y: auto;
}

.wb-selected-summary h4 {
  font-size: 12px;
  margin: 0 0 4px;
  color: #94a3b8;
}

.selected-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 2px 4px;
  font-size: 11px;
  background: #334155;
  border-radius: 3px;
  margin-bottom: 2px;
}

.remove-btn {
  background: none;
  border: none;
  color: #dc2626;
  font-size: 14px;
  cursor: pointer;
  padding: 0 4px;
}
</style>
