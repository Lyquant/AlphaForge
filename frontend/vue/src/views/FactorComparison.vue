<script setup lang="ts">
/**
 * Factor Comparison — history list + create new comparison.
 */
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { factorsApi, analysisJobsApi } from '@/services/factors'
import { useStatusColor, useFormatting } from '../composables'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'
import PageBreadcrumb from '@/components/PageBreadcrumb.vue'
import _DUMMY_RESEARCH_WORKFLOW from '@/components/ResearchWorkflowNav.vue'
import AnalysisQuickJump from '@/components/AnalysisQuickJump.vue'
import JobComparison from '@/components/JobComparison.vue'

const route = useRoute()
const router = useRouter()
const { statusColor } = useStatusColor()
const { fmtDuration } = useFormatting()

// ── Job List ──
interface ComparisonJob {
  id: string
  name: string
  status: string
  factor_count: number
  factors: string[]
  top_sharpe: number
  mean_ic: number
  duration_seconds: number
  created_at: string
  completed_at: string | null
  error: string | null
}

const jobs = ref<ComparisonJob[]>([])
const jobsLoading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')

async function loadJobs() {
  jobsLoading.value = true
  try {
    const resp = await analysisJobsApi.list('comparison') as any
    jobs.value = (resp.jobs || []).map((j: any) => {
      const stats = j.result?.stats || {}
      const icStats = j.result?.ic_stats || {}
      const sharpeVals = Object.values(stats).map((s: any) => s.ls_sharpe ?? 0).filter((v: number) => v !== 0)
      const icVals = Object.values(icStats).map((s: any) => s.ic_mean ?? 0)
      return {
        id: j.id, name: j.name, status: j.status,
        factor_count: j.params?.factors?.length || 0,
        factors: j.params?.factors || [],
        top_sharpe: sharpeVals.length ? Math.max(...sharpeVals) : 0,
        mean_ic: icVals.length ? icVals.reduce((a: number, b: number) => a + Math.abs(b), 0) / icVals.length : 0,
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

async function rerunJob(job: ComparisonJob) {
  try {
    const resp = await analysisJobsApi.rerun(job.id) as any
    loadJobDetail(resp.id)
  } catch(_e) { /* ignored */ }
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }

// ── Create / Detail ──
const currentView = ref<'list' | 'detail'>('list')
const availableFactors = ref<any[]>([])
const selectedFactors = ref<string[]>([])
const factorSearch = ref('')
const analyses = ref<Record<string, any>>({})
const loading = ref(false)
const error = ref('')

let icOverlayChart: echarts.ECharts | null = null
let navOverlayChart: echarts.ECharts | null = null

const filteredFactors = computed(() => {
  if (!factorSearch.value) return availableFactors.value
  const q = factorSearch.value.toLowerCase()
  return availableFactors.value.filter(f => f.factor_name.toLowerCase().includes(q))
})

function toggleFactor(name: string) {
  const idx = selectedFactors.value.indexOf(name)
  if (idx >= 0) selectedFactors.value.splice(idx, 1)
  else if (selectedFactors.value.length < 10) selectedFactors.value.push(name)
}

async function loadFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    availableFactors.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch(_e) { availableFactors.value = [] }
}

async function runComparison() {
  if (selectedFactors.value.length < 2) { error.value = 'Select at least 2 factors'; return }
  loading.value = true; error.value = ''; analyses.value = {}
  disposeCharts()

  const promises = selectedFactors.value.map(async (name) => {
    try {
      const resp = await factorsApi.analysis(name)
      return { name, result: resp as any, ok: true }
    } catch (e: any) {
      return { name, result: { error: e?.response?.data?.detail || 'Failed' }, ok: false }
    }
  })

  const results = await Promise.all(promises)
  for (const r of results) analyses.value[r.name] = r.result

  // Save job to history
  const successful = results.filter(r => r.ok).map(r => r.name)
  await analysisJobsApi.create({
    type: 'comparison',
    name: `Comparison: ${selectedFactors.value.join(', ')}`,
    params: { factors: selectedFactors.value },
    result: {
      stats: Object.fromEntries(successful.map(n => [n, analyses.value[n]?.stats || {}])),
      ic_stats: Object.fromEntries(successful.map(n => [n, analyses.value[n]?.ic_stats || {}])),
    },
  })
  await loadJobs()

  await nextTick()
  setTimeout(renderCharts, 100)
  loading.value = false
}

async function loadJobDetail(id: string) {
  try {
    const resp = await analysisJobsApi.get(id) as any
    selectedFactors.value = resp.params?.factors || []
    // Use saved result
    analyses.value = resp.result?.ic_stats || {}
    loading.value = false
    await nextTick()
    setTimeout(renderCharts, 100)
  } catch(_e) { /* ignored */ }
}

function renderCharts() { renderICOverlay(); renderNAVOverlay() }

const COLORS = ['#3b82f6', '#059669', '#f59e0b', '#ef4444', '#8b5cf6']

function renderICOverlay() {
  const el = document.getElementById('ic-overlay-chart')
  if (!el) return
  icOverlayChart?.dispose()
  icOverlayChart = echarts.init(el)

  const series = selectedFactors.value.map((name, i) => {
    const a = analyses.value[name]
    if (!a || a.error || !a.ic_series) return null
    const data = a.ic_series.slice(-60)
    return { name, type: 'line' as const, data: data.map((d: any) => +(d.ic * 100).toFixed(2)), smooth: true, showSymbol: false, lineStyle: { width: 2, color: COLORS[i % COLORS.length] } }
  }).filter(Boolean)

  const firstData = selectedFactors.value.map(n => analyses.value[n]?.ic_series?.slice(-60)).find((d: any) => d?.length)?.map((d: any) => d.date.slice(5, 10)) || []

  icOverlayChart.setOption({
    title: { text: 'IC Time Series (Overlay)', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 28, right: 20, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: firstData, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => v.toFixed(0) + '%' } },
    tooltip: { trigger: 'axis' }, legend: { top: 0, textStyle: { fontSize: 10 } },
    series: series as any[],
  })
}

function renderNAVOverlay() {
  const el = document.getElementById('nav-overlay-chart')
  if (!el) return
  navOverlayChart?.dispose()
  navOverlayChart = echarts.init(el)

  const series = selectedFactors.value.map((name, i) => {
    const a = analyses.value[name]
    if (!a || a.error || !a.ls_cumulative) return null
    const data = a.ls_cumulative
    const step = Math.max(1, Math.floor(data.length / 80))
    const sampled = data.filter((_: any, j: number) => j % step === 0)
    return { name, type: 'line' as const, data: sampled.map((d: any) => d.cumulative), smooth: true, showSymbol: false, lineStyle: { width: 2, color: COLORS[i % COLORS.length] } }
  }).filter(Boolean)

  const firstData = selectedFactors.value.map(n => analyses.value[n]?.ls_cumulative).find((d: any) => d?.length)
  const dates = firstData ? firstData.filter((_: any, j: number) => j % Math.max(1, Math.floor(firstData.length / 80)) === 0).map((d: any) => d.date.slice(5, 10)) : []

  navOverlayChart.setOption({
    title: { text: 'Long-Short Cumulative Return', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 28, right: 20, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => (v * 100).toFixed(0) + '%' } },
    tooltip: { trigger: 'axis' }, legend: { top: 0, textStyle: { fontSize: 10 } },
    series: series as any[],
  })
}

function disposeCharts() { icOverlayChart?.dispose(); icOverlayChart = null; navOverlayChart?.dispose(); navOverlayChart = null }
function handleResize() { icOverlayChart?.resize(); navOverlayChart?.resize() }

function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function icClass(v: number | null) { if (v == null) return ''; return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : '' }

function backToList() { currentView.value = 'list'; disposeCharts() }
function startNewComparison() { currentView.value = 'create'; selectedFactors.value = [] }

onMounted(async () => {
  await loadFactors()
  await loadJobs()
  const preFactors = route.query.factors as string
  if (preFactors) {
    selectedFactors.value = preFactors.split(',').map(s => s.trim()).filter(Boolean)
    currentView.value = 'create'
    // Auto-run comparison when factors are passed from Screening
    runComparison()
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
        <h2>Factor Comparison</h2>
        <span class="stats">Compare 2-10 factors side by side</span>
      </div>
      <div style="display: flex; gap: 8px;">
        <JobComparison type="comparison" />
        <button v-if="currentView === 'list'" class="btn btn-primary btn-sm" @click="startNewComparison">+ New Comparison</button>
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
      <div v-else-if="filteredJobs.length === 0 && jobs.length === 0" class="empty-state"><p>No comparisons yet. Click "+ New Comparison" to start.</p></div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state">No matching comparisons.</div>
      <div v-else class="card table-card">
        <table class="af">
          <thead><tr><th style="width:100px">ID</th><th>Name</th><th>Factors</th><th style="text-align:right">Top Sharpe</th><th style="text-align:right">Mean |IC|</th><th>Status</th><th style="width:80px">Duration</th><th style="width:140px">Created</th><th style="width:100px">Actions</th></tr></thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j.id)" class="clickable-row">
              <td class="mono job-id">{{ j.id }}</td>
              <td class="job-name">{{ j.name }}</td>
              <td><span class="badge pool-badge">{{ j.factor_count }}</span></td>
              <td class="mono perf-cell" :class="j.top_sharpe >= 1 ? 'positive' : ''">{{ j.top_sharpe.toFixed(2) }}</td>
              <td class="mono perf-cell" :class="j.mean_ic >= 0.03 ? 'positive' : ''">{{ (j.mean_ic * 100).toFixed(2) }}%</td>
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
      <div v-if="loading" class="loading-state"><div class="spinner"></div><p>Loading factor analyses...</p></div>

      <!-- Results -->
      <template v-if="Object.keys(analyses).length > 0 && !loading">
        <div class="card">
          <div class="card-header"><span class="card-title">Statistics Comparison</span></div>
          <table class="af compare-table">
            <thead><tr><th>Metric</th><th v-for="name in selectedFactors" :key="name" class="mono">{{ name }}</th></tr></thead>
            <tbody>
              <tr><td class="label">IC Mean</td><td v-for="n in selectedFactors" :key="n" class="mono" :class="icClass(analyses[n]?.ic_stats?.ic_mean)">{{ fmtPct(analyses[n]?.ic_stats?.ic_mean) }}</td></tr>
              <tr><td class="label">IC IR</td><td v-for="n in selectedFactors" :key="n" class="mono">{{ analyses[n]?.ic_stats?.ic_ir?.toFixed(2) ?? '—' }}</td></tr>
              <tr><td class="label">Hit Rate</td><td v-for="n in selectedFactors" :key="n" class="mono">{{ analyses[n]?.ic_stats?.ic_positive_ratio != null ? (analyses[n].ic_stats.ic_positive_ratio * 100).toFixed(1) + '%' : '—' }}</td></tr>
              <tr><td class="label">Score</td><td v-for="n in selectedFactors" :key="n" class="mono">{{ analyses[n]?.ic_stats?.quality_score?.toFixed(1) ?? '—' }}</td></tr>
              <tr><td class="label">LS Annual</td><td v-for="n in selectedFactors" :key="n" class="mono">{{ analyses[n]?.stats?.ls_annualized != null ? fmtPct(analyses[n].stats.ls_annualized) : '—' }}</td></tr>
              <tr><td class="label">LS Sharpe</td><td v-for="n in selectedFactors" :key="n" class="mono">{{ analyses[n]?.stats?.ls_sharpe?.toFixed(2) ?? '—' }}</td></tr>
              <tr><td class="label">Max DD</td><td v-for="n in selectedFactors" :key="n" class="mono negative">{{ analyses[n]?.stats?.max_drawdown != null ? (analyses[n].stats.max_drawdown * 100).toFixed(2) + '%' : '—' }}</td></tr>
            </tbody>
          </table>
        </div>

        <div class="chart-row">
          <div class="card chart-card"><div id="ic-overlay-chart" style="height: 240px;"></div></div>
          <div class="card chart-card"><div id="nav-overlay-chart" style="height: 240px;"></div></div>
        </div>

        <AnalysisQuickJump :factors="selectedFactors" />
      </template>

      <!-- Create mode: factor selector -->
      <div v-if="!loading && Object.keys(analyses).length === 0 && currentView === 'create'" class="create-mode">
        <div class="layout">
          <div class="left-panel">
            <div class="card">
              <div class="card-header"><span class="card-title">Select 2-10 Factors ({{ selectedFactors.length }})</span></div>
              <input v-model="factorSearch" class="search-input" placeholder="Search factors..." />
              <div class="factor-list">
                <div v-for="f in filteredFactors" :key="f.factor_name"
                     class="factor-item" :class="{ selected: selectedFactors.includes(f.factor_name) }"
                     @click="toggleFactor(f.factor_name)">
                  <span class="factor-name">{{ f.factor_name }}</span>
                  <span class="factor-ic" :class="icClass(f.ic_mean)">{{ fmtPct(f.ic_mean) }}</span>
                </div>
                <div v-if="filteredFactors.length === 0" class="empty-list">No factors with IC data.</div>
              </div>
            </div>
            <div v-if="selectedFactors.length > 0" class="selected-tags">
              <span v-for="sf in selectedFactors" :key="sf" class="selected-tag">{{ sf }}</span>
            </div>
            <button class="btn btn-primary" :disabled="selectedFactors.length < 2" @click="runComparison">
              {{ selectedFactors.length < 2 ? 'Select 2+ factors' : '▶ Run Comparison' }}
            </button>
          </div>

          <div class="right-panel">
            <div class="placeholder">
              <p>Select 2-10 factors to compare side by side.</p>
              <p class="hint" style="margin-top:8px">Comparison overlays IC time series, NAV curves, and a statistics table for each factor.</p>
            </div>
          </div>
        </div>
      </div>

      <!-- Detail view: no results yet -->
      <div v-if="!loading && Object.keys(analyses).length === 0 && currentView === 'detail'" class="placeholder">
        <p>No comparison data for this job.</p>
        <button class="btn btn-sm" @click="backToList">← Back to List</button>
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

.compare-table { width: 100%; border-collapse: collapse; font-size: 11px; }
.compare-table th { text-align: left; padding: 6px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.compare-table td { padding: 5px 8px; border-bottom: 1px solid var(--border); }
.compare-table td.label { color: var(--text2); font-size: 11px; font-weight: 500; }

.chart-row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.chart-card { }

/* List View Styles */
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
.status-pending { background: var(--amber); }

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

.selected-tags { display: flex; flex-wrap: wrap; gap: 4px; }
.selected-tag { font-size: 10px; padding: 2px 6px; background: var(--selected-bg); border-left: 2px solid var(--primary); border-radius: 3px; font-family: var(--mono); }
</style>
