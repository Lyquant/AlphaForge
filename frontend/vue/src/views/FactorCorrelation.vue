<script setup lang="ts">
/**
 * Factor Correlation — history list + create new analysis.
 * Follows the Factor Mining pattern: list → [+ New] → modal → compute → save.
 */
import { ref, computed, onMounted, nextTick, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { factorsApi, analysisJobsApi } from '@/services/factors'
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
interface CorrelationJob {
  id: string
  name: string
  status: string
  factor_count: number
  high_corr_pairs: number
  duration_seconds: number
  created_at: string
  completed_at: string | null
  error: string | null
}

const jobs = ref<CorrelationJob[]>([])
const jobsLoading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')

async function loadJobs() {
  jobsLoading.value = true
  try {
    const resp = await analysisJobsApi.list('correlation') as any
    jobs.value = (resp.jobs || []).map((j: any) => ({
      id: j.id,
      name: j.name,
      status: j.status,
      factor_count: j.params?.factors?.length || 0,
      high_corr_pairs: j.result?.high_corr_pairs?.length || 0,
      duration_seconds: j.duration_seconds || 0,
      created_at: j.created_at?.slice(0, 19).replace('T', ' ') || '',
      completed_at: j.completed_at?.slice(0, 19).replace('T', ' ') || null,
      error: j.error,
    }))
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
  try {
    await analysisJobsApi.delete(id)
    await loadJobs()
  } catch(_e) { /* ignored */ }
}

async function rerunJob(job: CorrelationJob) {
  try {
    const resp = await analysisJobsApi.rerun(job.id) as any
    // Load the new job
    loadJobDetail(resp.id)
  } catch(_e) { /* ignored */ }
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }
function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function icClass(v: number | null) { if (v == null) return ''; return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : '' }

// ── Create / Detail ──
const currentView = ref<'list' | 'detail'>('list')
const currentJob = ref<CorrelationJob | null>(null)

// Factor selection (for create mode)
const availableFactors = ref<any[]>([])
const selectedFactors = ref<string[]>([])
const factorSearch = ref('')

const filteredFactors = computed(() => {
  if (!factorSearch.value) return availableFactors.value
  const q = factorSearch.value.toLowerCase()
  return availableFactors.value.filter(f => f.factor_name.toLowerCase().includes(q))
})

function toggleFactor(name: string) {
  const idx = selectedFactors.value.indexOf(name)
  if (idx >= 0) selectedFactors.value.splice(idx, 1)
  else if (selectedFactors.value.length < 30) selectedFactors.value.push(name)
}

// Config
const stockPool = ref('')
const pools = ref<any[]>([])
const startDate = ref('')
const endDate = ref('')

// Results
const correlationResult = ref<any>(null)
const loading = ref(false)
const error = ref('')
const highCorrThreshold = ref(0.7)

// Correlation data
const matrix = ref<number[][]>([])
const factorNames = ref<string[]>([])
const nObs = ref(0)

// High correlation pairs
const highCorrPairs = computed(() => {
  const pairs: Array<{ a: string; b: string; corr: number }> = []
  const names = factorNames.value
  const m = matrix.value
  if (!m.length || names.length < 2) return pairs

  for (let i = 0; i < names.length; i++) {
    for (let j = i + 1; j < names.length; j++) {
      const c = m[i]?.[j] ?? 0
      if (Math.abs(c) >= highCorrThreshold.value) {
        pairs.push({ a: names[i], b: names[j], corr: c })
      }
    }
  }
  pairs.sort((a, b) => Math.abs(b.corr) - Math.abs(a.corr))
  return pairs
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

async function computeCorrelation() {
  if (selectedFactors.value.length < 2) { error.value = 'Select at least 2 factors'; return }
  loading.value = true; error.value = ''; correlationResult.value = null
  matrix.value = []; factorNames.value = []; nObs.value = 0

  try {
    const resp = await factorsApi.correlationMatrix({
      factors: selectedFactors.value,
      stock_pool: stockPool.value || undefined,
      start_date: startDate.value || undefined,
      end_date: endDate.value || undefined,
    }) as any

    if (resp.error) { error.value = resp.error; return }

    matrix.value = resp.matrix || []
    factorNames.value = resp.factor_names || []
    nObs.value = resp.n_observations || 0

    // Save job to history
    await analysisJobsApi.create({
      type: 'correlation',
      name: `Correlation: ${selectedFactors.value.length} factors`,
      params: {
        factors: selectedFactors.value,
        stock_pool: stockPool.value,
        start_date: startDate.value,
        end_date: endDate.value,
      },
      result: {
        matrix: resp.matrix,
        factor_names: resp.factor_names,
        n_observations: resp.n_observations,
        high_corr_pairs: highCorrPairs.value,
      },
    })

    await loadJobs()

    await nextTick()
    setTimeout(renderHeatmap, 50)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Failed to compute correlation matrix'
  } finally { loading.value = false }
}

async function loadJobDetail(id: string) {
  try {
    const resp = await analysisJobsApi.get(id) as any
    currentJob.value = resp
    matrix.value = resp.result?.matrix || []
    factorNames.value = resp.result?.factor_names || []
    nObs.value = resp.result?.n_observations || 0
    selectedFactors.value = resp.params?.factors || []
    await nextTick()
    setTimeout(renderHeatmap, 100)
  } catch(_e) { /* ignored */ }
}

// Charts
let heatmapChart: echarts.ECharts | null = null

function renderHeatmap() {
  const el = document.getElementById('corr-heatmap')
  if (!el || !matrix.value.length) return
  heatmapChart?.dispose()
  heatmapChart = echarts.init(el)

  const names = factorNames.value
  const m = matrix.value
  const n = names.length
  const data: [number, number, number][] = []
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      data.push([i, j, m[i][j]])
    }
  }

  heatmapChart.setOption({
    grid: { top: 30, right: 60, bottom: 60, left: 60 },
    tooltip: {
      position: 'top',
      formatter: (p: any) => `${names[p.data[0]]} × ${names[p.data[1]]}<br/>Corr: ${p.data[2].toFixed(3)}`,
    },
    xAxis: {
      type: 'category', data: names,
      axisLabel: { fontSize: 9, rotate: 45, interval: 0 },
      splitArea: { show: true },
    },
    yAxis: {
      type: 'category', data: names,
      axisLabel: { fontSize: 9 },
      splitArea: { show: true },
    },
    visualMap: {
      min: -1, max: 1, calculable: true, orient: 'horizontal',
      left: 'center', bottom: 0,
      inRange: { color: ['#dc2626', '#fde8e8', '#ffffff', '#e8f5e9', '#059669'] },
      text: ['-1', '1'],
      textStyle: { fontSize: 10, color: '#6b7280' },
    },
    series: [{
      type: 'heatmap',
      data,
      label: { show: true, fontSize: 8, color: '#374151' },
      emphasis: {
        itemStyle: { shadowBlur: 10, shadowColor: 'rgba(0,0,0,0.3)' },
      },
    }],
  })
}

function disposeCharts() { heatmapChart?.dispose(); heatmapChart = null }
function handleResize() { heatmapChart?.resize() }

onMounted(async () => {
  await loadPools()
  await loadFactors()
  await loadJobs()

  // Pre-select from query params (from Screening) and auto-compute
  const preFactors = route.query.factors as string
  if (preFactors) {
    selectedFactors.value = preFactors.split(',').map(s => s.trim()).filter(Boolean)
    currentView.value = 'create'
    setTimeout(computeCorrelation, 200)
  }
  window.addEventListener('resize', handleResize)
})

onUnmounted(() => { disposeCharts(); window.removeEventListener('resize', handleResize) })

function goToCombination() {
  if (factorNames.value.length === 0) return
  const exclude = highCorrPairs.value
    .filter(p => Math.abs(p.corr) > 0.8)
    .map(p => `${p.a},${p.b}`)
    .join('|')
  router.push({
    path: '/factor-combination',
    query: {
      factors: factorNames.value.join(','),
      ...(exclude ? { exclude } : {}),
    },
  })
}

function removeFactor(factorName: string) {
  // Remove from selected factors
  const idx = selectedFactors.value.indexOf(factorName)
  if (idx >= 0) selectedFactors.value.splice(idx, 1)
  // Re-compute correlation without this factor
  if (selectedFactors.value.length >= 2) {
    computeCorrelation()
  }
}

function corrColor(c: number) {
  if (c > 0) return `rgba(5, 150, 105, ${Math.min(Math.abs(c), 1)})`
  return `rgba(220, 38, 38, ${Math.min(Math.abs(c), 1)})`
}

async function checkDataHealth() {
  try {
    const resp = await api.get('/factor/data-diagnostics') as any
    const checks = resp.checks || {}
    const issues: string[] = []
    for (const [k, v] of Object.entries(checks)) {
      if ((v as any).status !== 'ok') issues.push(`${k}: ${(v as any).status}`)
    }
    if (issues.length) alert('Data Health Issues:\n' + issues.join('\n') + '\n\n' + (resp.recommendations || []).join('\n'))
    else alert('All data checks passed ✓')
  } catch(_e) { alert('Failed to fetch diagnostics') }
}

function backToList() {
  currentView.value = 'list'
  currentJob.value = null
}

import api from '@/services/client'
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <PageBreadcrumb />
    <div class="page-header">
      <div>
        <h2>Factor Correlation</h2>
        <span class="stats">Detect redundant factors by pairwise correlation</span>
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
      <div v-else-if="filteredJobs.length === 0 && jobs.length === 0" class="empty-state">
        <p>No correlation analyses yet. Click "+ New Analysis" to start.</p>
      </div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state">No matching analyses.</div>
      <div v-else class="card table-card">
        <table class="af">
          <thead>
            <tr>
              <th style="width:100px">ID</th>
              <th>Name</th>
              <th>Factors</th>
              <th>High Corr Pairs</th>
              <th>Status</th>
              <th style="width:80px">Duration</th>
              <th style="width:140px">Created</th>
              <th style="width:100px">Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j.id)" class="clickable-row">
              <td class="mono job-id">{{ j.id }}</td>
              <td class="job-name">{{ j.name }}</td>
              <td><span class="badge pool-badge">{{ j.factor_count }}</span></td>
              <td class="mono" :class="j.high_corr_pairs > 0 ? 'negative' : 'positive'">{{ j.high_corr_pairs }}</td>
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
      <!-- Results first if available -->
      <div v-if="error" class="error-banner">{{ error }}</div>
      <div v-else-if="loading" class="placeholder"><div class="spinner"></div><p>Computing correlation matrix...</p></div>

      <template v-else-if="matrix.length > 0">
        <div class="layout">
          <div class="left-panel">
            <div class="card">
              <div class="card-header">
                <span class="card-title">High Correlation Pairs</span>
                <span class="badge">{{ highCorrPairs.length }}</span>
              </div>
              <div class="config-section" style="margin-bottom: 8px;">
                <div class="config-row">
                  <label>Threshold</label>
                  <input v-model.number="highCorrThreshold" type="range" min="0.5" max="0.95" step="0.05" class="slider" />
                  <span class="threshold-val">{{ highCorrThreshold.toFixed(2) }}</span>
                </div>
              </div>
              <table class="af pair-table" v-if="highCorrPairs.length">
                <thead><tr><th>Factor A</th><th>Factor B</th><th>Corr</th><th></th></tr></thead>
                <tbody>
                  <tr v-for="p in highCorrPairs" :key="p.a + p.b">
                    <td class="mono">{{ p.a }}</td>
                    <td class="mono">{{ p.b }}</td>
                    <td class="mono corr-cell" :style="{ color: corrColor(p.corr) }">{{ p.corr.toFixed(3) }}</td>
                    <td><button class="btn btn-xs btn-remove" @click="removeFactor(p.b)" title="Remove {{ p.b }} from selection">Remove B</button></td>
                  </tr>
                </tbody>
              </table>
              <button class="btn btn-sm btn-outline" style="margin-top: 8px; width: 100%;" @click="goToCombination">
                Build Combination →
              </button>
            </div>
          </div>

          <div class="right-panel">
            <div class="card chart-card">
              <div class="card-header">
                <span class="card-title">Correlation Heatmap</span>
                <span class="badge">{{ factorNames.length }} factors × {{ factorNames.length }} · {{ nObs }} obs</span>
              </div>
              <div id="corr-heatmap" style="height: 520px;"></div>
            </div>

            <div v-if="nObs > 0" class="summary-row">
              <span class="info-label">Observations:</span>
              <span class="info-value">{{ nObs }}</span>
              <span class="info-label" style="margin-left: 16px;">High Correlation Pairs (|r| ≥ {{ highCorrThreshold.toFixed(2) }}):</span>
              <span class="info-value" :class="highCorrPairs.length > 0 ? 'negative' : 'positive'">{{ highCorrPairs.length }}</span>
            </div>

            <AnalysisQuickJump :factors="selectedFactors.length > 0 ? selectedFactors : factorNames" />
          </div>
        </div>
      </template>

      <!-- No results yet (create mode) -->
      <div v-else class="create-mode">
        <div class="layout">
          <div class="left-panel">
            <div class="card">
              <div class="card-header"><span class="card-title">Select Factors ({{ selectedFactors.length }})</span></div>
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
            <div class="card">
              <div class="card-header"><span class="card-title">Config</span></div>
              <div class="config-section">
                <div class="config-row">
                  <label>Stock Pool</label>
                  <select v-model="stockPool">
                    <option value="">All</option>
                    <option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option>
                  </select>
                </div>
                <div class="config-row">
                  <label>From</label>
                  <input v-model="startDate" type="date" />
                  <label>To</label>
                  <input v-model="endDate" type="date" />
                </div>
              </div>
            </div>
            <div v-if="selectedFactors.length > 0" class="selected-tags">
              <span v-for="sf in selectedFactors" :key="sf" class="selected-tag">{{ sf }}</span>
            </div>
            <button class="btn btn-primary" :disabled="selectedFactors.length < 2" @click="computeCorrelation">
              {{ selectedFactors.length < 2 ? 'Select 2+ factors' : '▶ Compute Correlation' }}
            </button>
          </div>

          <div class="right-panel">
            <div class="placeholder">
              <p>Select 2+ factors from the left panel to compute the correlation matrix.</p>
              <p class="hint" style="margin-top:8px">High correlation (>0.7) means factors are saying the same thing — consider removing redundant ones.</p>
            </div>
          </div>
        </div>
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
.empty-list { text-align: center; padding: 16px; color: var(--text2); font-size: 12px; }

.config-section { display: flex; flex-direction: column; gap: 6px; }
.config-row { display: flex; align-items: center; gap: 8px; }
.config-row label { font-size: 12px; color: var(--text2); min-width: 90px; flex-shrink: 0; }
.config-row select, .config-row input { flex: 1; padding: 5px 8px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); font-size: 12px; }
.config-row input[type="date"] { min-width: 0; }
.slider { width: 100%; }
.threshold-val { font-size: 11px; font-family: var(--mono); color: var(--text); min-width: 36px; text-align: right; }

.pair-table { width: 100%; font-size: 11px; border-collapse: collapse; }
.pair-table th { text-align: left; padding: 4px 6px; color: var(--text2); font-weight: 600; font-size: 10px; border-bottom: 1px solid var(--border); }
.pair-table td { padding: 3px 6px; border-bottom: 1px solid var(--border); }
.corr-cell { font-weight: 600; }

.chart-card { }

.summary-row { display: flex; align-items: center; gap: 4px; font-size: 12px; color: var(--text2); }
.info-label { font-weight: 600; }
.info-value { color: var(--text); }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-outline { background: transparent; border: 1px solid var(--border); color: var(--text2); }
.btn-outline:hover { border-color: var(--primary); color: var(--primary); }

.positive { color: #059669; }
.negative { color: #dc2626; }

/* List View Styles */
.stats-row { display: flex; gap: 8px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; text-align: center; }
.stat-value { font-size: 22px; font-weight: 700; display: block; }
.stat-label { font-size: 11px; color: var(--text2); }

.toolbar { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; }
.search-input { flex: 1; padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }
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
.status-running { background: var(--primary); }

.loading { text-align: center; padding: 30px; color: var(--text2); }
.empty-state { text-align: center; padding: 40px; color: var(--text2); font-size: 13px; }

.selected-tags { display: flex; flex-wrap: wrap; gap: 4px; }
.selected-tag { font-size: 10px; padding: 2px 6px; background: var(--selected-bg); border-left: 2px solid var(--primary); border-radius: 3px; font-family: var(--mono); }

.error-banner { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; }
.placeholder { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; }
.hint { font-size: 12px; margin-top: 4px; color: var(--text2); }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

.af { width: 100%; border-collapse: collapse; }
.mono { font-family: var(--mono); font-size: 11px; }
.btn-remove { background: rgba(220,38,38,0.1); color: #dc2626; font-size: 9px; padding: 1px 6px; }
.btn-remove:hover { background: rgba(220,38,38,0.2); }
</style>
