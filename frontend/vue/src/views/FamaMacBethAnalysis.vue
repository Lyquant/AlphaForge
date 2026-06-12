<script setup lang="ts">
/**
 * Fama-MacBeth Analysis — history list + create new regression.
 * Pattern: List → [+ New] → Select Factors → Run → View Results
 */
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { factorsApi, advancedAnalysisApi, analysisJobsApi } from '@/services/factors'
import { useStatusColor, useFormatting } from '../composables'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'
import PageBreadcrumb from '@/components/PageBreadcrumb.vue'
import _DUMMY_RESEARCH_WORKFLOW from '@/components/ResearchWorkflowNav.vue'
import AnalysisQuickJump from '@/components/AnalysisQuickJump.vue'

const route = useRoute()
const router = useRouter()
const { statusColor } = useStatusColor()
const { fmtDuration } = useFormatting()

// ── Job List ──
interface FamaJob {
  id: string
  name: string
  status: string
  factor_count: number
  factors: string[]
  n_periods: number
  sig_factors: number
  r_squared: number
  duration_seconds: number
  created_at: string
  completed_at: string | null
  error: string | null
}

const jobs = ref<FamaJob[]>([])
const jobsLoading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')

async function loadJobs() {
  jobsLoading.value = true
  try {
    const resp = await analysisJobsApi.list('fama_macbeth') as any
    jobs.value = (resp.jobs || []).map((j: any) => {
      const r = j.result || {}
      const sigs = r.significant || {}
      const sigCount = Object.values(sigs).filter(Boolean).length
      return {
        id: j.id, name: j.name, status: j.status,
        factor_count: j.params?.factors?.length || 0,
        factors: j.params?.factors || [],
        n_periods: r.n_periods || 0,
        sig_factors: sigCount,
        r_squared: r.r_squared ?? 0,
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
    result = result.filter(j =>
      j.name.toLowerCase().includes(q) || j.id.toLowerCase().includes(q)
      || j.factors.some((f: string) => f.toLowerCase().includes(q))
    )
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

async function rerunJob(job: FamaJob) {
  try {
    const resp = await analysisJobsApi.rerun(job.id) as any
    loadJobDetail(resp.id)
  } catch(_e) { /* ignored */ }
}

// ── Create / Detail ──
const currentView = ref<'list' | 'detail'>('list')
const availableFactors = ref<any[]>([])
const selectedFactors = ref<string[]>([])
const factorSearch = ref('')
const result = ref<any>(null)
const loading = ref(false)
const error = ref('')
const stockPool = ref('')
const pools = ref<any[]>([])

let famaChart: echarts.ECharts | null = null

const filteredFactors = computed(() => {
  if (!factorSearch.value) return availableFactors.value
  const q = factorSearch.value.toLowerCase()
  return availableFactors.value.filter(f => f.factor_name.toLowerCase().includes(q))
})

function toggleFactor(name: string) {
  const idx = selectedFactors.value.indexOf(name)
  if (idx >= 0) selectedFactors.value.splice(idx, 1)
  else selectedFactors.value.push(name)
}

async function loadFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    availableFactors.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch(_e) { availableFactors.value = [] }
}

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch(_e) { /* ignored */ }
}

async function runRegression() {
  if (selectedFactors.value.length < 2) { error.value = 'Select at least 2 factors'; return }
  loading.value = true; error.value = ''; result.value = null
  disposeCharts()

  try {
    const resp = await advancedAnalysisApi.famaMacbeth({
      factors: selectedFactors.value,
      stock_pool: stockPool.value || undefined,
      winsorize_pct: 1.0,
    }) as any
    result.value = resp

    // Save job to history
    await analysisJobsApi.create({
      type: 'fama_macbeth',
      name: `Fama-MacBeth: ${selectedFactors.value.join(', ')}`,
      params: { factors: selectedFactors.value, stock_pool: stockPool.value },
      result: resp,
    })
    await loadJobs()

    await nextTick()
    setTimeout(renderChart, 100)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Fama-MacBeth failed'
  } finally { loading.value = false }
}

async function loadJobDetail(id: string) {
  try {
    const resp = await analysisJobsApi.get(id) as any
    selectedFactors.value = resp.params?.factors || []
    stockPool.value = resp.params?.stock_pool || ''
    result.value = resp.result || null
    loading.value = false
    await nextTick()
    setTimeout(renderChart, 100)
  } catch(_e) { /* ignored */ }
}

function renderChart() {
  const el = document.getElementById('fama-chart')
  if (!el || !result.value) return
  famaChart?.dispose()
  famaChart = echarts.init(el)
  const r = result.value
  const names = r.factor_names || []
  const coeffs = names.map((n: string) => r.mean_coefficients?.[n] ?? 0)
  const tstats = names.map((n: string) => r.t_statistics?.[n] ?? 0)
  const colors = tstats.map((t: number) => Math.abs(t) > 1.96 ? '#059669' : '#f59e0b')

  famaChart.setOption({
    title: { text: `Fama-MacBeth Regression (n=${r.n_periods} periods)`, textStyle: { fontSize: 13, color: '#6b7280' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => {
      const i = arr[0]?.dataIndex
      return `<b>${names[i]}</b><br/>Coeff: ${coeffs[i]?.toFixed(6)}<br/>t-stat: ${tstats[i]?.toFixed(2)}<br/>${Math.abs(tstats[i]) > 1.96 ? '✅ Significant' : '⚠️ Not significant'}`
    }},
    grid: { top: 40, right: 16, bottom: 60, left: 60 },
    xAxis: { type: 'category', data: names, axisLabel: { fontSize: 10, rotate: 30, color: '#94a3b8' } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#1e293b' } }, axisLabel: { color: '#94a3b8' } },
    series: [
      { name: 'Coefficient', type: 'bar', data: coeffs, itemStyle: { color: (p: any) => colors[p.dataIndex] }, barMaxWidth: 40 },
      { name: 't-stat', type: 'line', data: tstats, itemStyle: { color: '#3b82f6' }, lineStyle: { width: 2, type: 'dashed' }, symbolSize: 6 },
    ],
  })
}

function disposeCharts() { famaChart?.dispose(); famaChart = null }
function handleResize() { famaChart?.resize() }

function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }

function backToList() { currentView.value = 'list'; disposeCharts() }

onMounted(async () => {
  await loadFactors()
  await loadPools()
  await loadJobs()
  const preFactors = route.query.factors as string
  if (preFactors) {
    selectedFactors.value = preFactors.split(',').map(s => s.trim()).filter(Boolean)
    currentView.value = 'create'
    // Auto-run regression when factors are passed from Screening
    runRegression()
  }
  window.addEventListener('resize', handleResize)
})
onUnmounted(() => { disposeCharts(); window.removeEventListener('resize', handleResize) })
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <PageBreadcrumb />
    <div class="page-header">
      <div>
        <h2>Fama-MacBeth Regression</h2>
        <span class="stats">Two-pass cross-sectional regression for multi-factor analysis</span>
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
      <div v-else-if="filteredJobs.length === 0 && jobs.length === 0" class="empty-state"><p>No regressions yet. Click "+ New Regression" to start.</p></div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state">No matching analyses.</div>
      <div v-else class="card table-card">
        <table class="af">
          <thead><tr><th style="width:100px">ID</th><th>Name</th><th>Factors</th><th style="text-align:right">Periods</th><th style="text-align:right">Sig Factors</th><th>R²</th><th>Status</th><th style="width:80px">Duration</th><th style="width:140px">Created</th><th style="width:100px">Actions</th></tr></thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j.id)" class="clickable-row">
              <td class="mono job-id">{{ j.id }}</td>
              <td class="job-name">{{ j.name }}</td>
              <td><span class="badge pool-badge">{{ j.factor_count }}</span></td>
              <td class="mono perf-cell">{{ j.n_periods || '—' }}</td>
              <td class="mono perf-cell" :class="j.sig_factors > 0 ? 'positive' : ''">{{ j.sig_factors }}/{{ j.factor_count }}</td>
              <td class="mono perf-cell">{{ j.r_squared ? j.r_squared.toFixed(4) : '—' }}</td>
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
      <div v-if="loading" class="loading-state"><div class="spinner"></div><p>Running Fama-MacBeth regression...</p></div>

      <template v-if="result && !loading">
        <div class="card">
          <div class="card-header"><span class="card-title">Fama-MacBeth Results — {{ result.factor_names?.length || 0 }} Factors, {{ result.n_periods }} Periods</span></div>
          <table class="af stat-table">
            <thead><tr><th>Factor</th><th>Mean Coeff</th><th>SE</th><th>t-stat</th><th>p-value</th><th>Significant</th></tr></thead>
            <tbody>
              <tr v-for="n in result.factor_names" :key="n">
                <td class="mono">{{ n }}</td>
                <td class="mono">{{ (result.mean_coefficients?.[n] ?? 0).toFixed(6) }}</td>
                <td class="mono">{{ (result.se_coefficients?.[n] ?? 0).toFixed(6) }}</td>
                <td class="mono" :style="{ color: Math.abs(result.t_statistics?.[n] ?? 0) > 1.96 ? '#059669' : '#f59e0b' }">
                  {{ (result.t_statistics?.[n] ?? 0).toFixed(2) }}
                </td>
                <td class="mono">{{ (result.p_values?.[n] ?? 1).toFixed(4) }}</td>
                <td>{{ result.significant?.[n] ? '✅ Yes' : '❌ No' }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="chart-row">
          <div class="card chart-card"><div id="fama-chart" style="height: 320px;"></div></div>
        </div>

        <AnalysisQuickJump :factors="selectedFactors.length > 0 ? selectedFactors : (result?.factor_names || [])" />
      </template>

      <div v-if="currentView === 'create' && !loading && !result" class="placeholder">
        <p>No regression running. Select factors from Screening to start.</p>
        <button class="btn btn-primary btn-sm" style="margin-top: 12px;" @click="router.push('/factor-screening')">→ Go to Screening</button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }

.layout { display: grid; grid-template-columns: 300px 1fr; gap: 16px; align-items: start; }
.left-panel { display: flex; flex-direction: column; gap: 12px; position: sticky; top: 16px; }
.right-panel { display: flex; flex-direction: column; gap: 12px; min-width: 0; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-title { font-size: 13px; font-weight: 600; }
.badge { font-size: 11px; padding: 1px 8px; background: var(--primary); color: white; border-radius: 10px; font-weight: 600; }

.pool-select { width: 100%; padding: 6px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 12px; }

.search-input { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; margin-bottom: 8px; box-sizing: border-box; }
.factor-list { max-height: 300px; overflow-y: auto; }
.factor-item { display: flex; justify-content: space-between; align-items: center; padding: 5px 10px; font-size: 12px; border-radius: 4px; cursor: pointer; border: 1px solid transparent; }
.factor-item:hover { background: var(--hover); }
.factor-item.selected { background: var(--selected-bg); border-left: 3px solid var(--primary); }
.factor-name { font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 170px; }
.factor-ic { color: var(--text2); font-family: var(--mono); font-size: 11px; min-width: 45px; text-align: right; }

.selected-item { display: flex; justify-content: space-between; align-items: center; padding: 4px 8px; margin-bottom: 2px; border-radius: 4px; background: var(--bg); font-size: 12px; }
.sel-name { font-weight: 500; font-family: var(--mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 200px; }
.sel-remove { cursor: pointer; color: var(--text2); font-size: 14px; padding: 0 4px; }
.sel-remove:hover { color: #dc2626; }

.stat-table { width: 100%; border-collapse: collapse; font-size: 11px; }
.stat-table th { text-align: left; padding: 6px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.stat-table td { padding: 5px 8px; border-bottom: 1px solid var(--border); }

.chart-row { display: grid; gap: 12px; margin-top: 12px; }
.chart-card { }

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

.status-badge { font-size: 10px; padding: 2px 8px; border-radius: 3px; color: white; text-transform: capitalize; }
.status-completed { background: var(--green); }
.status-failed { background: var(--red); }

.perf-cell { text-align: right; font-size: 10px; }

.positive { color: #059669; }
.negative { color: #dc2626; }

.error-banner { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; }
.placeholder, .empty-state { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; }
.loading-state { text-align: center; padding: 60px; color: var(--text2); }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
</style>
