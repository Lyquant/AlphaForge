<script setup lang="ts">
/**
 * Regime Analysis — history list + create new regime analysis.
 * Pattern: List → [+ New] → Select Factor → Run → View Results
 */
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { advancedAnalysisApi, factorsApi, analysisJobsApi } from '@/services/factors'
import { useFormatting } from '../composables'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const route = useRoute()
const router = useRouter()
const { fmtDuration } = useFormatting()

// ── Job List ──
interface RegimeJob {
  id: string
  name: string
  status: string
  factor_name: string
  benchmark: string
  bull_ic: number
  bear_ic: number
  spread: number
  regime_verdict: string
  duration_seconds: number
  created_at: string
  completed_at: string | null
  error: string | null
}

const jobs = ref<RegimeJob[]>([])
const jobsLoading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')

async function loadJobs() {
  jobsLoading.value = true
  try {
    const resp = await analysisJobsApi.list('regime_analysis') as any
    jobs.value = (resp.jobs || []).map((j: any) => {
      const r = j.result || {}
      const bull = r.bull || {}
      const bear = r.bear || {}
      const spread = Math.abs((bull.ic_mean || 0) - (bear.ic_mean || 0))
      let verdict = 'stable'
      if (spread >= 0.01) verdict = (bull.ic_mean || 0) > (bear.ic_mean || 0) ? 'bull-favored' : 'bear-favored'
      return {
        id: j.id, name: j.name, status: j.status,
        factor_name: j.params?.factor_name || '',
        benchmark: j.params?.benchmark || '000300',
        bull_ic: bull.ic_mean ?? 0,
        bear_ic: bear.ic_mean ?? 0,
        spread,
        regime_verdict: verdict,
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
    result = result.filter(j => j.name.toLowerCase().includes(q) || j.id.toLowerCase().includes(q) || j.factor_name.toLowerCase().includes(q))
  }
  return result
})

const stats = computed(() => ({
  total: jobs.value.length,
  completed: jobs.value.filter(j => j.status === 'completed').length,
  failed: jobs.value.filter(j => j.status === 'failed').length,
}))

function viewJob(id: string) {
  currentView.value = 'detail'
  loadJobDetail(id)
}

async function deleteJob(id: string) {
  if (!confirm('Delete this analysis?')) return
  try { await analysisJobsApi.delete(id); await loadJobs() } catch(_e) { /* ignored */ }
}

async function rerunJob(job: RegimeJob) {
  try {
    selectedFactor.value = job.factor_name
    benchmark.value = job.benchmark
    currentView.value = 'create'
    runRegimeAnalysis()
  } catch(_e) { /* ignored */ }
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }
function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function verdictIcon(v: string) {
  return { stable: '✅ Consistent', 'bull-favored': '🐂 Bull-favored', 'bear-favored': '🐻 Bear-favored' }[v] || '❓ Unknown'
}
function verdictClass(v: string) {
  return { stable: 'positive', 'bull-favored': '', 'bear-favored': 'negative' }[v] || ''
}

// ── Create / Detail ──
const currentView = ref<'list' | 'detail'>('list')
const availableFactors = ref<any[]>([])
const selectedFactor = ref('')
const factorSearch = ref('')
const result = ref<any>(null)
const loading = ref(false)
const error = ref('')
const stockPool = ref('')
const pools = ref<any[]>([])
const benchmark = ref('000300')

let chart: echarts.ECharts | null = null

const regimeLabels = [
  { key: 'bull', icon: '🐂', label: 'Bull Market', desc: 'Market returns above 75th percentile' },
  { key: 'bear', icon: '🐻', label: 'Bear Market', desc: 'Market returns below 25th percentile' },
  { key: 'neutral', icon: '➡️', label: 'Neutral', desc: 'Market returns between 25th-75th percentile' },
]

const filteredFactors = computed(() => {
  if (!factorSearch.value) return availableFactors.value
  const q = factorSearch.value.toLowerCase()
  return availableFactors.value.filter(f => f.factor_name.toLowerCase().includes(q))
})

async function loadFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    availableFactors.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch(_e) { availableFactors.value = [] }
}

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch(_e) { pools.value = [] }
}

async function runRegimeAnalysis() {
  if (!selectedFactor.value) { error.value = 'Select a factor'; return }
  loading.value = true; error.value = ''; result.value = null
  chart?.dispose()

  try {
    const resp = await advancedAnalysisApi.regimeAnalysis(selectedFactor.value, {
      stock_pool: stockPool.value || undefined,
      benchmark: benchmark.value,
    }) as any
    result.value = resp

    // Save job to history
    await analysisJobsApi.create({
      type: 'regime_analysis',
      name: `Regime: ${selectedFactor.value} (${benchmark.value})`,
      params: { factor_name: selectedFactor.value, stock_pool: stockPool.value, benchmark: benchmark.value },
      result: resp,
    })
    await loadJobs()

    await nextTick()
    setTimeout(renderChart, 100)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Regime analysis failed'
  } finally { loading.value = false }
}

async function loadJobDetail(id: string) {
  try {
    const resp = await analysisJobsApi.get(id) as any
    selectedFactor.value = resp.params?.factor_name || ''
    stockPool.value = resp.params?.stock_pool || ''
    benchmark.value = resp.params?.benchmark || '000300'
    result.value = resp.result || null
    loading.value = false
    await nextTick()
    setTimeout(renderChart, 100)
  } catch(_e) { /* ignored */ }
}

function renderChart() {
  const el = document.getElementById('regime-chart')
  if (!el || !result.value) return
  chart?.dispose()
  chart = echarts.init(el)

  const r = result.value
  const regimes = ['bull', 'bear', 'neutral']
  const icMeans = regimes.map(rk => r[rk]?.ic_mean ?? 0)
  const icIRs = regimes.map(rk => r[rk]?.ic_ir ?? 0)

  chart.setOption({
    grid: { top: 28, right: 16, bottom: 28, left: 50 },
    xAxis: { type: 'category', data: ['Bull', 'Bear', 'Neutral'], axisLabel: { fontSize: 10 } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#1e293b' } }, axisLabel: { fontSize: 9 } },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    legend: { top: 0, data: ['IC Mean', 'IC IR'], textStyle: { fontSize: 9 } },
    series: [
      { name: 'IC Mean', type: 'bar', data: icMeans, itemStyle: { color: (p: any) => p.value > 0.03 ? '#059669' : p.value < -0.03 ? '#dc2626' : '#64748b' }, barWidth: 40 },
      { name: 'IC IR', type: 'line', data: icIRs, smooth: true, symbolSize: 6, lineStyle: { width: 2, color: '#f59e0b' } },
    ],
  })
}

function disposeCharts() { chart?.dispose(); chart = null }
function handleResize() { chart?.resize() }
function icClass(v: number) { return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : '' }

function regimeVerdictText(r: any) {
  if (!r?.bull || !r?.bear) return 'insufficient data'
  const spread = Math.abs((r.bull.ic_mean || 0) - (r.bear.ic_mean || 0))
  if (spread < 0.01) return 'consistent'
  return (r.bull.ic_mean || 0) > (r.bear.ic_mean || 0) ? 'bull-market favored' : 'bear-market favored'
}

function backToList() { currentView.value = 'list'; disposeCharts() }

onMounted(async () => {
  await loadFactors()
  await loadPools()
  await loadJobs()
  const preFactor = route.query.factor as string
  if (preFactor) {
    selectedFactor.value = preFactor
    currentView.value = 'create'
    runRegimeAnalysis()
  }
  window.addEventListener('resize', handleResize)
})
onUnmounted(() => { disposeCharts(); window.removeEventListener('resize', handleResize) })
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Market Regime Analysis</h2>
        <span class="stats">Evaluate factor performance across bull/bear/neutral regimes</span>
      </div>
      <div style="display: flex; gap: 8px;">
        <button class="btn btn-sm btn-primary" @click="router.push('/factor-screening')" title="Factor Screening">← Screening to Select Factors</button>
        <button v-if="currentView !== 'list'" class="btn btn-sm" @click="backToList">← Back to List</button>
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
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search analyses..." />
        <div class="filter-row">
          <span class="filter-label">Status:</span>
          <button v-for="s in ['completed','failed']" :key="s" class="filter-btn" :class="{ active: statusFilter === s }"
                  @click="statusFilter = statusFilter === s ? '' : s">{{ s }}</button>
          <button class="filter-btn" :class="{ active: statusFilter === '' }" @click="statusFilter = ''">All</button>
        </div>
      </div>

      <div v-if="jobsLoading && jobs.length === 0" class="loading">Loading...</div>
      <div v-else-if="filteredJobs.length === 0 && jobs.length === 0" class="empty-state"><p>No regime analyses yet. Select a factor from Screening to start.</p></div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state">No matching analyses.</div>
      <div v-else class="card table-card">
        <table class="af">
          <thead><tr><th style="width:100px">ID</th><th>Factor</th><th>Benchmark</th><th style="text-align:right">Bull IC</th><th style="text-align:right">Bear IC</th><th style="text-align:right">Spread</th><th>Regime Behavior</th><th>Status</th><th style="width:80px">Duration</th><th style="width:140px">Created</th><th style="width:100px">Actions</th></tr></thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j.id)" class="clickable-row">
              <td class="mono job-id">{{ j.id }}</td>
              <td class="mono factor-name-cell">{{ j.factor_name }}</td>
              <td class="mono">{{ j.benchmark }}</td>
              <td class="mono perf-cell" :class="j.bull_ic > 0.03 ? 'positive' : j.bull_ic < -0.03 ? 'negative' : ''">{{ fmtPct(j.bull_ic) }}</td>
              <td class="mono perf-cell" :class="j.bear_ic > 0.03 ? 'positive' : j.bear_ic < -0.03 ? 'negative' : ''">{{ fmtPct(j.bear_ic) }}</td>
              <td class="mono perf-cell" :class="j.spread < 0.01 ? 'positive' : j.spread > 0.03 ? 'negative' : ''">{{ fmtPct(j.spread) }}</td>
              <td class="mono" :class="verdictClass(j.regime_verdict)">{{ verdictIcon(j.regime_verdict) }}</td>
              <td><span class="status-badge" :class="'status-' + j.status">{{ j.status }}</span></td>
              <td class="mono">{{ fmtDuration(j.duration_seconds) }}</td>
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
    </template>

    <!-- ═══ Create / Detail View ═══ -->
    <template v-if="currentView === 'create' || currentView === 'detail'">
      <div v-if="error" class="error-banner">{{ error }}</div>
      <div v-if="loading" class="loading-state"><div class="spinner"></div><p>Analyzing market regimes...</p></div>

      <template v-if="result && !loading">
        <!-- Chart -->
        <div class="card chart-card">
          <div id="regime-chart" style="height: 280px;"></div>
        </div>

        <!-- Regime Cards -->
        <div class="regime-cards">
          <div v-for="reg in regimeLabels" :key="reg.key" class="regime-card" :class="'regime-' + reg.key">
            <div class="regime-header">
              <span class="regime-icon">{{ reg.icon }}</span>
              <span class="regime-title">{{ reg.label }}</span>
            </div>
            <div class="regime-desc">{{ reg.desc }}</div>
            <div class="regime-metrics">
              <div class="regime-metric">
                <span class="metric-label">N Days</span>
                <span class="metric-value mono">{{ result[reg.key]?.n_days || '—' }}</span>
              </div>
              <div class="regime-metric">
                <span class="metric-label">IC Mean</span>
                <span class="metric-value mono" :class="icClass(result[reg.key]?.ic_mean || 0)">{{ fmtPct(result[reg.key]?.ic_mean) }}</span>
              </div>
              <div class="regime-metric">
                <span class="metric-label">IC IR</span>
                <span class="metric-value mono">{{ result[reg.key]?.ic_ir?.toFixed(2) || '—' }}</span>
              </div>
              <div class="regime-metric">
                <span class="metric-label">Positive</span>
                <span class="metric-value mono">{{ fmtPct(result[reg.key]?.ic_positive_ratio) }}</span>
              </div>
            </div>
          </div>
        </div>

        <!-- Sensitivity -->
        <div class="card">
          <div class="card-title">Regime Sensitivity</div>
          <div class="sensitivity-summary">
            <p>
              <strong>{{ selectedFactor }}</strong> shows
              <span :class="result.bull?.ic_mean > result.bear?.ic_mean ? 'positive' : result.bull?.ic_mean < result.bear?.ic_mean ? 'negative' : ''">
                {{ regimeVerdictText(result) }}
              </span>
              behavior across market regimes.
            </p>
            <p class="detail">
              Bull IC: {{ fmtPct(result.bull?.ic_mean) }} vs Bear IC: {{ fmtPct(result.bear?.ic_mean) }}
              — spread: {{ fmtPct(Math.abs((result.bull?.ic_mean || 0) - (result.bear?.ic_mean || 0))) }}
            </p>
          </div>
        </div>
      </template>

      <template v-if="currentView === 'create' && !loading && !result">
        <div class="placeholder">
          <p>No regime analysis running. Select a factor from Screening to start.</p>
          <button class="btn btn-primary btn-sm" style="margin-top: 12px;" @click="router.push('/factor-screening')">→ Go to Screening</button>
        </div>
      </template>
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
.filter-row { display: flex; align-items: center; gap: 4px; }
.filter-label { font-size: 11px; color: var(--text2); }
.filter-btn { padding: 3px 8px; font-size: 10px; border: 1px solid var(--border); border-radius: 4px; background: var(--card); color: var(--text2); cursor: pointer; }
.filter-btn.active { background: var(--primary); color: white; border-color: var(--primary); }
.search-input { flex: 1; padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }

.table-card { overflow-x: auto; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.clickable-row { cursor: pointer; }
.clickable-row:hover td { background: var(--hover); }
.job-id { font-weight: 600; font-size: 10px; font-family: var(--mono); }
.factor-name-cell { max-width: 200px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.actions-cell { white-space: nowrap; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.btn-xs.btn-danger { background: var(--red); color: white; }
.btn-xs:hover { opacity: 0.85; }
.perf-cell { text-align: right; }

.status-badge { font-size: 10px; padding: 2px 8px; border-radius: 3px; color: white; text-transform: capitalize; }
.status-completed { background: var(--green); }
.status-failed { background: var(--red); }

/* Detail View */
.chart-card { padding: 0; margin-bottom: 12px; }
#regime-chart { padding: 10px; }

.regime-cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-bottom: 12px; }
.regime-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.regime-header { display: flex; align-items: center; gap: 6px; margin-bottom: 4px; }
.regime-icon { font-size: 16px; }
.regime-title { font-size: 13px; font-weight: 600; }
.regime-desc { font-size: 10px; color: var(--text2); margin-bottom: 10px; }
.regime-metrics { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
.regime-metric { text-align: center; padding: 6px; background: var(--bg); border-radius: 4px; }
.metric-label { font-size: 9px; color: var(--text2); text-transform: uppercase; display: block; }
.metric-value { font-size: 13px; font-weight: 600; display: block; margin-top: 2px; }

.sensitivity-summary { padding: 12px 16px; background: var(--bg); border-radius: 6px; font-size: 13px; }
.sensitivity-summary p { margin: 4px 0; }
.sensitivity-summary .detail { font-size: 12px; color: var(--text2); }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-title { font-size: 13px; font-weight: 600; }

.positive { color: #059669; }
.negative { color: #dc2626; }
.mono { font-family: var(--mono); }

.error-banner { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; }
.placeholder, .empty-state { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; }
.loading-state { text-align: center; padding: 60px; color: var(--text2); }
.loading { text-align: center; padding: 30px; color: var(--text2); }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
</style>
