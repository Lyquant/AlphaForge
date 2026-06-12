<script setup lang="ts">
/**
 * Factor Group Analysis — history list + create new analysis.
 */
import { ref, computed, onMounted, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { factorBacktestApi, factorsApi, factorPoolsApi, analysisJobsApi } from '@/services/factors'
import { poolsApi } from '@/services/data'
import { useStatusColor, useFormatting } from '../composables'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const router = useRouter()
const route = useRoute()
const { statusColor } = useStatusColor()
const { fmtDuration } = useFormatting()

// ── Job List ──
interface GroupBacktestJob {
  id: string
  name: string
  status: string
  stock_pool: string
  factor_count: number
  top_sharpe: number
  top_annual: number
  mean_score: number
  duration_seconds: number
  created_at: string
  completed_at: string | null
  error: string | null
}

const jobs = ref<GroupBacktestJob[]>([])
const jobsLoading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')

async function loadJobs() {
  jobsLoading.value = true
  try {
    const resp = await analysisJobsApi.list('group_backtest') as any
    jobs.value = (resp.jobs || []).map((j: any) => {
      const results = j.result?.results || []
      const sharpeVals = results.map((r: any) => r.ls_sharpe ?? 0)
      const annualVals = results.map((r: any) => r.ls_annualized ?? 0)
      const scoreVals = results.map((r: any) => r.score ?? 0)
      return {
        id: j.id, name: j.name, status: j.status,
        stock_pool: j.params?.stock_pool || 'all',
        factor_count: results.length,
        top_sharpe: sharpeVals.length ? Math.max(...sharpeVals) : 0,
        top_annual: annualVals.length ? Math.max(...annualVals) : 0,
        mean_score: scoreVals.length ? scoreVals.reduce((a: number, b: number) => a + b, 0) / scoreVals.length : 0,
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
    result = result.filter(j => j.name.toLowerCase().includes(q) || j.id.toLowerCase().includes(q))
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

async function rerunJob(job: GroupBacktestJob) {
  try {
    const resp = await analysisJobsApi.rerun(job.id) as any
    loadJobDetail(resp.id)
  } catch(_e) { /* ignored */ }
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }

// ── Create / Detail ──
const currentView = ref<'list' | 'detail'>('list')
const pools = ref<any[]>([])
const factorPools = ref<any[]>([])
const selectedStockPool = ref('')
const selectedFactorPool = ref('')
const startDate = ref('')
const endDate = ref('')

interface BatchResult {
  factor_name: string
  ls_annualized: number
  ls_sharpe: number
  max_drawdown: number
  hit_rate: number
  score: number
  total_dates: number
  n_groups: number
}

const results = ref<BatchResult[]>([])
const loading = ref(false)
const error = ref('')

const sortBy = ref<'ls_sharpe' | 'ls_annualized' | 'score'>('ls_sharpe')
const sortDir = ref<'asc' | 'desc'>('desc')
const filterMinScore = ref(0)

async function loadPools() {
  try { pools.value = (await poolsApi.list() as any).pools || [] } catch(_e) { pools.value = [] }
  try { factorPools.value = (await factorPoolsApi.list() as any).pools || [] } catch(_e) { factorPools.value = [] }
}

async function runBatch() {
  loading.value = true
  error.value = ''
  results.value = []
  try {
    const resp = await factorBacktestApi.batch({
      stock_pool: selectedStockPool.value || undefined,
      start_date: startDate.value || undefined,
      end_date: endDate.value || undefined,
    })
    results.value = (resp as any).results || []

    // Save job to history
    await analysisJobsApi.create({
      type: 'group_backtest',
      name: `Group Analysis: ${selectedStockPool.value || 'All Stocks'}`,
      params: {
        stock_pool: selectedStockPool.value,
        start_date: startDate.value,
        end_date: endDate.value,
      },
      result: { results: results.value },
    })
    await loadJobs()
  } catch (e: any) {
    error.value = e.response?.data?.detail || 'Batch backtest failed'
  } finally { loading.value = false }
}

async function loadJobDetail(id: string) {
  try {
    const resp = await analysisJobsApi.get(id) as any
    results.value = resp.result?.results || []
    selectedStockPool.value = resp.params?.stock_pool || ''
    startDate.value = resp.params?.start_date || ''
    endDate.value = resp.params?.end_date || ''
  } catch(_e) { /* ignored */ }
}

function fmtPct(v: number) { return (v * 100).toFixed(2) + '%' }
function scoreClass(v: number) { if (v >= 70) return 'positive'; if (v >= 40) return ''; return 'negative' }

const sorted = computed(() => {
  let items = [...results.value]
  if (filterMinScore.value > 0) items = items.filter(r => r.score >= filterMinScore.value)
  const key = sortBy.value
  items.sort((a, b) => {
    const diff = (sortDir.value === 'desc' ? 1 : -1) * (b[key] - a[key])
    return diff
  })
  return items
})

function toggleSort(key: 'ls_sharpe' | 'ls_annualized' | 'score') {
  if (sortBy.value === key) sortDir.value = sortDir.value === 'desc' ? 'asc' : 'desc'
  else { sortBy.value = key; sortDir.value = 'desc' }
}

function createStrategyFrom(factor: string) {
  router.push({ path: '/factor-strategies', query: { factors: factor } })
}

function createStrategyFromTop(n: number) {
  const top = sorted.value.slice(0, n).map(r => r.factor_name)
  if (top.length === 0) return
  router.push({ path: '/factor-strategies', query: { factors: top.join(',') } })
}

function backToList() { currentView.value = 'list'; results.value = [] }

// Handle route query params
watch(() => route.query.factor_pool, (val) => {
  if (val) selectedFactorPool.value = val as string
}, { immediate: true })

onMounted(async () => {
  await loadPools()
  await loadJobs()
  if (route.query.factor_pool) selectedFactorPool.value = route.query.factor_pool as string

  // Auto-run when factors are passed from Screening
  const preFactors = route.query.factors as string
  if (preFactors) {
    currentView.value = 'create'
    runBatch()
  }
})
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Factor Group Analysis</h2>
        <span class="stats">Group analysis of all factors · Create strategies</span>
      </div>
      <div style="display: flex; gap: 8px;">
        <button class="btn btn-sm btn-primary" @click="router.push('/factor-screening')" title="Factor Screening">← Screening to Select Factors</button>
        <button v-if="currentView !== 'list'" class="btn btn-sm" @click="backToList">← Back to List</button>
        <button v-if="currentView === 'list'" class="btn btn-sm" :disabled="!results.length" @click="createStrategyFromTop(5)">
          🚀 Create Strategy: Top {{ Math.min(5, sorted.length) }} Factors
        </button>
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
      <div v-else-if="filteredJobs.length === 0 && jobs.length === 0" class="empty-state"><p>No analyses yet. Click "+ New Analysis" to start.</p></div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state">No matching analyses.</div>
      <div v-else class="card table-card">
        <table class="af">
          <thead><tr><th style="width:100px">ID</th><th>Name</th><th>Stock Pool</th><th>Factors</th><th style="text-align:right">Top Sharpe</th><th style="text-align:right">Top Ann</th><th style="text-align:right">Avg Score</th><th>Status</th><th style="width:80px">Duration</th><th style="width:140px">Created</th><th style="width:100px">Actions</th></tr></thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j.id)" class="clickable-row">
              <td class="mono job-id">{{ j.id }}</td>
              <td class="job-name">{{ j.name }}</td>
              <td><span class="badge pool-badge">{{ j.stock_pool }}</span></td>
              <td><span class="badge pool-badge">{{ j.factor_count }}</span></td>
              <td class="mono perf-cell" :class="j.top_sharpe >= 1 ? 'positive' : ''">{{ j.top_sharpe.toFixed(2) }}</td>
              <td class="mono perf-cell" :class="j.top_annual > 0 ? 'positive' : 'negative'">{{ (j.top_annual * 100).toFixed(2) }}%</td>
              <td class="mono perf-cell" :class="j.mean_score >= 70 ? 'positive' : j.mean_score >= 40 ? '' : 'negative'">{{ j.mean_score.toFixed(0) }}</td>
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
      <div class="controls">
        <select v-model="selectedStockPool" class="af-select">
          <option value="">All stocks</option>
          <option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option>
        </select>
        <select v-model="selectedFactorPool" class="af-select" title="Factor pool filter">
          <option value="">All factors</option>
          <option v-for="p in factorPools" :key="p.id" :value="p.name">{{ p.name }} ({{ (p as any).factor_names?.length || 0 }})</option>
        </select>
        <input v-model="startDate" type="date" class="af-input" />
        <input v-model="endDate" type="date" class="af-input" />
        <div class="score-filter">
          <label>Min Score:</label>
          <input v-model.number="filterMinScore" type="number" min="0" max="100" class="af-input score-input" />
        </div>
        <button class="btn btn-primary btn-sm" @click="runBatch" :disabled="loading">
          {{ loading ? 'Running...' : 'Run Analysis' }}
        </button>
      </div>

      <div v-if="error" class="error-banner">{{ error }}</div>

      <template v-if="results.length">
        <div class="results-header">
          <span class="results-count">{{ sorted.length }} factors{{ filterMinScore > 0 ? ` (filtered from ${results.length})` : '' }}</span>
          <div class="sort-controls">
            <span class="sort-label">Sort:</span>
            <button class="sort-btn" :class="{ active: sortBy === 'ls_sharpe' }" @click="toggleSort('ls_sharpe')">
              Sharpe {{ sortBy === 'ls_sharpe' ? (sortDir === 'desc' ? '↓' : '↑') : '' }}
            </button>
            <button class="sort-btn" :class="{ active: sortBy === 'ls_annualized' }" @click="toggleSort('ls_annualized')">
              LS Ann. {{ sortBy === 'ls_annualized' ? (sortDir === 'desc' ? '↓' : '↑') : '' }}
            </button>
            <button class="sort-btn" :class="{ active: sortBy === 'score' }" @click="toggleSort('score')">
              Score {{ sortBy === 'score' ? (sortDir === 'desc' ? '↓' : '↑') : '' }}
            </button>
          </div>
        </div>

        <table class="af bt-table">
          <thead><tr><th>#</th><th>Factor</th><th>Days</th><th>Groups</th><th>LS Ann.</th><th>Sharpe</th><th>Hit Rate</th><th>Max DD</th><th>Score</th><th>Actions</th></tr></thead>
          <tbody>
            <tr v-for="(r, idx) in sorted" :key="r.factor_name" class="bt-row">
              <td class="rank-cell">{{ idx + 1 }}</td>
              <td class="mono factor-cell" @click="router.push(`/factor/${encodeURIComponent(r.factor_name)}`)">{{ r.factor_name }}</td>
              <td>{{ r.total_dates }}</td>
              <td>{{ r.n_groups }}</td>
              <td :class="r.ls_annualized > 0 ? 'positive' : 'negative'">{{ fmtPct(r.ls_annualized) }}</td>
              <td>{{ r.ls_sharpe.toFixed(2) }}</td>
              <td>{{ (r.hit_rate * 100).toFixed(1) }}%</td>
              <td class="negative">{{ (r.max_drawdown * 100).toFixed(2) }}%</td>
              <td :class="scoreClass(r.score)">{{ r.score.toFixed(0) }}</td>
              <td class="actions-cell" @click.stop>
                <button class="btn btn-xs btn-create-strategy" @click="createStrategyFrom(r.factor_name)" title="Create strategy from this factor">Create Strategy</button>
              </td>
            </tr>
          </tbody>
        </table>
      </template>

      <div v-else-if="loading" class="placeholder"><div class="spinner"></div><p>Running group analysis...</p></div>
      <div v-else class="placeholder">
        <p>No analysis results yet.</p>
        <p class="hint">Configure your stock pool and date range, then click <strong>Run Analysis</strong>.</p>
        <button class="btn btn-primary btn-sm" @click="runBatch" style="margin-top: 12px;">Run Analysis</button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }

.controls { display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap; align-items: center; }
.af-select { padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); min-width: 140px; }
.af-input { padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }
.score-filter { display: flex; align-items: center; gap: 4px; }
.score-filter label { font-size: 11px; color: var(--text2); }
.score-input { width: 60px !important; min-width: 60px !important; }

.results-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.results-count { font-size: 12px; color: var(--text2); }
.sort-controls { display: flex; align-items: center; gap: 6px; }
.sort-label { font-size: 11px; color: var(--text2); }
.sort-btn { background: none; border: 1px solid var(--border); border-radius: 4px; padding: 2px 8px; font-size: 10px; color: var(--text2); cursor: pointer; }
.sort-btn.active { border-color: var(--primary); color: var(--primary); }

.bt-table { width: 100%; font-size: 12px; border-collapse: collapse; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.bt-table th { font-weight: 600; color: var(--text2); text-align: left; padding: 6px 10px; border-bottom: 1px solid var(--border); background: var(--bg); }
.bt-table td { padding: 6px 10px; border-bottom: 1px solid var(--border); }
.bt-row { cursor: default; }
.bt-row:hover { background: var(--hover); }
.rank-cell { font-family: var(--mono); font-size: 10px; color: var(--text2); text-align: center; }
.factor-cell { font-family: var(--mono); font-size: 11px; max-width: 200px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--primary); cursor: pointer; }
.factor-cell:hover { text-decoration: underline; }
.actions-cell { text-align: center; }
.btn-create-strategy { background: var(--primary); color: white; font-size: 9px; padding: 2px 6px; border: none; border-radius: 3px; cursor: pointer; }

.positive { color: #059669; }
.negative { color: #dc2626; }

.error-banner { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; }
.placeholder { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; }
.empty-state { text-align: center; color: var(--text2); font-size: 13px; padding: 40px; }
.loading { text-align: center; padding: 30px; color: var(--text2); }
.hint { font-size: 12px; margin-top: 4px; color: var(--text2); }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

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

.perf-cell { text-align: right; font-size: 10px; }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
</style>
