<script setup lang="ts">
/**
 * Walk-Forward Validation — out-of-sample factor evaluation.
 * Pattern: List → [+ New] → Select Factor + Scheme → Run → View Results
 */
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { factorsApi, riskApi, analysisJobsApi } from '@/services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const route = useRoute()
const router = useRouter()

interface WFJob {
  id: string
  name: string
  factor: string
  scheme: string
  train_months: number
  test_months: number
  status: string
  is_ic: number | null
  oos_ic: number | null
  degradation: number | null
  duration_seconds: number
  created_at: string
}

const jobs = ref<WFJob[]>([])
const jobsLoading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')

async function loadJobs() {
  jobsLoading.value = true
  try {
    const resp = await analysisJobsApi.list('walk_forward') as any
    jobs.value = (resp.jobs || []).map((j: any) => {
      const r = j.result || {}
      return {
        id: j.id, name: j.name,
        factor: j.params?.factor_name || j.params?.factors?.[0] || '',
        scheme: j.params?.scheme || 'expanding',
        train_months: j.params?.train_months || 12,
        test_months: j.params?.test_months || 3,
        status: j.status,
        is_ic: r.is_ic_mean ?? null,
        oos_ic: r.oos_ic_mean ?? null,
        degradation: r.degradation ?? null,
        duration_seconds: j.duration_seconds || 0,
        created_at: j.created_at?.slice(0, 19).replace('T', ' ') || '',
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
    result = result.filter(j => j.name.toLowerCase().includes(q) || j.factor.toLowerCase().includes(q) || j.id.toLowerCase().includes(q))
  }
  return result
})

const stats = computed(() => ({
  total: jobs.value.length,
  completed: jobs.value.filter(j => j.status === 'completed').length,
  failed: jobs.value.filter(j => j.status === 'failed').length,
}))

function viewJob(id: string) { currentView.value = 'detail'; loadJobDetail(id) }
async function deleteJob(id: string) { if (!confirm('Delete?')) return; try { await analysisJobsApi.delete(id); await loadJobs() } catch(_e) { /* */ } }
async function rerunJob(job: WFJob) {
  try {
    const resp = await analysisJobsApi.rerun(job.id) as any
    loadJobDetail(resp.id)
  } catch(_e) { /* */ }
}

// ── Create / Detail ──
const currentView = ref<'list' | 'create' | 'detail'>('list')
const availableFactors = ref<any[]>([])
const selectedFactors = ref<string[]>([])
const factorSearch = ref('')
const result = ref<any>(null)
const running = ref(false)
const error = ref('')
const stockPool = ref('')
const pools = ref<any[]>([])
const scheme = ref('expanding')
const trainMonths = ref(12)
const testMonths = ref(3)
const embargoDays = ref(5)

let wfChart: echarts.ECharts | null = null

const filteredFactors = computed(() => {
  if (!factorSearch.value) return availableFactors.value
  const q = factorSearch.value.toLowerCase()
  return availableFactors.value.filter(f => f.factor_name.toLowerCase().includes(q))
})

function toggleFactor(name: string) {
  const idx = selectedFactors.value.indexOf(name)
  if (idx >= 0) selectedFactors.value.splice(idx, 1)
  else selectedFactors.value = [name]  // only 1 factor for walk-forward
}

async function loadFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    availableFactors.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch(_e) { availableFactors.value = [] }
}

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch(_e) { /* */ }
}

async function runWalkForward() {
  if (selectedFactors.value.length < 1) { error.value = 'Select a factor'; return }
  running.value = true; error.value = ''; result.value = null
  disposeCharts()

  try {
    // Run for each selected factor (walk-forward is per-factor)
    const results: any[] = []
    for (const factor of selectedFactors.value) {
      const resp = await riskApi.walkForward({
        factor_name: factor,
        stock_pool: stockPool.value || '',
        scheme: scheme.value,
        train_months: trainMonths.value,
        test_months: testMonths.value,
        embargo_days: embargoDays.value,
      }) as any
      results.push({ factor, result: resp })
    }

    result.value = results[0]?.result
    const factor = selectedFactors.value[0]

    // Save job
    await analysisJobsApi.create({
      type: 'walk_forward',
      name: `Walk-Forward: ${selectedFactors.value.join(', ')} (${scheme.value})`,
      params: { factor_name: factor, scheme: scheme.value, train_months: trainMonths.value, test_months: testMonths.value, embargo_days: embargoDays.value, stock_pool: stockPool.value },
      result: result.value,
    })
    await loadJobs()

    await nextTick()
    setTimeout(renderChart, 100)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Walk-forward failed'
  } finally { running.value = false }
}

async function loadJobDetail(id: string) {
  try {
    const resp = await analysisJobsApi.get(id) as any
    selectedFactors.value = resp.params?.factors || [resp.params?.factor_name].filter(Boolean)
    stockPool.value = resp.params?.stock_pool || ''
    scheme.value = resp.params?.scheme || 'expanding'
    trainMonths.value = resp.params?.train_months || 12
    testMonths.value = resp.params?.test_months || 3
    embargoDays.value = resp.params?.embargo_days || 5
    running.value = false

    // Re-run for fresh result
    try {
      const factorResp = await riskApi.walkForward({
        factor_name: selectedFactors.value[0],
        stock_pool: stockPool.value || '',
        scheme: scheme.value,
        train_months: trainMonths.value,
        test_months: testMonths.value,
        embargo_days: embargoDays.value,
      }) as any
      result.value = factorResp
    } catch(_e) { result.value = resp.result }

    await nextTick()
    setTimeout(renderChart, 100)
  } catch(_e) { /* */ }
}

function renderChart() {
  const el = document.getElementById('wf-chart')
  if (!el || !result.value) return
  wfChart?.dispose()
  wfChart = echarts.init(el)

  const splits = result.value?.splits || []
  if (!splits.length) return

  const dates = splits.map((s: any, i: number) => `Split ${i + 1}`)
  const isData = splits.map((s: any) => +(s.is_ic_mean || 0).toFixed(4))
  const oosData = splits.map((s: any) => +(s.oos_ic_mean || 0).toFixed(4))

  wfChart.setOption({
    title: { text: `IS vs OOS IC by Split (${splits.length} splits)`, left: 'center', textStyle: { fontSize: 13, color: '#6b7280' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => {
      const i = arr[0]?.dataIndex
      const s = splits[i]
      return `<b>Split ${i + 1}</b><br/>IS IC: ${s.is_ic_mean?.toFixed(4)}<br/>OOS IC: ${s.oos_ic_mean?.toFixed(4)}<br/>Train: ${s.train_size || s.train_samples || '—'} / Test: ${s.test_size || s.test_samples || '—'}`
    }},
    grid: { top: 40, right: 16, bottom: 60, left: 60 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 10 } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#1e293b' } }, axisLabel: { color: '#94a3b8' } },
    series: [
      { name: 'IS IC', type: 'bar', data: isData, itemStyle: { color: '#3b82f6' }, barMaxWidth: 30 },
      { name: 'OOS IC', type: 'bar', data: oosData, itemStyle: { color: '#f59e0b' }, barMaxWidth: 30 },
    ],
  })
}

function disposeCharts() { wfChart?.dispose(); wfChart = null }
function handleResize() { wfChart?.resize() }

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }
function fmtDuration(s: number) { if (!s) return '—'; const m = Math.floor(s / 60); return m > 0 ? `${m}m ${s % 60}s` : `${s}s` }
function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function icClass(v: number) { return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : '' }

function backToList() { currentView.value = 'list'; disposeCharts() }

onMounted(async () => {
  await loadFactors(); await loadPools(); await loadJobs()
  const preFactors = route.query.factors as string
  if (preFactors) { selectedFactors.value = preFactors.split(',').map(s => s.trim()).filter(Boolean); currentView.value = 'create' }
  window.addEventListener('resize', handleResize)
})
onUnmounted(() => { disposeCharts(); window.removeEventListener('resize', handleResize) })
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Walk-Forward Validation</h2>
        <span class="stats">Out-of-sample factor evaluation via rolling/expanding window</span>
      </div>
      <div style="display: flex; gap: 8px;">
        <button v-if="currentView !== 'list'" class="btn btn-sm" @click="backToList">← Back</button>
        <button v-if="currentView === 'list'" class="btn btn-primary btn-sm" @click="currentView = 'create'">+ New Validation</button>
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
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search validations..." />
        <div class="filter-row">
          <span class="filter-label">Status:</span>
          <button class="filter-btn" :class="{ active: statusFilter === '' }" @click="statusFilter = ''">All</button>
          <button v-for="s in ['completed','failed']" :key="s" class="filter-btn" :class="{ active: statusFilter === s }" @click="statusFilter = statusFilter === s ? '' : s">{{ s }}</button>
        </div>
      </div>

      <div v-if="jobsLoading && jobs.length === 0" class="loading">Loading...</div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state"><p>No validations yet.</p></div>
      <div v-else class="card table-card">
        <table class="af">
          <thead><tr><th style="width:100px">ID</th><th>Factor</th><th>Scheme</th><th>Train/Test</th><th>IS IC</th><th>OOS IC</th><th>Decay</th><th>Status</th><th style="width:140px">Created</th><th style="width:120px">Actions</th></tr></thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j.id)" class="clickable-row">
              <td class="mono job-id">{{ j.id }}</td>
              <td class="mono">{{ j.factor }}</td>
              <td>{{ j.scheme }}</td>
              <td class="mono">{{ j.train_months }}/{{ j.test_months }}m</td>
              <td class="mono" :class="icClass(j.is_ic || 0)">{{ fmtPct(j.is_ic) }}</td>
              <td class="mono" :class="icClass(j.oos_ic || 0)">{{ fmtPct(j.oos_ic) }}</td>
              <td class="mono" :style="{ color: j.degradation != null && j.degradation < -0.01 ? '#dc2626' : undefined }">
                {{ j.degradation != null ? (j.degradation * 100).toFixed(2) + '%' : '—' }}
              </td>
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
    </template>

    <!-- ═══ Create / Detail View ═══ -->
    <template v-if="currentView === 'create' || currentView === 'detail'">
      <div v-if="error" class="error-banner">{{ error }}</div>
      <div v-if="running" class="loading-state"><div class="spinner"></div><p>Running walk-forward validation...</p></div>

      <template v-if="result && !running">
        <div class="card">
          <div class="card-header"><span class="card-title">Walk-Forward Results — {{ (result.splits || []).length }} Splits</span></div>
          <table class="af stat-table">
            <thead><tr><th>Split</th><th>IS IC Mean</th><th>OOS IC Mean</th><th>IS IR</th><th>OOS IR</th><th>Train Size</th><th>Test Size</th></tr></thead>
            <tbody>
              <tr v-for="(s, i) in (result.splits || [])" :key="i">
                <td class="mono">Split {{ i + 1 }}</td>
                <td class="mono" :class="icClass(s.is_ic_mean || 0)">{{ (s.is_ic_mean || 0).toFixed(4) }}</td>
                <td class="mono" :class="icClass(s.oos_ic_mean || 0)">{{ (s.oos_ic_mean || 0).toFixed(4) }}</td>
                <td class="mono">{{ (s.is_ir || 0).toFixed(3) }}</td>
                <td class="mono">{{ (s.oos_ir || 0).toFixed(3) }}</td>
                <td class="mono">{{ s.train_size ?? s.train_samples ?? '—' }}</td>
                <td class="mono">{{ s.test_size ?? s.test_samples ?? '—' }}</td>
              </tr>
            </tbody>
          </table>
          <div v-if="result.is_ic_mean != null" style="margin-top:12px;font-size:12px">
            <strong>Aggregate:</strong>
            IS IC: <span class="mono" :class="icClass(result.is_ic_mean || 0)">{{ fmtPct(result.is_ic_mean) }}</span> |
            OOS IC: <span class="mono" :class="icClass(result.oos_ic_mean || 0)">{{ fmtPct(result.oos_ic_mean) }}</span> |
            Degradation: <span class="mono">{{ (result.degradation != null ? (result.degradation * 100).toFixed(2) + '%' : '—') }}</span>
          </div>
        </div>

        <div class="chart-row">
          <div class="card chart-card"><div id="wf-chart" style="height: 300px;"></div></div>
        </div>
      </template>

      <template v-if="currentView === 'create' && !running && !result">
        <div class="layout">
          <div class="left-panel">
            <div class="card">
              <div class="card-header"><span class="card-title">Stock Pool</span></div>
              <select v-model="stockPool" class="input-full">
                <option value="">All Stocks</option>
                <option v-for="p in pools" :key="p.name" :value="p.name">{{ p.name }}</option>
              </select>
            </div>
            <div class="card">
              <div class="card-header"><span class="card-title">Scheme</span></div>
              <div class="scheme-options">
                <label v-for="s in ['expanding','rolling','purged_kfold']" :key="s" class="scheme-radio">
                  <input type="radio" v-model="scheme" :value="s" /> {{ s }}
                </label>
              </div>
            </div>
            <div class="card">
              <div class="card-header"><span class="card-title">Parameters</span></div>
              <label class="param-label">Train Months <input v-model.number="trainMonths" type="number" class="input-sm" /></label>
              <label class="param-label">Test Months <input v-model.number="testMonths" type="number" class="input-sm" /></label>
              <label class="param-label">Embargo Days <input v-model.number="embargoDays" type="number" class="input-sm" /></label>
            </div>
            <div class="card">
              <div class="card-header"><span class="card-title">Factor ({{ selectedFactors.length }}/1)</span></div>
              <input v-model="factorSearch" class="input-full" placeholder="Search..." />
              <div class="factor-list">
                <div v-for="f in filteredFactors" :key="f.factor_name"
                     class="factor-item" :class="{ selected: selectedFactors.includes(f.factor_name) }"
                     @click="toggleFactor(f.factor_name)">
                  <span class="factor-name">{{ f.factor_name }}</span>
                  <span class="factor-ic">{{ f.ic_mean != null ? (f.ic_mean * 100).toFixed(2) + '%' : '—' }}</span>
                </div>
              </div>
            </div>
            <button class="btn btn-primary" :disabled="running || selectedFactors.length < 1" @click="runWalkForward">
              {{ running ? 'Running...' : 'Run Validation' }}
            </button>
          </div>
          <div class="right-panel">
            <div class="card">
              <div class="card-header"><span class="card-title">Preview</span></div>
              <p v-if="selectedFactors.length === 0" class="empty-state">Select 1 factor</p>
              <div v-else class="preview-info">
                <p><strong>Factor:</strong> {{ selectedFactors[0] }}</p>
                <p><strong>Scheme:</strong> {{ scheme }}</p>
                <p><strong>Train/Test:</strong> {{ trainMonths }}m / {{ testMonths }}m</p>
                <p><strong>Embargo:</strong> {{ embargoDays }} days</p>
              </div>
            </div>
          </div>
        </div>
      </template>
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

.input-full { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.input-sm { width: 80px; padding: 4px 6px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 11px; }
.param-label { display: flex; justify-content: space-between; align-items: center; font-size: 11px; color: var(--text2); margin-bottom: 6px; }

.scheme-options { display: flex; gap: 8px; }
.scheme-radio { font-size: 12px; cursor: pointer; }

.factor-list { max-height: 250px; overflow-y: auto; }
.factor-item { display: flex; justify-content: space-between; padding: 5px 10px; font-size: 12px; border-radius: 4px; cursor: pointer; }
.factor-item:hover { background: var(--hover); }
.factor-item.selected { background: var(--selected-bg); border-left: 3px solid var(--primary); }
.factor-name { font-weight: 500; }
.factor-ic { font-size: 11px; color: var(--text2); }

.stat-table { width: 100%; border-collapse: collapse; font-size: 11px; }
.stat-table th { text-align: left; padding: 6px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.stat-table td { padding: 5px 8px; border-bottom: 1px solid var(--border); }

.chart-row { margin-top: 12px; }

.stats-row { display: flex; gap: 8px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; text-align: center; }
.stat-value { font-size: 22px; font-weight: 700; display: block; }
.stat-label { font-size: 11px; color: var(--text2); }

.toolbar { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; }
.filter-row { display: flex; align-items: center; gap: 4px; }
.filter-label { font-size: 11px; color: var(--text2); }
.filter-btn { padding: 3px 8px; font-size: 10px; border: 1px solid var(--border); border-radius: 4px; background: var(--card); color: var(--text2); cursor: pointer; }
.filter-btn.active { background: var(--primary); color: white; border-color: var(--primary); }
.search-input { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; }

.table-card { overflow-x: auto; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.clickable-row { cursor: pointer; }
.clickable-row:hover td { background: var(--hover); }
.job-id { font-weight: 600; font-size: 10px; font-family: var(--mono); }
.actions-cell { white-space: nowrap; }

.status-badge { font-size: 10px; padding: 2px 8px; border-radius: 3px; color: white; text-transform: capitalize; }
.status-completed { background: var(--green); }
.status-failed { background: var(--red); }
.status-pending { background: var(--amber); }

.positive { color: #059669; }
.negative { color: #dc2626; }

.error-banner { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; }
.placeholder, .empty-state { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; }
.loading-state { text-align: center; padding: 60px; color: var(--text2); }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

.preview-info { font-size: 12px; line-height: 2; }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.btn-xs.btn-danger { background: var(--red); color: white; }
.btn-xs:hover { opacity: 0.85; }
.loading { text-align: center; padding: 60px; color: var(--text2); }
</style>
