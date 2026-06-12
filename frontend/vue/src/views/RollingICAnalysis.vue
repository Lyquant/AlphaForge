<script setup lang="ts">
/**
 * Rolling IC Analysis — history list + create new rolling IC analysis.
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
interface RollingICJob {
  id: string
  name: string
  status: string
  factor_name: string
  window: number
  trend: string
  n_windows: number
  last_ic_mean: number
  duration_seconds: number
  created_at: string
  completed_at: string | null
  error: string | null
}

const jobs = ref<RollingICJob[]>([])
const jobsLoading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')

async function loadJobs() {
  jobsLoading.value = true
  try {
    const resp = await analysisJobsApi.list('rolling_ic') as any
    jobs.value = (resp.jobs || []).map((j: any) => {
      const r = j.result || {}
      const windows = r.windows || []
      const last = windows[windows.length - 1] || {}
      return {
        id: j.id, name: j.name, status: j.status,
        factor_name: j.params?.factor_name || '',
        window: j.params?.window || 60,
        trend: r.trend || 'unknown',
        n_windows: windows.length,
        last_ic_mean: last.ic_mean ?? 0,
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

async function rerunJob(job: RollingICJob) {
  try {
    selectedFactor.value = job.factor_name
    window.value = job.window
    currentView.value = 'create'
    runRollingIC()
  } catch(_e) { /* ignored */ }
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }
function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function trendIcon(t: string) {
  return { improving: '📈', declining: '📉', stable: '➡️', insufficient_data: '⚠️', unknown: '❓' }[t] || '❓'
}
function trendClass(t: string) {
  return { improving: 'positive', declining: 'negative', stable: '', insufficient_data: '', unknown: '' }[t] || ''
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
const window = ref(60)
const step = ref(20)

let chart: echarts.ECharts | null = null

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

async function runRollingIC() {
  if (!selectedFactor.value) { error.value = 'Select a factor'; return }
  loading.value = true; error.value = ''; result.value = null
  chart?.dispose()

  try {
    const resp = await advancedAnalysisApi.rollingIC(selectedFactor.value, {
      stock_pool: stockPool.value || undefined,
      window: window.value,
      step: step.value,
    }) as any
    result.value = resp

    // Save job to history
    await analysisJobsApi.create({
      type: 'rolling_ic',
      name: `Rolling IC: ${selectedFactor.value} (w=${window.value})`,
      params: { factor_name: selectedFactor.value, stock_pool: stockPool.value, window: window.value, step: step.value },
      result: resp,
    })
    await loadJobs()

    await nextTick()
    setTimeout(renderChart, 100)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Rolling IC analysis failed'
  } finally { loading.value = false }
}

async function loadJobDetail(id: string) {
  try {
    const resp = await analysisJobsApi.get(id) as any
    selectedFactor.value = resp.params?.factor_name || ''
    stockPool.value = resp.params?.stock_pool || ''
    window.value = resp.params?.window || 60
    step.value = resp.params?.step || 20
    // Use saved result instead of re-running
    result.value = resp.result || null
    loading.value = false
    await nextTick()
    setTimeout(renderChart, 100)
  } catch(_e) { /* ignored */ }
}

function renderChart() {
  const el = document.getElementById('rolling-ic-chart')
  if (!el || !result.value?.windows?.length) return
  chart?.dispose()
  chart = echarts.init(el)

  const windows = result.value.windows
  const labels = windows.map((w: any) => w.start_date?.slice(5, 10) || '')
  const icMean = windows.map((w: any) => +(w.ic_mean * 100).toFixed(2))

  chart.setOption({
    grid: { top: 28, right: 16, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: labels, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', axisLabel: { fontSize: 9, formatter: (v: number) => v.toFixed(1) + '%' }, splitLine: { lineStyle: { color: '#1e293b' } } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => `${arr[0]?.name}<br/>IC: ${arr[0]?.value?.toFixed(2)}%` },
    series: [{ type: 'bar', data: icMean, barMaxWidth: 10, itemStyle: { color: (p: any) => p.value > 0 ? '#059669' : '#dc2626' } }],
  })
}

function disposeCharts() { chart?.dispose(); chart = null }
function handleResize() { chart?.resize() }

function backToList() { currentView.value = 'list'; disposeCharts() }

onMounted(async () => {
  await loadFactors()
  await loadPools()
  await loadJobs()
  const preFactor = route.query.factor as string
  if (preFactor) {
    selectedFactor.value = preFactor
    currentView.value = 'create'
    runRollingIC()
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
        <h2>Rolling IC Analysis</h2>
        <span class="stats">Track factor IC stability over rolling windows</span>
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
      <div v-else-if="filteredJobs.length === 0 && jobs.length === 0" class="empty-state"><p>No rolling IC analyses yet. Select a factor from Screening to start.</p></div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state">No matching analyses.</div>
      <div v-else class="card table-card">
        <table class="af">
          <thead><tr><th style="width:100px">ID</th><th>Factor</th><th>Window</th><th>Windows</th><th>Trend</th><th style="text-align:right">Last IC</th><th>Status</th><th style="width:80px">Duration</th><th style="width:140px">Created</th><th style="width:100px">Actions</th></tr></thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j.id)" class="clickable-row">
              <td class="mono job-id">{{ j.id }}</td>
              <td class="mono factor-name-cell">{{ j.factor_name }}</td>
              <td class="mono">{{ j.window }}</td>
              <td class="mono">{{ j.n_windows }}</td>
              <td class="mono" :class="trendClass(j.trend)">{{ trendIcon(j.trend) }} {{ j.trend }}</td>
              <td class="mono perf-cell" :class="j.last_ic_mean > 0.03 ? 'positive' : j.last_ic_mean < -0.03 ? 'negative' : ''">{{ fmtPct(j.last_ic_mean) }}</td>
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
      <div v-if="loading" class="loading-state"><div class="spinner"></div><p>Computing rolling IC...</p></div>

      <template v-if="result && !loading">
        <!-- Trend Banner -->
        <div class="trend-banner" :class="'trend-' + result.trend">
          <span class="trend-icon">{{ trendIcon(result.trend) }} {{ result.trend }}</span>
          <span class="trend-info">{{ result.n_windows }} windows · window={{ window }} · step={{ step }}</span>
        </div>

        <!-- Chart -->
        <div class="card chart-card">
          <div id="rolling-ic-chart" style="height: 260px;"></div>
        </div>

        <!-- Windows Table -->
        <div class="card">
          <div class="card-header"><span class="card-title">Window Details ({{ result.windows.length }})</span></div>
          <div class="window-table-wrap">
            <table class="af">
              <thead>
                <tr><th>Start</th><th>End</th><th>IC Mean</th><th>IC Std</th><th>IC IR</th><th>IC Positive</th><th>N Dates</th></tr>
              </thead>
              <tbody>
                <tr v-for="w in result.windows" :key="w.start_date">
                  <td class="mono">{{ w.start_date?.slice(5, 10) || '—' }}</td>
                  <td class="mono">{{ w.end_date?.slice(5, 10) || '—' }}</td>
                  <td class="mono" :class="w.ic_mean > 0.03 ? 'positive' : w.ic_mean < -0.03 ? 'negative' : ''">{{ w.ic_mean.toFixed(4) }}</td>
                  <td class="mono">{{ w.ic_std?.toFixed(4) || '—' }}</td>
                  <td class="mono" :class="w.ic_ir > 0.3 ? 'positive' : w.ic_ir < -0.3 ? 'negative' : ''">{{ w.ic_ir?.toFixed(3) || '—' }}</td>
                  <td class="mono">{{ (w.ic_positive_ratio * 100)?.toFixed(1) || '—' }}%</td>
                  <td class="mono">{{ w.n_dates }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </template>

      <template v-if="currentView === 'create' && !loading && !result">
        <div class="placeholder">
          <p>No rolling IC running. Select a factor from Screening to start.</p>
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
.trend-banner { display: flex; align-items: center; gap: 8px; padding: 8px 14px; border-radius: 6px; font-size: 13px; margin-bottom: 12px; }
.trend-stable { background: rgba(59,130,246,0.1); border: 1px solid rgba(59,130,246,0.2); }
.trend-improving { background: rgba(5,150,105,0.1); border: 1px solid rgba(5,150,105,0.2); }
.trend-declining { background: rgba(220,38,38,0.1); border: 1px solid rgba(220,38,38,0.2); }
.trend-insufficient_data { background: rgba(107,114,128,0.1); border: 1px solid rgba(107,114,128,0.2); }
.trend-unknown { background: rgba(107,114,128,0.1); border: 1px solid rgba(107,114,128,0.2); }
.trend-info { font-size: 11px; color: var(--text2); }

.chart-card { padding: 0; margin-bottom: 12px; }
#rolling-ic-chart { padding: 10px; }

.window-table-wrap { overflow-x: auto; max-height: 400px; overflow-y: auto; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-title { font-size: 13px; font-weight: 600; }

.positive { color: #059669; }
.negative { color: #dc2626; }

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
