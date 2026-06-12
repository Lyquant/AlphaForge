<script setup lang="ts">
/**
 * Weight Optimization Analysis — history list + create new optimization.
 * Pattern: List → [+ New] → Select Factors + Method → Run → View Results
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
interface OptJob {
  id: string
  name: string
  status: string
  factor_count: number
  factors: string[]
  method: string
  sharpe: number
  annual_return: number
  max_drawdown: number
  duration_seconds: number
  created_at: string
  completed_at: string | null
  error: string | null
}

const jobs = ref<OptJob[]>([])
const jobsLoading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')

async function loadJobs() {
  jobsLoading.value = true
  try {
    const resp = await analysisJobsApi.list('weight_optimization') as any
    jobs.value = (resp.jobs || []).map((j: any) => {
      const m = j.result?.portfolio_metrics || {}
      return {
        id: j.id, name: j.name, status: j.status,
        factor_count: j.params?.factors?.length || 0,
        factors: j.params?.factors || [],
        method: j.params?.method || 'mvo',
        sharpe: m.sharpe_ratio ?? 0,
        annual_return: m.annual_return ?? 0,
        max_drawdown: m.max_drawdown ?? 0,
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

async function rerunJob(job: OptJob) {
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
const optMethod = ref('mvo')

let optChart: echarts.ECharts | null = null

const methodLabels: Record<string, string> = {
  mvo: 'MVO (Markowitz)',
  risk_parity: 'Risk Parity',
  ic_weight: 'IC-Weighted',
  ir_weight: 'IR-Weighted',
  equal_weight: 'Equal Weight',
}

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

async function runOptimization() {
  if (selectedFactors.value.length < 2) { error.value = 'Select at least 2 factors'; return }
  loading.value = true; error.value = ''; result.value = null
  disposeCharts()

  try {
    const resp = await advancedAnalysisApi.optimizeWeights({
      factors: selectedFactors.value,
      stock_pool: stockPool.value || undefined,
      method: optMethod.value,
      risk_aversion: 3.0,
      max_weight: 0.5,
    }) as any
    result.value = resp

    // Save job to history
    await analysisJobsApi.create({
      type: 'weight_optimization',
      name: `Optimization: ${selectedFactors.value.join(', ')} (${optMethod.value.toUpperCase()})`,
      params: { factors: selectedFactors.value, stock_pool: stockPool.value, method: optMethod.value },
      result: resp,
    })
    await loadJobs()

    await nextTick()
    setTimeout(renderChart, 100)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Optimization failed'
  } finally { loading.value = false }
}

// ── Run All Methods Comparison ──
const allMethodsResults = ref<any[]>([])
const allMethodsLoading = ref(false)

async function runAllMethods() {
  if (selectedFactors.value.length < 2) { error.value = 'Select at least 2 factors'; return }
  allMethodsLoading.value = true; error.value = ''
  allMethodsResults.value = []

  const methods = ['equal_weight', 'ic_weight', 'ir_weight', 'mvo', 'risk_parity']
  const promises = methods.map(async (method) => {
    try {
      const resp = await advancedAnalysisApi.optimizeWeights({
        factors: selectedFactors.value,
        stock_pool: stockPool.value || undefined,
        method,
        risk_aversion: 3.0,
        max_weight: 0.5,
      }) as any
      return { method, result: resp, ok: true }
    } catch (e: any) {
      return { method, error: e?.response?.data?.detail, ok: false }
    }
  })

  const results = await Promise.all(promises)
  allMethodsResults.value = results
  optMethod.value = results.find(r => r.ok && r.result?.portfolio_metrics?.sharpe_ratio)?.method || 'equal_weight'
  result.value = results.find(r => r.ok)?.result || null

  // Save best to history
  const best = results.find(r => r.ok && r.result?.portfolio_metrics?.sharpe_ratio)
  if (best) {
    await analysisJobsApi.create({
      type: 'weight_optimization',
      name: `All Methods: ${selectedFactors.value.join(', ')} (best: ${best.method.toUpperCase()})`,
      params: { factors: selectedFactors.value, stock_pool: stockPool.value, method: 'all' },
      result: { all_methods: results.filter(r => r.ok).map(r => ({ method: r.method, metrics: r.result?.portfolio_metrics })) },
    })
    await loadJobs()
  }

  await nextTick()
  setTimeout(renderChart, 100)
  allMethodsLoading.value = false
} catch (e: any) {
  error.value = e?.response?.data?.detail || 'Optimization failed'
} finally { allMethodsLoading.value = false }
}

async function loadJobDetail(id: string) {
  try {
    const resp = await analysisJobsApi.get(id) as any
    selectedFactors.value = resp.params?.factors || []
    stockPool.value = resp.params?.stock_pool || ''
    optMethod.value = resp.params?.method || 'mvo'
    result.value = resp.result || null
    loading.value = false
    await nextTick()
    setTimeout(renderChart, 100)
  } catch(_e) { /* ignored */ }
}

function renderChart() {
  const el = document.getElementById('opt-chart')
  if (!el || !result.value) return
  optChart?.dispose()
  optChart = echarts.init(el)
  const weights = result.value.weights || {}
  const names = Object.keys(weights)
  const values = names.map(n => +(weights[n] * 100).toFixed(1))

  optChart.setOption({
    title: { text: `Optimal Weights (${optMethod.value.toUpperCase()}) — Sharpe: ${result.value.portfolio_metrics?.sharpe_ratio?.toFixed(2) ?? '—'}`, textStyle: { fontSize: 13, color: '#6b7280' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => `<b>${arr[0]?.name}</b><br/>Weight: ${arr[0]?.value}%` },
    grid: { top: 40, right: 16, bottom: 60, left: 60 },
    xAxis: { type: 'category', data: names, axisLabel: { fontSize: 10, rotate: 30, color: '#94a3b8' } },
    yAxis: { type: 'value', axisLabel: { formatter: (v: number) => v + '%', color: '#94a3b8' }, splitLine: { lineStyle: { color: '#1e293b' } } },
    series: [{ type: 'bar', data: values, itemStyle: { color: '#3b82f6' }, barMaxWidth: 40 }],
  })
}

function disposeCharts() { optChart?.dispose(); optChart = null }
function handleResize() { optChart?.resize() }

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
    runOptimization()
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
        <h2>Weight Optimization</h2>
        <span class="stats">Portfolio weight optimization via multiple allocation methods</span>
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
      <div v-else-if="filteredJobs.length === 0 && jobs.length === 0" class="empty-state"><p>No optimizations yet. Click "+ New Optimization" to start.</p></div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state">No matching analyses.</div>
      <div v-else class="card table-card">
        <table class="af">
          <thead><tr><th style="width:100px">ID</th><th>Name</th><th>Method</th><th>Factors</th><th style="text-align:right">Sharpe</th><th style="text-align:right">Ann Ret</th><th style="text-align:right">Max DD</th><th>Status</th><th style="width:80px">Duration</th><th style="width:140px">Created</th><th style="width:100px">Actions</th></tr></thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j.id)" class="clickable-row">
              <td class="mono job-id">{{ j.id }}</td>
              <td class="job-name">{{ j.name }}</td>
              <td><span class="method-badge">{{ methodLabels[j.method] || j.method }}</span></td>
              <td><span class="badge pool-badge">{{ j.factor_count }}</span></td>
              <td class="mono perf-cell" :class="j.sharpe >= 1 ? 'positive' : ''">{{ j.sharpe.toFixed(2) }}</td>
              <td class="mono perf-cell" :class="j.annual_return > 0 ? 'positive' : 'negative'">{{ (j.annual_return * 100).toFixed(2) }}%</td>
              <td class="mono perf-cell negative">{{ (j.max_drawdown * 100).toFixed(2) }}%</td>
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
      <div v-if="loading" class="loading-state"><div class="spinner"></div><p>Running weight optimization...</p></div>

      <template v-if="result && !loading">
        <div class="card">
          <div class="card-header"><span class="card-title">Optimization Results</span></div>
          <table class="af stat-table">
            <thead><tr><th>Factor</th><th>Weight</th><th>Mean Ret</th><th>Volatility</th><th>Sharpe</th><th>Max DD</th></tr></thead>
            <tbody>
              <tr v-for="(w, n) in result.weights" :key="n">
                <td class="mono">{{ n }}</td>
                <td class="mono" style="color: #3b82f6; font-weight: 600">{{ (w * 100).toFixed(1) }}%</td>
                <td class="mono">{{ result.factor_stats?.[n]?.mean_return?.toFixed(6) ?? '—' }}</td>
                <td class="mono">{{ result.factor_stats?.[n]?.volatility?.toFixed(4) ?? '—' }}</td>
                <td class="mono">{{ result.factor_stats?.[n]?.sharpe?.toFixed(3) ?? '—' }}</td>
                <td class="mono">{{ ((result.factor_stats?.[n]?.max_drawdown ?? 0) * 100).toFixed(2) }}%</td>
              </tr>
            </tbody>
          </table>
          <div class="stat-summary">
            Portfolio — Return: {{ (result.portfolio_metrics?.total_return * 100).toFixed(2) }}% | Annual: {{ (result.portfolio_metrics?.annual_return * 100).toFixed(2) }}% | Vol: {{ (result.portfolio_metrics?.annual_volatility * 100).toFixed(2) }}% | Sharpe: {{ result.portfolio_metrics?.sharpe_ratio?.toFixed(2) }}
          </div>
          <button class="btn btn-xs btn-compare" style="margin-top: 8px;" :disabled="allMethodsLoading" @click="runAllMethods">
            {{ allMethodsLoading ? 'Running...' : allMethodsResults.length > 0 ? '↻ Re-run All 5' : '⚖️ Compare All 5 Methods' }}
          </button>
        </div>

        <!-- All Methods Comparison -->
        <div v-if="allMethodsResults.length > 0" class="card" style="margin-top: 12px;">
          <div class="card-title">All Methods Comparison</div>
          <table class="af compare-table">
            <thead><tr><th>Method</th><th>Sharpe</th><th>Ann Return</th><th>Ann Vol</th><th>Status</th></tr></thead>
            <tbody>
              <tr v-for="r in allMethodsResults" :key="r.method" :class="{ 'best-row': r.method === optMethod && r.ok }">
                <td class="mono">{{ methodLabels[r.method] || r.method }}</td>
                <td class="mono" :class="r.ok && r.result?.portfolio_metrics?.sharpe_ratio >= 1 ? 'positive' : ''">{{ r.ok ? r.result?.portfolio_metrics?.sharpe_ratio?.toFixed(2) ?? '—' : '—' }}</td>
                <td class="mono">{{ r.ok ? (r.result?.portfolio_metrics?.annual_return * 100)?.toFixed(2) + '%' : '—' }}</td>
                <td class="mono">{{ r.ok ? (r.result?.portfolio_metrics?.annual_volatility * 100)?.toFixed(2) + '%' : '—' }}</td>
                <td>{{ r.ok ? '✅' : '❌' }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="chart-row">
          <div class="card chart-card"><div id="opt-chart" style="height: 320px;"></div></div>
        </div>

        <AnalysisQuickJump :factors="selectedFactors.length > 0 ? selectedFactors : Object.keys(result.weights || {})" />
      </template>

      <template v-if="currentView === 'create' && !loading && !result">
        <div class="placeholder">
          <p>No optimization running. Select factors from Screening to start.</p>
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

.layout { display: grid; grid-template-columns: 300px 1fr; gap: 16px; align-items: start; }
.left-panel { display: flex; flex-direction: column; gap: 12px; position: sticky; top: 16px; }
.right-panel { display: flex; flex-direction: column; gap: 12px; min-width: 0; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-title { font-size: 13px; font-weight: 600; }
.badge { font-size: 11px; padding: 1px 8px; background: var(--primary); color: white; border-radius: 10px; font-weight: 600; }
.method-badge { font-size: 10px; padding: 2px 6px; background: rgba(168,85,247,0.2); color: #c084fc; border-radius: 4px; }

.pool-select { width: 100%; padding: 6px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 12px; }
.method-select { width: 100%; padding: 6px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 12px; }

.settings-row { margin-bottom: 8px; }
.settings-row label { display: block; font-size: 11px; color: var(--text2); margin-bottom: 4px; }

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
.stat-summary { margin-top: 10px; padding: 8px 12px; background: var(--bg); border-radius: 6px; font-size: 11px; color: var(--text2); font-family: var(--mono); }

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

.btn-compare { background: rgba(168,85,247,0.15); color: #c084fc; }
.btn-compare:hover { background: rgba(168,85,247,0.3); }
.compare-table { width: 100%; font-size: 11px; }
.compare-table td { padding: 4px 8px; border-bottom: 1px solid var(--border); text-align: right; }
.compare-table tr.best-row { background: rgba(64,158,255,0.06); }
</style>
