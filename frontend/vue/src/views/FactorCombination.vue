<script setup lang="ts">
/**
 * Factor Combination — history list + guided three-step wizard.
 * List → [+ New] → Step1: Select factors → Step2: Configure → Step3: Results
 * History rows → View | Rerun | Delete
 */
import { ref, computed, onMounted, nextTick, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { factorsApi, factorCombinationsApi, createStrategyFromResult, riskApi, analysisJobsApi } from '@/services/factors'
import { useStatusColor, useFormatting } from '../composables'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'
import AnalysisQuickJump from '@/components/AnalysisQuickJump.vue'

const route = useRoute()
const router = useRouter()
const { statusColor } = useStatusColor()
const { fmtDuration } = useFormatting()

// ── Job List (from analysisJobsApi) ──
interface CombinationJob {
  id: string
  name: string
  status: string
  factors: string[]
  method: string
  top_n: number
  sharpe: number
  annual_return: number
  max_drawdown: number
  duration_seconds: number
  created_at: string
  completed_at: string | null
  error: string | null
}

const jobs = ref<CombinationJob[]>([])
const jobsLoading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')

async function loadJobs() {
  jobsLoading.value = true
  try {
    const resp = await analysisJobsApi.list('combination') as any
    jobs.value = (resp.jobs || []).map((j: any) => {
      const m = j.result?.metrics || {}
      return {
        id: j.id, name: j.name, status: j.status,
        factors: j.params?.factors || [],
        method: j.params?.method || 'equal_weight',
        top_n: j.params?.top_n || 30,
        sharpe: m.sharpe_ratio || 0,
        annual_return: m.annual_return || 0,
        max_drawdown: m.max_drawdown || 0,
        duration_seconds: j.duration_seconds || 0,
        created_at: j.created_at?.slice(0, 19).replace('T', ' ') || '',
        completed_at: j.completed_at?.slice(0, 19).replace('T', ' ') || null,
        error: j.error,
      }
    })
  } catch(_e) { /* ignored */ }
  finally { jobsLoading.value = false }
}

const filteredJobs = computed(() => {
  let result = [...jobs.value]
  if (statusFilter.value) result = result.filter(j => j.status === statusFilter.value)
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    result = result.filter(j => j.name.toLowerCase().includes(q) || j.id.toLowerCase().includes(q) || j.factors.some((f: string) => f.toLowerCase().includes(q)))
  }
  return result
})

const stats = computed(() => {
  const all = jobs.value
  return {
    total: all.length,
    completed: all.filter(j => j.status === 'completed').length,
    failed: all.filter(j => j.status === 'failed').length,
  }
})

function viewJob(id: string) {
  currentView.value = 'detail'
  loadJobDetail(id)
}

async function deleteJob(id: string) {
  if (!confirm('Delete this combination?')) return
  try { await analysisJobsApi.delete(id); await loadJobs() } catch(_e) { /* ignored */ }
}

async function rerunJob(job: CombinationJob) {
  try {
    currentView.value = 'create'
    currentStep.value = 1
    selectedFactors.value = [...job.factors]
    config.value.method = job.method
    config.value.top_n = job.top_n
  } catch(_e) { /* ignored */ }
}

// ── Combination Compare ──
const compareSelected = ref<Set<string>>(new Set())
const showCompareModal = ref(false)
const compareResults = ref<any[]>([])

function toggleCompareSelect(id: string) {
  if (compareSelected.value.has(id)) compareSelected.value.delete(id)
  else if (compareSelected.value.size < 5) compareSelected.value.add(id)
}

function openCompare() {
  if (compareSelected.value.size < 2) return
  showCompareModal.value = true
  const selected = jobs.value.filter(j => compareSelected.value.has(j.id))
  compareResults.value = selected.map(j => ({
    id: j.id,
    name: j.name,
    method: weightMethodLabel(j.method),
    top_n: j.top_n,
    sharpe: j.sharpe,
    annual_return: j.annual_return,
    max_drawdown: j.max_drawdown,
    win_rate: j.win_rate || 0,
    total_trades: j.total_trades || 0,
    factors: j.factors,
    created_at: j.created_at,
  }))
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }

// ── Create / Detail ──
const currentView = ref<'list' | 'create' | 'detail'>('list')
const currentStep = ref(1)

// Step 1: Factor Selection
const availableFactors = ref<any[]>([])
const selectedFactors = ref<string[]>([])
const factorSearch = ref('')
const excludePairs = ref<Array<{ a: string; b: string }>>([])
const factorTypeFilter = ref<'all' | 'time_series' | 'cross_sectional'>('all')

const filteredFactors = computed(() => {
  let items = availableFactors.value
  if (factorTypeFilter.value !== 'all') {
    items = items.filter(f => f.factor_type === factorTypeFilter.value)
  }
  if (!factorSearch.value) return items
  const q = factorSearch.value.toLowerCase()
  return items.filter(f => f.factor_name.toLowerCase().includes(q))
})

function toggleFactor(name: string) {
  const idx = selectedFactors.value.indexOf(name)
  if (idx >= 0) selectedFactors.value.splice(idx, 1)
  else if (selectedFactors.value.length < 20) selectedFactors.value.push(name)
}

function getSelectedFactor(name: string) {
  return availableFactors.value.find(f => f.factor_name === name)
}

// Step 2: Configuration
const config = ref({
  method: 'equal_weight' as 'equal_weight' | 'ic_weight' | 'ir_weight',
  stock_pool: '',
  top_n: 30,
  initial_capital: 1000000,
  start_date: '',
  end_date: '',
  orthogonalize: false,
  industry_neutral: false,
  winsorize: false,
  winsorize_pct: 5,
  rebalance_freq: 'monthly' as 'daily' | 'weekly' | 'monthly',
})

const pools = ref<any[]>([])

// Preview
const previewLoading = ref(false)
const icScoresPreview = ref<Record<string, number>>({})

async function previewWeights() {
  if (selectedFactors.value.length === 0) return
  previewLoading.value = true
  icScoresPreview.value = {}
  try {
    const scores: Record<string, number> = {}
    for (const name of selectedFactors.value) {
      const f = availableFactors.value.find(x => x.factor_name === name)
      if (config.value.method === 'ic_weight') scores[name] = Math.abs(f?.ic_mean ?? 0)
      else if (config.value.method === 'ir_weight') scores[name] = Math.abs(f?.ic_ir ?? 0)
      else scores[name] = 1
    }
    const total = Object.values(scores).reduce((s, v) => s + v, 0)
    if (total > 0) {
      for (const k of Object.keys(scores)) scores[k] = Math.round(scores[k] / total * 10000) / 100
    }
    icScoresPreview.value = scores
  } finally { previewLoading.value = false }
}

// Step 3: Results
const result = ref<any>(null)
const loading = ref(false)
const error = ref('')
const saving = ref(false)
const saved = ref(false)

async function runPortfolio() {
  if (selectedFactors.value.length === 0) return
  currentStep.value = 3
  loading.value = true; error.value = ''; result.value = null
  try {
    const resp: any = await factorsApi.buildPortfolio({
      factors: selectedFactors.value,
      stock_pool: config.value.stock_pool || undefined,
      method: config.value.method,
      top_n: config.value.top_n,
      initial_capital: config.value.initial_capital,
      start_date: config.value.start_date || undefined,
      end_date: config.value.end_date || undefined,
      orthogonalize: config.value.orthogonalize,
      industry_neutral: config.value.industry_neutral,
      winsorize: config.value.winsorize,
      winsorize_pct: config.value.winsorize_pct,
      rebalance_freq: config.value.rebalance_freq,
    })
    result.value = resp.data || resp
    const m = result.value.metrics || {}

    // Save to analysisJobsApi for history
    await analysisJobsApi.create({
      type: 'combination',
      name: `${selectedFactors.value.length}f · ${weightMethodLabel(config.value.method)} · Top${config.value.top_n}`,
      params: {
        factors: selectedFactors.value,
        method: config.value.method,
        top_n: config.value.top_n,
        stock_pool: config.value.stock_pool,
      },
      result: {
        metrics: {
          total_return: m.total_return, annual_return: m.annual_return,
          sharpe_ratio: m.sharpe_ratio, max_drawdown: m.max_drawdown,
          win_rate: m.win_rate, total_trades: m.total_trades,
        },
      },
    })
    await loadJobs()

    await nextTick()
    setTimeout(renderCharts, 100)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Portfolio build failed'

    // Save failed run to history too (P1-6)
    try {
      await analysisJobsApi.create({
        type: 'combination',
        name: `${selectedFactors.value.length}f · ${weightMethodLabel(config.value.method)} · Top${config.value.top_n} [FAILED]`,
        params: { factors: selectedFactors.value, method: config.value.method, top_n: config.value.top_n, stock_pool: config.value.stock_pool },
        result: { error: error.value },
      })
      await loadJobs()
    } catch(_e) { /* ignore secondary error */ }
  }
  finally { loading.value = false }
}

async function saveCombination() {
  if (!result.value) return
  saving.value = true
  try {
    const m = result.value.metrics || {}
    const name = `${selectedFactors.value.length}f · ${weightMethodLabel(config.value.method)} · Top${config.value.top_n}`
    await factorCombinationsApi.create({
      name,
      factors: selectedFactors.value,
      method: config.value.method,
      top_n: config.value.top_n,
      stock_pool: config.value.stock_pool || undefined,
      metrics: {
        total_return: m.total_return ?? 0, annual_return: m.annual_return ?? 0,
        sharpe_ratio: m.sharpe_ratio ?? 0, max_drawdown: m.max_drawdown ?? 0,
        win_rate: m.win_rate ?? 0, total_trades: m.total_trades ?? 0,
      },
    })
    saved.value = true
    await loadJobs()
    setTimeout(() => { currentView.value = 'list' }, 1000)
  } catch(_e) { /* ignored */ }
  finally { saving.value = false }
}

async function loadJobDetail(id: string) {
  try {
    const resp = await analysisJobsApi.get(id) as any
    currentView.value = 'detail'
    currentStep.value = 3
    selectedFactors.value = resp.params?.factors || []
    config.value.method = resp.params?.method || 'equal_weight'
    config.value.top_n = resp.params?.top_n || 30
    config.value.stock_pool = resp.params?.stock_pool || ''
    // Restore metrics as result
    result.value = { metrics: resp.result?.metrics || {}, factors_used: resp.params?.factors, portfolio_value: [], recent_signals: [] }
    await nextTick()
    setTimeout(renderCharts, 100)
  } catch(_e) { /* ignored */ }
}

// Charts
let equityChart: echarts.ECharts | null = null
let drawdownChart: echarts.ECharts | null = null

function renderCharts() {
  if (!result.value) return
  const curve = result.value.portfolio_value || []
  if (!curve.length) return
  const dates = curve.map((p: any) => p.date)
  const values = curve.map((p: any) => p.value)
  const dd = curve.map((p: any) => p.drawdown || 0)

  const eqEl = document.getElementById('equity-chart')
  if (eqEl) {
    equityChart?.dispose()
    equityChart = echarts.init(eqEl)
    equityChart.setOption({
      title: { text: 'Portfolio Equity', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
      tooltip: { trigger: 'axis' }, grid: { left: 60, right: 20, bottom: 30, top: 30 },
      xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
      yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9 } },
      series: [{ type: 'line', data: values, smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#3b82f6' }, areaStyle: { color: 'rgba(59,130,246,0.15)' } }],
    })
  }

  const ddEl = document.getElementById('drawdown-chart')
  if (ddEl) {
    drawdownChart?.dispose()
    drawdownChart = echarts.init(ddEl)
    drawdownChart.setOption({
      title: { text: 'Drawdown', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
      tooltip: { trigger: 'axis' }, grid: { left: 60, right: 20, bottom: 30, top: 30 },
      xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
      yAxis: { type: 'value', max: 0, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => (v * 100).toFixed(1) + '%' } },
      series: [{ type: 'line', data: dd, smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#ef4444' }, areaStyle: { color: 'rgba(239,68,68,0.15)' } }],
    })
  }
}

function disposeCharts() { equityChart?.dispose(); equityChart = null; drawdownChart?.dispose(); drawdownChart = null }
function handleResize() { equityChart?.resize(); drawdownChart?.resize() }

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch(_e) { pools.value = [] }
}

function goBack() {
  if (currentStep.value > 1) { currentStep.value--; return }
  backToList()
}

function nextStep() {
  if (currentStep.value === 2) { runPortfolio(); return }
  currentStep.value = Math.min(3, currentStep.value + 1)
}

function weightMethodLabel(m: string) {
  return { equal_weight: 'Equal Weight', ic_weight: 'IC Weight', ir_weight: 'IR Weight' }[m] || m
}

function hasCorrWarning(name: string): boolean {
  return excludePairs.value.some(p => p.a === name || p.b === name)
}

function backToList() {
  currentView.value = 'list'
  disposeCharts()
}

// Load
onMounted(async () => {
  await loadPools()
  await loadFactors()
  await loadJobs()

  const preFactors = route.query.factors as string
  if (preFactors) {
    selectedFactors.value = preFactors.split(',').map(s => s.trim()).filter(Boolean)
    currentView.value = 'create'
    currentStep.value = 1
  }

  const exclude = route.query.exclude as string
  if (exclude) {
    excludePairs.value = exclude.split('|').map(pair => {
      const [a, b] = pair.split(',')
      return { a, b }
    }).filter(p => p.a && p.b)
  }

  window.addEventListener('resize', handleResize)
})

onUnmounted(() => { disposeCharts(); window.removeEventListener('resize', handleResize) })

async function loadFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    availableFactors.value = (resp.factors || []).filter((f: any) => f.status === 'active' && f.ic_mean != null)
  } catch(_e) { availableFactors.value = [] }
}

function fmtPct(v: number) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }

async function createStrategy() {
  if (!result.value || selectedFactors.value.length === 0) return
  try {
    const m = result.value.metrics || {}
    const name = `${selectedFactors.value.length}-Factor ${weightMethodLabel(config.value.method)}`
    await createStrategyFromResult(
      name, selectedFactors.value,
      { method: config.value.method, top_n: config.value.top_n, stock_pool: config.value.stock_pool, initial_capital: config.value.initial_capital },
      { total_return: m.total_return ?? 0, annual_return: m.annual_return ?? 0, sharpe_ratio: m.sharpe_ratio ?? 0, max_drawdown: m.max_drawdown ?? 0, win_rate: m.win_rate ?? 0, total_trades: m.total_trades ?? 0 },
    ) as any
    setTimeout(() => router.push('/factor-strategies'), 1200)
  } catch(_e) { /* ignored */ }
}
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Factor Combination</h2>
        <span class="stats">Build and compare composite factor strategies</span>
      </div>
      <div style="display: flex; gap: 8px;">
        <button class="btn btn-sm" @click="router.push('/factor-screening')" title="Factor Screening">Screening</button>
        <button v-if="currentView !== 'list'" class="btn btn-sm" @click="backToList">← Back to List</button>
        <button v-if="currentView === 'list'" class="btn btn-primary btn-sm" @click="currentView = 'create'; currentStep = 1">+ New Combination</button>
      </div>
    </div>

    <!-- ═══ List View ═══ -->
    <template v-if="currentView === 'list'">
      <div class="stats-row">
        <div class="stat-card"><span class="stat-value">{{ stats.total }}</span><span class="stat-label">Total</span></div>
        <div class="stat-card"><span class="stat-value" style="color: var(--green)">{{ stats.completed }}</span><span class="stat-label">Completed</span></div>
        <div class="stat-card"><span class="stat-value" style="color: var(--red)">{{ stats.failed }}</span><span class="stat-label">Failed</span></div>
      </div>

      <div class="toolbar">
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search combinations..." />
        <div class="filter-row">
          <span class="filter-label">Status:</span>
          <button class="filter-btn" :class="{ active: statusFilter === '' }" @click="statusFilter = ''">All</button>
          <button v-for="s in ['completed','failed']" :key="s" class="filter-btn" :class="{ active: statusFilter === s }" @click="statusFilter = statusFilter === s ? '' : s">{{ s }}</button>
        </div>
        <button class="btn btn-xs" :disabled="compareSelected.size < 2" @click="openCompare" style="margin-left: 8px;">
          ⚖️ Compare ({{ compareSelected.size }})
        </button>
      </div>

      <div v-if="jobsLoading && jobs.length === 0" class="loading">Loading...</div>
      <div v-else-if="filteredJobs.length === 0 && jobs.length === 0" class="empty-state"><p>No combinations yet. Click "+ New Combination" to start.</p></div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state">No matching combinations.</div>
      <div v-else class="card table-card">
        <table class="af">
          <thead><tr><th style="width:30px">☐</th><th style="width:100px">ID</th><th>Name</th><th>Factors</th><th>Method</th><th>Top N</th><th style="text-align:right">Sharpe</th><th style="text-align:right">Ann. Return</th><th style="text-align:right">Max DD</th><th style="width:80px">Status</th><th style="width:140px">Created</th><th style="width:100px">Actions</th></tr></thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j.id)" class="clickable-row" :class="{ 'compare-selected': compareSelected.has(j.id) }">
              <td @click.stop><input type="checkbox" :checked="compareSelected.has(j.id)" @change="toggleCompareSelect(j.id)" :disabled="!compareSelected.has(j.id) && compareSelected.size >= 5" /></td>
              <td class="mono job-id">{{ j.id }}</td>
              <td class="job-name">{{ j.name }}</td>
              <td><span class="badge pool-badge">{{ j.factors.length }}</span></td>
              <td class="mono method-cell">{{ weightMethodLabel(j.method) }}</td>
              <td>{{ j.top_n }}</td>
              <td class="mono perf-cell" :class="j.sharpe >= 1 ? 'positive' : ''">{{ j.sharpe.toFixed(2) }}</td>
              <td class="mono perf-cell" :class="j.annual_return > 0 ? 'positive' : 'negative'">{{ (j.annual_return * 100).toFixed(2) }}%</td>
              <td class="mono perf-cell negative">{{ (j.max_drawdown * 100).toFixed(2) }}%</td>
              <td><span class="status-badge" :class="'status-' + j.status">{{ j.status }}</span></td>
              <td class="mono">{{ fmtDate(j.created_at) }}</td>
              <td class="actions-cell" @click.stop>
                <button class="btn btn-xs" @click="viewJob(j.id)">View</button>
                <button class="btn btn-xs" @click="rerunJob(j)">Rerun</button>
                <button class="btn btn-xs btn-danger" @click="deleteJob(j.id)">×</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Compare Modal -->
      <div v-if="showCompareModal" class="compare-modal-overlay" @click.self="showCompareModal = false">
        <div class="compare-modal">
          <div class="compare-header">
            <h3>⚖️ Compare {{ compareResults.length }} Combinations</h3>
            <button class="close-btn" @click="showCompareModal = false">✕</button>
          </div>
          <table class="af compare-table">
            <thead><tr><th>Metric</th><th v-for="r in compareResults" :key="r.id" class="compare-col">{{ r.name }}<br/><span class="compare-date">{{ r.created_at?.slice(5,16) }}</span></th></tr></thead>
            <tbody>
              <tr><td class="label">Method</td><td v-for="r in compareResults" :key="r.id" class="mono">{{ r.method }}</td></tr>
              <tr><td class="label">Top N</td><td v-for="r in compareResults" :key="r.id" class="mono">{{ r.top_n }}</td></tr>
              <tr><td class="label">Sharpe</td><td v-for="r in compareResults" :key="r.id" class="mono" :class="r.sharpe >= 1 ? 'positive' : ''">{{ r.sharpe.toFixed(2) }}</td></tr>
              <tr><td class="label">Annual Return</td><td v-for="r in compareResults" :key="r.id" class="mono" :class="r.annual_return > 0 ? 'positive' : 'negative'">{{ (r.annual_return * 100).toFixed(2) }}%</td></tr>
              <tr><td class="label">Max Drawdown</td><td v-for="r in compareResults" :key="r.id" class="mono negative">{{ (r.max_drawdown * 100).toFixed(2) }}%</td></tr>
              <tr><td class="label">Win Rate</td><td v-for="r in compareResults" :key="r.id" class="mono">{{ (r.win_rate * 100).toFixed(0) }}%</td></tr>
              <tr><td class="label">Total Trades</td><td v-for="r in compareResults" :key="r.id" class="mono">{{ r.total_trades }}</td></tr>
              <tr><td class="label">Factors</td><td v-for="r in compareResults" :key="r.id" class="mono factor-list">{{ r.factors?.slice(0,3).join(', ') }}{{ (r.factors?.length || 0) > 3 ? ` +${r.factors.length - 3}` : '' }}</td></tr>
            </tbody>
          </table>
          <div class="compare-actions-row">
            <button class="btn btn-sm" @click="showCompareModal = false; compareSelected.clear()">Close</button>
          </div>
        </div>
      </div>
    </template>

    <!-- ═══ Create / Detail View ═══ -->
    <template v-if="currentView === 'create' || currentView === 'detail'">
      <!-- Step Indicator -->
      <div class="step-bar" v-if="currentView === 'create'">
        <div class="step" :class="{ active: currentStep >= 1, current: currentStep === 1 }" @click="currentView==='create' && (currentStep=1)">
          <span class="step-num">1</span><span class="step-label">Select Factors</span>
        </div>
        <div class="step-connector" :class="{ done: currentStep > 1 }"></div>
        <div class="step" :class="{ active: currentStep >= 2, current: currentStep === 2 }" @click="currentStep>=2 && (currentStep=2)">
          <span class="step-num">2</span><span class="step-label">Configure</span>
        </div>
        <div class="step-connector" :class="{ done: currentStep > 2 }"></div>
        <div class="step" :class="{ active: currentStep >= 3 }">
          <span class="step-num">3</span><span class="step-label">Results</span>
        </div>
      </div>

      <!-- Step 1: Factor Selection -->
      <div v-if="currentStep === 1 && currentView === 'create'" class="step-content">
        <div class="layout-2col">
          <div class="card factor-select-card">
            <div class="card-header"><span class="card-title">Available Factors</span><span class="badge">{{ selectedFactors.length }}/20</span></div>
            <input v-model="factorSearch" class="search-input" placeholder="Search..." />
            <div class="type-filter">
              <span class="type-filter-label">Type:</span>
              <button class="type-filter-btn" :class="{ active: factorTypeFilter === 'all' }" @click="factorTypeFilter = 'all'">All</button>
              <button class="type-filter-btn" :class="{ active: factorTypeFilter === 'time_series' }" @click="factorTypeFilter = 'time_series'">TS</button>
              <button class="type-filter-btn" :class="{ active: factorTypeFilter === 'cross_sectional' }" @click="factorTypeFilter = 'cross_sectional'">CS</button>
            </div>
            <div class="factor-list">
              <div v-for="f in filteredFactors" :key="f.factor_name"
                   class="factor-item" :class="{ selected: selectedFactors.includes(f.factor_name), warning: hasCorrWarning(f.factor_name) }"
                   @click="toggleFactor(f.factor_name)">
                <span class="factor-name"><span class="type-badge" :class="'type-' + (f.factor_type || 'time_series')">{{ f.factor_type === 'cross_sectional' ? 'CS' : 'TS' }}</span> {{ f.factor_name }} <span v-if="hasCorrWarning(f.factor_name)" title="High correlation">⚠</span></span>
                <span class="factor-ic">{{ fmtPct(f.ic_mean) }}</span>
              </div>
              <div v-if="filteredFactors.length === 0" class="empty-list">No factors found</div>
            </div>
          </div>

          <div class="card selected-card">
            <div class="card-header"><span class="card-title">Selected</span></div>
            <div v-if="selectedFactors.length === 0" class="empty-list">Click factors to select</div>
            <div v-else>
              <div v-for="name in selectedFactors" :key="name" class="selected-item">
                <span class="selected-name">{{ name }}</span>
                <span class="selected-meta">
                  <span v-if="getSelectedFactor(name)" class="ic-badge">{{ fmtPct(getSelectedFactor(name).ic_mean) }}</span>
                  <span class="remove-btn" @click="toggleFactor(name)">×</span>
                </span>
              </div>
            </div>
            <div v-if="excludePairs.length > 0" class="warning-box">
              <strong>⚠ High Correlation Pairs:</strong>
              <div v-for="p in excludePairs" :key="p.a + p.b" class="warning-pair">{{ p.a }} ↔ {{ p.b }}</div>
            </div>
            <button class="btn btn-primary btn-full" :disabled="selectedFactors.length === 0" @click="nextStep">Next: Configure →</button>
          </div>
        </div>
      </div>

      <!-- Step 2: Configure -->
      <div v-if="currentStep === 2 && currentView === 'create'" class="step-content">
        <div class="layout-2col">
          <div class="card">
            <div class="card-header"><span class="card-title">Parameters</span></div>
            <div class="config-section">
              <div class="config-row"><label>Weight Method</label>
                <select v-model="config.method"><option value="equal_weight">Equal Weight</option><option value="ic_weight">IC Weight</option><option value="ir_weight">IR Weight</option></select></div>
              <div class="config-row"><label>Stock Pool</label>
                <select v-model="config.stock_pool"><option value="">All Stocks</option><option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option></select></div>
              <div class="config-row"><label>Top N Stocks</label><input v-model.number="config.top_n" type="number" min="1" max="200" /></div>
              <div class="config-row"><label>Initial Capital</label><input v-model.number="config.initial_capital" type="number" min="100000" step="100000" /></div>
              <div class="config-row"><label>Start Date</label><input v-model="config.start_date" type="date" /></div>
              <div class="config-row"><label>End Date</label><input v-model="config.end_date" type="date" /></div>
              <div class="config-row"><label>Rebalance Freq</label>
                <select v-model="config.rebalance_freq"><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly" selected>Monthly</option></select></div>
              <div class="config-row"><label class="checkbox-label"><input v-model="config.orthogonalize" type="checkbox" />Orthogonalize</label></div>
              <div class="config-row"><label class="checkbox-label"><input v-model="config.industry_neutral" type="checkbox" />Industry Neutral</label></div>
              <div class="config-row"><label class="checkbox-label"><input v-model="config.winsorize" type="checkbox" />Winsorize</label>
                <span v-if="config.winsorize" class="winsor-label">{{ config.winsorize_pct }}%</span></div>
            </div>
            <div class="step-actions">
              <button class="btn" @click="goBack">← Back</button>
              <button class="btn btn-primary" :disabled="loading" @click="nextStep">{{ loading ? 'Running...' : 'Run Portfolio →' }}</button>
            </div>
          </div>

          <div class="card">
            <div class="card-header"><span class="card-title">Factor Weights Preview</span></div>
            <button class="btn btn-sm btn-outline btn-full" @click="previewWeights" :disabled="previewLoading || selectedFactors.length === 0">
              {{ previewLoading ? 'Computing...' : 'Preview Weights' }}
            </button>
            <div v-if="Object.keys(icScoresPreview).length" class="weight-table-wrap">
              <table class="af weight-table">
                <thead><tr><th>Factor</th><th>Weight</th></tr></thead>
                <tbody><tr v-for="[name, weight] in Object.entries(icScoresPreview)" :key="name"><td class="mono">{{ name }}</td><td class="mono weight-val">{{ weight.toFixed(1) }}%</td></tr></tbody>
              </table>
            </div>
            <div class="selected-factors-summary"><strong>Selected ({{ selectedFactors.length }}):</strong>
              <div class="factor-tags"><span v-for="name in selectedFactors" :key="name" class="factor-tag">{{ name }}</span></div>
            </div>
          </div>
        </div>
      </div>

      <!-- Step 3: Results -->
      <div v-if="currentStep === 3" class="step-content">
        <div v-if="error" class="error-banner">{{ error }}</div>
        <div v-if="loading" class="placeholder"><div class="spinner"></div><p>Running portfolio backtest...</p></div>

        <template v-else-if="result">
          <div class="metrics-grid">
            <div class="metric-card"><span class="metric-label">Total Return</span><span class="metric-value" :class="(result.metrics?.total_return ?? 0) >= 0 ? 'pos' : 'neg'">{{ (result.metrics?.total_return ?? 0 * 100).toFixed(2) }}%</span></div>
            <div class="metric-card"><span class="metric-label">Annual Return</span><span class="metric-value">{{ (result.metrics?.annual_return ?? 0 * 100).toFixed(2) }}%</span></div>
            <div class="metric-card"><span class="metric-label">Sharpe</span><span class="metric-value" :class="(result.metrics?.sharpe_ratio ?? 0) >= 0 ? 'pos' : 'neg'">{{ result.metrics?.sharpe_ratio?.toFixed(2) ?? '—' }}</span></div>
            <div class="metric-card"><span class="metric-label">Max Drawdown</span><span class="metric-value neg">{{ (result.metrics?.max_drawdown ?? 0 * 100).toFixed(2) }}%</span></div>
            <div class="metric-card"><span class="metric-label">Win Rate</span><span class="metric-value">{{ (result.metrics?.win_rate ?? 0 * 100).toFixed(1) }}%</span></div>
            <div class="metric-card"><span class="metric-label">Trades</span><span class="metric-value">{{ result.metrics?.total_trades ?? '—' }}</span></div>
          </div>

          <div class="charts-grid">
            <div class="card"><div id="equity-chart" class="chart"></div></div>
            <div class="card"><div id="drawdown-chart" class="chart"></div></div>
          </div>

          <div v-if="result.recent_signals?.length" class="card">
            <div class="card-header"><span class="card-title">Recent Signals</span><span class="badge">{{ result.recent_signals.length }} days</span></div>
            <table class="af signals-table">
              <thead><tr><th style="width:50px">#</th><th v-for="day in result.recent_signals" :key="day.date" class="signal-date">{{ day.date }}</th></tr></thead>
              <tbody><tr v-for="si in Math.min(result.recent_signals[0]?.stocks?.length || 0, 10)" :key="si">
                <td class="rank">#{{ si }}</td><td v-for="day in result.recent_signals" :key="day.date" class="mono stock-cell">{{ day.stocks?.[si - 1]?.symbol || '—' }}<span class="score">{{ day.stocks?.[si - 1]?.score?.toFixed(3) }}</span></td>
              </tr></tbody>
            </table>
          </div>

          <div class="info-row">
            <span class="info-label">Factors:</span><span class="info-tags"><span v-for="f in result.factors_used" :key="f" class="tag">{{ f }}</span></span>
            <span class="info-label" style="margin-left: 16px;">Method:</span><span class="info-value">{{ weightMethodLabel(result.combination_method) }} · Top {{ result.top_n }}</span>
          </div>

          <div class="step-actions" style="margin-top: 12px;">
            <template v-if="currentView === 'create'">
              <button class="btn" @click="saveCombination" :disabled="saving">{{ saving ? 'Saving...' : '💾 Save' }}</button>
              <span v-if="saved" class="strategy-created">✓ Saved! Redirecting...</span>
              <button class="btn btn-success" @click="createStrategy" title="Create strategy from this combination">🚀 Create Strategy</button>
              <button class="btn" @click="router.push({ path: '/factor-risk', query: { factors: selectedFactors.join(',') } })" title="Run Walk-Forward validation">🛡️ Validate</button>
              <button class="btn" @click="goBack">← Back to Config</button>
            </template>
            <template v-if="currentView === 'detail'">
              <button class="btn btn-primary" @click="backToList">← Back to List</button>
            </template>
          </div>

          <AnalysisQuickJump :factors="result?.factors_used || selectedFactors" />
        </template>

        <div v-else-if="!result && !loading && currentView === 'create'" class="placeholder">
          <p>No results yet. Go back and run the portfolio.</p>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }

/* List View */
.stats-row { display: flex; gap: 8px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; text-align: center; }
.stat-value { font-size: 22px; font-weight: 700; display: block; }
.stat-label { font-size: 11px; color: var(--text2); }

.toolbar { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; }
.search-input { flex: 1; padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }

.table-card { overflow-x: auto; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.clickable-row { cursor: pointer; }
.clickable-row:hover td { background: var(--hover); }
.job-id { font-weight: 600; font-size: 10px; font-family: var(--mono); }
.job-name { font-weight: 500; }
.actions-cell { white-space: nowrap; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.btn-xs.btn-danger { background: var(--red); color: white; }
.btn-xs:hover { opacity: 0.85; }

.positive { color: #059669; }
.negative { color: #dc2626; }
.perf-cell { text-align: right; }
.method-cell { font-size: 10px; }

/* Step Bar */
.step-bar { display: flex; align-items: center; justify-content: center; margin-bottom: 20px; }
.step { display: flex; align-items: center; gap: 8px; cursor: pointer; padding: 6px 16px; border-radius: 20px; font-size: 13px; color: var(--text2); }
.step.active { color: var(--primary); background: rgba(64,158,255,0.08); }
.step.current { font-weight: 600; }
.step-num { display: inline-flex; align-items: center; justify-content: center; width: 24px; height: 24px; border-radius: 50%; border: 2px solid var(--border); font-size: 11px; font-weight: 600; }
.step.active .step-num { border-color: var(--primary); background: var(--primary); color: white; }
.step-connector { width: 60px; height: 2px; background: var(--border); }
.step-connector.done { background: var(--primary); }

.step-content { }
.layout-2col { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; align-items: start; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-title { font-size: 13px; font-weight: 600; }
.badge { font-size: 11px; padding: 1px 8px; background: var(--primary); color: white; border-radius: 10px; font-weight: 600; }

/* Factor Selection */
.factor-select-card .search-input { width: 100%; box-sizing: border-box; }
.factor-list { max-height: 350px; overflow-y: auto; }
.factor-item { display: flex; justify-content: space-between; align-items: center; padding: 5px 10px; font-size: 12px; border-radius: 4px; cursor: pointer; border: 1px solid transparent; }
.factor-item:hover { background: var(--hover); }
.factor-item.selected { background: var(--selected-bg); border-left: 3px solid var(--primary); }
.factor-item.warning { border-color: #f59e0b; }
.factor-name { font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 180px; display: inline-flex; align-items: center; gap: 4px; }
.type-filter { display: flex; align-items: center; gap: 4px; margin-bottom: 6px; }
.type-filter-label { font-size: 10px; color: var(--text2); }
.type-filter-btn { padding: 2px 6px; font-size: 9px; border: 1px solid var(--border); border-radius: 3px; background: var(--bg); color: var(--text2); cursor: pointer; }
.type-filter-btn.active { background: var(--primary); color: white; border-color: var(--primary); }
.type-badge { font-size: 8px; padding: 1px 4px; border-radius: 2px; font-weight: 600; font-family: var(--mono); flex-shrink: 0; }
.type-time_series { background: rgba(59,130,246,0.2); color: #60a5fa; }
.type-cross_sectional { background: rgba(168,85,247,0.2); color: #c084fc; }
.type-hybrid { background: rgba(245,158,11,0.2); color: #fbbf24; }
.factor-ic { color: var(--text2); font-family: var(--mono); font-size: 11px; min-width: 45px; text-align: right; }
.empty-list { text-align: center; padding: 16px; color: var(--text2); font-size: 12px; }

.selected-item { display: flex; justify-content: space-between; align-items: center; padding: 4px 8px; margin-bottom: 2px; border-radius: 4px; background: var(--bg); font-size: 12px; }
.selected-name { font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 200px; }
.selected-meta { display: flex; align-items: center; gap: 6px; }
.ic-badge { font-size: 10px; color: var(--text2); font-family: var(--mono); }
.remove-btn { cursor: pointer; color: var(--text2); font-size: 14px; padding: 0 4px; }
.remove-btn:hover { color: #dc2626; }

.warning-box { margin-top: 8px; padding: 8px; border-radius: 6px; background: #fef3c7; border: 1px solid #fde68a; font-size: 11px; }
.warning-box strong { color: #92400e; }
.warning-pair { font-family: var(--mono); font-size: 10px; color: #92400e; margin-top: 2px; }

/* Config */
.config-section { display: flex; flex-direction: column; gap: 6px; margin-bottom: 10px; }
.config-row { display: flex; align-items: center; gap: 8px; }
.config-row label { font-size: 12px; color: var(--text2); min-width: 110px; flex-shrink: 0; }
.config-row select, .config-row input { flex: 1; padding: 5px 8px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); font-size: 12px; }
.config-row input[type="number"] { width: 80px; flex: none; }
.config-row .checkbox-label { min-width: auto; flex: none; display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text); cursor: pointer; }
.winsor-label { font-size: 11px; color: var(--primary); font-family: var(--mono); }

.step-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 12px; }

/* Weight Preview */
.weight-table-wrap { margin-top: 8px; }
.weight-table { width: 100%; font-size: 11px; border-collapse: collapse; }
.weight-table th { text-align: left; padding: 4px 6px; color: var(--text2); font-weight: 600; font-size: 10px; border-bottom: 1px solid var(--border); }
.weight-table td { padding: 3px 6px; border-bottom: 1px solid var(--border); }
.weight-val { text-align: right; }

.selected-factors-summary { margin-top: 12px; font-size: 12px; }
.factor-tags { display: flex; flex-wrap: wrap; gap: 3px; margin-top: 4px; }
.factor-tag { font-size: 9px; padding: 1px 5px; border-radius: 3px; background: var(--hover); font-family: var(--mono); }

/* Metrics */
.metrics-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 12px; }
.metric-card { text-align: center; padding: 14px 10px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.metric-label { font-size: 10px; color: var(--text2); text-transform: uppercase; display: block; margin-bottom: 4px; }
.metric-value { font-size: 20px; font-weight: 700; display: block; }
.metric-value.pos { color: #059669; }
.metric-value.neg { color: #dc2626; }

/* Charts */
.charts-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 12px; }
.chart { height: 260px; width: 100%; }

/* Signals Table */
.signals-table { width: 100%; border-collapse: collapse; font-size: 11px; margin-bottom: 12px; }
.signals-table th { text-align: left; padding: 5px 8px; color: var(--text2); font-weight: 600; font-size: 10px; border-bottom: 1px solid var(--border); }
.signals-table td { padding: 4px 8px; border-bottom: 1px solid var(--border); }
.signal-date { font-family: var(--mono); font-size: 10px; }
.rank { font-family: var(--mono); color: var(--text2); font-size: 10px; }
.stock-cell { font-family: var(--mono); font-size: 11px; }
.score { color: var(--text2); font-size: 10px; margin-left: 4px; }

/* Info Row */
.info-row { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; font-size: 12px; color: var(--text2); }
.info-label { font-weight: 600; }
.info-value { color: var(--text); }
.info-tags { display: flex; gap: 4px; }
.tag { font-size: 10px; padding: 1px 6px; background: var(--hover); border-radius: 3px; font-family: var(--mono); }

/* Buttons */
.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: var(--primary); color: white; }
.btn-success { background: var(--green, #059669); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; }
.btn-full { width: 100%; }
.btn-outline { background: transparent; border: 1px solid var(--border); color: var(--text2); }
.btn-outline:hover { border-color: var(--primary); color: var(--primary); }
.strategy-created { font-size: 12px; color: var(--green); display: inline-flex; align-items: center; gap: 4px; }

.error-banner { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; }
.placeholder { text-align: center; padding: 60px; color: var(--text2); }
.placeholder p { margin: 4px 0; font-size: 13px; }
.empty-state { text-align: center; color: var(--text2); font-size: 13px; padding: 40px; }
.loading { text-align: center; padding: 30px; color: var(--text2); }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

/* Compare */
tr.compare-selected { background: rgba(64,158,255,0.06); }
.compare-modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.6); display: flex; align-items: center; justify-content: center; z-index: 300; }
.compare-modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 20px; width: 720px; max-width: 95vw; max-height: 80vh; overflow-y: auto; box-shadow: 0 8px 32px rgba(0,0,0,0.5); }
.compare-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.compare-header h3 { margin: 0; font-size: 14px; }
.close-btn { background: none; border: none; color: var(--text2); font-size: 16px; cursor: pointer; }
.compare-table { width: 100%; font-size: 11px; border-collapse: collapse; }
.compare-table th { text-align: left; padding: 6px 8px; color: var(--text2); font-size: 10px; border-bottom: 1px solid var(--border); }
.compare-table td { padding: 5px 8px; border-bottom: 1px solid var(--border); text-align: right; }
.compare-table .label { text-align: left; color: var(--text2); font-weight: 500; }
.compare-col { text-align: center !important; min-width: 120px; }
.compare-date { font-size: 9px; color: var(--text2); font-weight: 400; }
.factor-list { font-size: 10px; max-width: 150px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.compare-actions-row { display: flex; justify-content: flex-end; margin-top: 12px; }
</style>
