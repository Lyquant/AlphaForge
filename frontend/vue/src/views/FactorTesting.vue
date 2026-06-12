<script setup lang="ts">
/**
 * Factor Testing — run IC evaluations on factor candidates.
 * Pattern: List → [+ New] → Select Factors → Run → View Results
 */
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { factorsApi, factorTestingApi } from '@/services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'
import PageBreadcrumb from '@/components/PageBreadcrumb.vue'
import _DUMMY_RESEARCH_WORKFLOW from '@/components/ResearchWorkflowNav.vue'
import AnalysisQuickJump from '@/components/AnalysisQuickJump.vue'

const route = useRoute()
const router = useRouter()

interface TestJob {
  id: string
  factors: string[]
  stock_pool: string
  benchmark: string
  status: string
  progress: number
  metrics: any[]
  mean_ic: number
  top_ir: number
  error: string
  created_at: string
  completed_at: string | null
}

const jobs = ref<TestJob[]>([])
const loading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')

async function loadJobs() {
  loading.value = true
  try {
    const resp = await factorTestingApi.list(statusFilter.value || undefined) as any
    jobs.value = (resp.results || []).map((j: any) => {
      const metrics = j.metrics || []
      const icVals = metrics.map((m: any) => m.ic_mean ?? 0)
      const irVals = metrics.map((m: any) => Math.abs(m.ic_ir ?? 0))
      return {
        ...j,
        mean_ic: icVals.length ? icVals.reduce((a: number, b: number) => a + Math.abs(b), 0) / icVals.length : 0,
        top_ir: irVals.length ? Math.max(...irVals) : 0,
        created_at: j.created_at?.slice(0, 19).replace('T', ' ') || '',
        completed_at: j.completed_at?.slice(0, 19).replace('T', ' ') || null,
      }
    })
  } catch(_e) { /* ignored */ }
  finally { loading.value = false }
}

const filteredJobs = computed(() => {
  let result = [...jobs.value]
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    result = result.filter(j =>
      j.id.toLowerCase().includes(q) || j.stock_pool.toLowerCase().includes(q)
      || j.factors.some((f: string) => f.toLowerCase().includes(q))
    )
  }
  return result
})

const stats = computed(() => ({
  total: jobs.value.length,
  completed: jobs.value.filter(j => j.status === 'completed').length,
  failed: jobs.value.filter(j => j.status === 'failed').length,
  running: jobs.value.filter(j => j.status === 'running').length,
}))

const currentView = ref<'list' | 'detail'>('list')
const availableFactors = ref<any[]>([])
const selectedFactors = ref<string[]>([])
const factorSearch = ref('')
const result = ref<any>(null)
const resultJob = ref<any>(null)
const running = ref(false)
const error = ref('')
const stockPool = ref('')
const benchmark = ref('000300')
const pools = ref<any[]>([])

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

async function runTest() {
  if (selectedFactors.value.length < 1) { error.value = 'Select at least 1 factor'; return }
  running.value = true; error.value = ''; result.value = null

  try {
    const resp = await factorTestingApi.run({
      factors: selectedFactors.value,
      stock_pool: stockPool.value || undefined,
      benchmark: benchmark.value || '000300',
    }) as any
    await loadJobs()
    // Poll for result
    const jobId = resp.job_id
    await pollJobResult(jobId)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Factor test failed'
  } finally { running.value = false }
}

async function pollJobResult(jobId: string) {
  for (let i = 0; i < 60; i++) {
    await new Promise(r => setTimeout(r, 2000))
    try {
      const resp = await factorTestingApi.get(jobId) as any
      if (resp.status === 'completed') {
        result.value = resp.metrics || []
        resultJob.value = resp
        await loadJobs()
        return
      }
      if (resp.status === 'failed') {
        error.value = resp.error || 'Test failed'
        return
      }
    } catch(_e) { /* continue polling */ }
  }
  error.value = 'Test timed out — check back later'
}

async function viewJob(job: TestJob) {
  currentView.value = 'detail'
  try {
    const resp = await factorTestingApi.get(job.id) as any
    result.value = resp.metrics || []
    resultJob.value = resp
  } catch(_e) { error.value = 'Failed to load result' }
}

async function deleteJob(id: string) {
  if (!confirm('Delete this test result?')) return
  // Note: backend doesn't support delete yet, so we just remove from local list
  try {
    // Try backend delete in case it exists
    const api = (await import('@/services/client')).default
    await api.delete(`/factor/testing/${id}`)
  } catch(_e) { /* backend may not support delete yet */ }
  // Always remove from local list
  jobs.value = jobs.value.filter(j => j.id !== id)
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }
function fmtPct(v: number) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function icClass(v: number) { if (v == null) return ''; return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : '' }

function backToList() { currentView.value = 'list'; result.value = null }
function startNewTest() { currentView.value = 'create'; selectedFactors.value = []; result.value = null }

onMounted(async () => {
  await loadFactors()
  await loadPools()
  await loadJobs()
  const preFactors = route.query.factors as string
  if (preFactors) {
    selectedFactors.value = preFactors.split(',').map(s => s.trim()).filter(Boolean)
    currentView.value = 'create'
    runTest()
  }
})
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <PageBreadcrumb />
    <div class="page-header">
      <div>
        <h2>Factor Testing</h2>
        <span class="stats">Run IC evaluations on factor candidates</span>
      </div>
      <div style="display: flex; gap: 8px;">
        <button v-if="currentView === 'list'" class="btn btn-primary btn-sm" @click="startNewTest">+ New Test</button>
        <button v-if="currentView !== 'list'" class="btn btn-sm" @click="backToList">← Back</button>
      </div>
    </div>

    <!-- ═══ List View ═══ -->
    <template v-if="currentView === 'list'">
      <div class="stats-row">
        <div class="stat-card"><span class="stat-value">{{ stats.total }}</span><span class="stat-label">Total</span></div>
        <div class="stat-card"><span class="stat-value" style="color: var(--green)">{{ stats.completed }}</span><span class="stat-label">Completed</span></div>
        <div class="stat-card"><span class="stat-value" style="color: var(--amber)">{{ stats.running }}</span><span class="stat-label">Running</span></div>
        <div class="stat-card"><span class="stat-value" style="color: var(--red)">{{ stats.failed }}</span><span class="stat-label">Failed</span></div>
      </div>

      <div class="toolbar">
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search tests..." />
        <div class="filter-row">
          <span class="filter-label">Status:</span>
          <button class="filter-btn" :class="{ active: statusFilter === '' }" @click="statusFilter = ''">All</button>
          <button v-for="s in ['running','completed','failed']" :key="s" class="filter-btn" :class="{ active: statusFilter === s }" @click="statusFilter = statusFilter === s ? '' : s">{{ s }}</button>
        </div>
      </div>

      <div v-if="loading" class="loading">Loading...</div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state">
        <p>No tests yet. Click "+ New Test" to start.</p>
      </div>
      <div v-else class="card table-card">
        <table class="af">
          <thead><tr><th style="width:100px">ID</th><th>Factors</th><th>Pool</th><th style="text-align:right">Mean |IC|</th><th style="text-align:right">Top IR</th><th>Status</th><th style="width:100px">Progress</th><th style="width:140px">Created</th><th style="width:80px">Actions</th></tr></thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j)" class="clickable-row">
              <td class="mono job-id">{{ j.id }}</td>
              <td class="mono" style="font-size:10px">{{ j.factors.join(', ') }}</td>
              <td>{{ j.stock_pool || 'All' }}</td>
              <td class="mono perf-cell" :class="j.mean_ic >= 0.03 ? 'positive' : ''">{{ (j.mean_ic * 100).toFixed(2) }}%</td>
              <td class="mono perf-cell" :class="j.top_ir >= 0.5 ? 'positive' : ''">{{ j.top_ir.toFixed(2) }}</td>
              <td><span class="status-badge" :class="'status-' + j.status">{{ j.status }}</span></td>
              <td>
                <div class="progress-bar">
                  <div class="progress-fill" :style="{ width: j.progress + '%' }"></div>
                </div>
                <span style="font-size:10px">{{ j.progress }}%</span>
              </td>
              <td class="mono">{{ fmtDate(j.created_at) }}</td>
              <td class="actions-cell" @click.stop>
                <button class="btn btn-xs" @click="viewJob(j)">View</button>
                <button class="btn btn-xs btn-danger" @click="deleteJob(j.id)" v-if="j.status === 'completed' || j.status === 'failed'" title="Delete (clears from list)">×</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <!-- ═══ Create / Detail View ═══ -->
    <template v-if="currentView === 'create' || currentView === 'detail'">
      <div v-if="error" class="error-banner">{{ error }}</div>
      <div v-if="running" class="loading-state"><div class="spinner"></div><p>Running factor test...</p></div>

      <template v-if="result && result.length > 0 && !running">
        <div class="card">
          <div class="card-header"><span class="card-title">Test Results — {{ result.length }} Factors</span></div>
          <table class="af stat-table">
            <thead><tr><th>Factor</th><th>IC Mean</th><th>IC Std</th><th>IC IR</th></tr></thead>
            <tbody>
              <tr v-for="m in result" :key="m.factor">
                <td class="mono">{{ m.factor }}</td>
                <td class="mono" :class="icClass(m.ic_mean)">{{ fmtPct(m.ic_mean) }}</td>
                <td class="mono">{{ m.ic_std != null ? m.ic_std.toFixed(4) : '—' }}</td>
                <td class="mono">{{ m.ic_ir != null ? m.ic_ir.toFixed(3) : '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <AnalysisQuickJump :factors="result.map((m: any) => m.factor)" />
      </template>

      <!-- Create mode: factor selector -->
      <template v-if="currentView === 'create' && !running && (!result || result.length === 0)">
        <div class="layout">
          <div class="left-panel">
            <div class="card">
              <div class="card-header"><span class="card-title">Select Factors ({{ selectedFactors.length }})</span></div>
              <input v-model="factorSearch" class="input-full" placeholder="Search..." />
              <div class="card" style="margin-top:8px">
                <div class="card-header"><span class="card-title">Config</span></div>
                <div class="config-section">
                  <div class="config-row"><label>Pool</label>
                    <select v-model="stockPool"><option value="">All</option><option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option></select></div>
                  <div class="config-row"><label>Benchmark</label><input v-model="benchmark" class="input-sm" /></div>
                </div>
              </div>
            </div>
            <div class="factor-list">
              <div v-for="f in filteredFactors" :key="f.factor_name"
                   class="factor-item" :class="{ selected: selectedFactors.includes(f.factor_name) }"
                   @click="toggleFactor(f.factor_name)">
                <span class="factor-name">{{ f.factor_name }}</span>
                <span class="factor-ic">{{ f.ic_mean != null ? (f.ic_mean * 100).toFixed(2) + '%' : '—' }}</span>
              </div>
            </div>
            <div v-if="selectedFactors.length > 0" class="selected-tags">
              <span v-for="sf in selectedFactors" :key="sf" class="selected-tag">{{ sf }}</span>
            </div>
            <button class="btn btn-primary" :disabled="running || selectedFactors.length < 1" @click="runTest">
              {{ selectedFactors.length < 1 ? 'Select 1+ factors' : running ? 'Running...' : '▶ Run Test' }}
            </button>
          </div>

          <div class="right-panel">
            <div class="placeholder">
              <p>Select 1+ factors to run IC evaluation.</p>
              <p class="hint" style="margin-top:8px">Tests factors against the specified stock pool and benchmark, computing IC/IR metrics.</p>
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
.factor-list { max-height: 300px; overflow-y: auto; }
.factor-item { display: flex; justify-content: space-between; padding: 5px 10px; font-size: 12px; border-radius: 4px; cursor: pointer; }
.factor-item:hover { background: var(--hover); }
.factor-item.selected { background: var(--selected-bg); border-left: 3px solid var(--primary); }
.factor-name { font-weight: 500; }
.factor-ic { font-size: 11px; color: var(--text2); }

.stat-table { width: 100%; border-collapse: collapse; font-size: 11px; }
.stat-table th { text-align: left; padding: 6px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.stat-table td { padding: 5px 8px; border-bottom: 1px solid var(--border); }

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

.progress-bar { width: 60px; height: 6px; background: var(--border); border-radius: 3px; display: inline-block; vertical-align: middle; margin-right: 4px; }
.progress-fill { height: 100%; background: var(--primary); border-radius: 3px; transition: width 0.3s; }

.status-badge { font-size: 10px; padding: 2px 8px; border-radius: 3px; color: white; text-transform: capitalize; }
.status-completed { background: var(--green); }
.status-failed { background: var(--red); }
.status-pending { background: var(--amber); }
.status-running { background: #3b82f6; }

.positive { color: #059669; }
.negative { color: #dc2626; }

.perf-cell { text-align: right; font-size: 10px; }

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
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.btn-xs:hover { opacity: 0.85; }

.selected-tags { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 8px; }
.selected-tag { font-size: 10px; padding: 2px 6px; background: var(--selected-bg); border-left: 2px solid var(--primary); border-radius: 3px; font-family: var(--mono); }
.loading { text-align: center; padding: 60px; color: var(--text2); }

/* Create mode layout */
.config-section { display: flex; flex-direction: column; gap: 6px; }
.config-row { display: flex; align-items: center; gap: 8px; }
.config-row label { font-size: 11px; color: var(--text2); min-width: 70px; }
.config-row select, .config-row input { flex: 1; padding: 4px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 11px; }
.input-sm { width: 80px; padding: 4px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 11px; }
.input-full { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
</style>
