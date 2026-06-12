<script setup lang="ts">
/**
 * Statistical Testing — P-value significance & multiple testing correction.
 * List→Detail pattern: history list → click to view results.
 */
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { riskApi, factorsApi, analysisJobsApi } from '@/services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'
import PageBreadcrumb from '@/components/PageBreadcrumb.vue'
import _DUMMY_RESEARCH_WORKFLOW from '@/components/ResearchWorkflowNav.vue'
import AnalysisQuickJump from '@/components/AnalysisQuickJump.vue'

const route = useRoute()

// ── Job List ──
interface TestJob {
  id: string
  name: string
  test_type: 'significance' | 'multiple'
  status: string
  n_factors: number
  significant_count: number
  raw_p_value: number | null
  duration_seconds: number
  created_at: string
  error: string | null
}

const jobs = ref<TestJob[]>([])
const jobsLoading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')
const typeFilter = ref<'all' | 'significance' | 'multiple'>('all')

async function loadJobs() {
  jobsLoading.value = true
  try {
    const resp = await analysisJobsApi.list('significance_test') as any
    const sigJobs = (resp.jobs || []).map((j: any) => ({
      id: j.id, name: j.name, test_type: 'significance' as const, status: j.status,
      n_factors: j.result?.n_factors_tested || 0,
      significant_count: j.result?.bonferroni?.n_significant || 0,
      raw_p_value: j.result?.raw_p_value || null,
      duration_seconds: j.duration_seconds || 0,
      created_at: j.created_at?.slice(0, 19).replace('T', ' ') || '',
      error: j.error,
    }))
    const mtResp = await analysisJobsApi.list('multiple_testing') as any
    const mtJobs = (mtResp.jobs || []).map((j: any) => ({
      id: j.id, name: j.name, test_type: 'multiple' as const, status: j.status,
      n_factors: j.result?.n_tests || 0,
      significant_count: j.result?.bonferroni?.n_significant || 0,
      raw_p_value: null,
      duration_seconds: j.duration_seconds || 0,
      created_at: j.created_at?.slice(0, 19).replace('T', ' ') || '',
      error: j.error,
    }))
    jobs.value = [...sigJobs, ...mtJobs].sort((a, b) => b.created_at.localeCompare(a.created_at))
  } catch(_e) { /* ignored */ }
  finally { jobsLoading.value = false }
}

const filteredJobs = computed(() => {
  let result = [...jobs.value]
  if (typeFilter.value !== 'all') result = result.filter(j => j.test_type === typeFilter.value)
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

function viewJob(job: TestJob) {
  currentView.value = 'detail'
  currentJob.value = job
  loadJobDetail(job.id)
}

async function deleteJob(id: string) {
  if (!confirm('Delete this test?')) return
  try { await analysisJobsApi.delete(id); await loadJobs() } catch(_e) { /* ignored */ }
}

async function loadJobDetail(id: string) {
  try {
    const resp = await analysisJobsApi.get(id) as any
    jobResult.value = resp.result || null
    jobType.value = resp.result?.all_factor_p_values ? 'significance' : 'multiple'
  } catch(_e) { /* ignored */ }
}

const currentView = ref<'list' | 'create' | 'detail'>('list')
const currentJob = ref<TestJob | null>(null)
const jobResult = ref<any>(null)
const jobType = ref<'significance' | 'multiple'>('significance')

// ── Significance Test (single factor) ──
const sigFactor = ref('')
const sigStockPool = ref('')
const sigAlpha = ref(0.05)
const sigResult = ref<any>(null)
const sigLoading = ref(false)
const sigError = ref('')
const availableFactors = ref<any[]>([])
const factorSearch = ref('')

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

async function runSignificanceTest() {
  if (!sigFactor.value) { sigError.value = 'Select a factor'; return }
  sigLoading.value = true; sigError.value = ''; sigResult.value = null
  try {
    const result = await riskApi.significanceTest({
      factor_name: sigFactor.value,
      stock_pool: sigStockPool.value || '',
      alpha: sigAlpha.value,
    }) as any
    sigResult.value = result

    // Save to analysisJobsApi
    await analysisJobsApi.create({
      type: 'significance_test',
      name: `Significance: ${sigFactor.value} (α=${sigAlpha.value})`,
      params: { factor_name: sigFactor.value, stock_pool: sigStockPool.value, alpha: sigAlpha.value },
      result,
    })
    await loadJobs()
  } catch (e: any) {
    sigError.value = e?.response?.data?.detail || 'Test failed'
  } finally { sigLoading.value = false }
}

// ── Multiple Testing Correction (batch) ──
const mtFactors = ref<any[]>([])
const mtSelected = ref<string[]>([])
const mtAlpha = ref(0.05)
const mtMethod = ref('bh')
const mtResult = ref<any>(null)
const mtLoading = ref(false)
const mtError = ref('')
const mtSearch = ref('')

const mtFiltered = computed(() => {
  if (!mtSearch.value) return mtFactors.value
  const q = mtSearch.value.toLowerCase()
  return mtFactors.value.filter(f => f.factor_name.toLowerCase().includes(q))
})

function toggleMtFactor(name: string) {
  const idx = mtSelected.value.indexOf(name)
  if (idx >= 0) mtSelected.value.splice(idx, 1)
  else mtSelected.value.push(name)
}

async function loadMtFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    mtFactors.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch(_e) { mtFactors.value = [] }
}

async function runMultipleTesting() {
  if (mtSelected.value.length < 2) { mtError.value = 'Select at least 2 factors'; return }
  mtLoading.value = true; mtError.value = ''; mtResult.value = null
  try {
    const result = await riskApi.multipleTesting({
      factor_names: mtSelected.value,
      alpha: mtAlpha.value,
      method: mtMethod.value,
    }) as any
    mtResult.value = result

    // Save to analysisJobsApi
    await analysisJobsApi.create({
      type: 'multiple_testing',
      name: `Multiple Testing: ${mtSelected.value.length} factors (α=${mtAlpha.value}, ${mtMethod.value})`,
      params: { factor_names: mtSelected.value, alpha: mtAlpha.value, method: mtMethod.value },
      result,
    })
    await loadJobs()
  } catch (e: any) {
    mtError.value = e?.response?.data?.detail || 'Correction failed'
  } finally { mtLoading.value = false }
}

function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function icClass(v: number) { return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : '' }
function pClass(v: number) { return v < 0.01 ? 'positive' : v < 0.05 ? '' : 'negative' }

function backToList() { currentView.value = 'list'; currentJob.value = null; jobResult.value = null }

function fmtDuration(seconds: number) {
  if (seconds < 60) return `${seconds}s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`
}

const currentTab = ref<'significance' | 'multiple'>('significance')

onMounted(async () => {
  await loadFactors()
  await loadMtFactors()
  await loadJobs()
  // Auto-run from query params
  const preFactor = route.query.factor as string
  if (preFactor) {
    sigFactor.value = preFactor
    currentView.value = 'create'
    currentTab.value = 'significance'
    runSignificanceTest()
    return
  }
  const preFactors = route.query.factors as string
  if (preFactors) {
    mtSelected.value = preFactors.split(',').map(s => s.trim()).filter(Boolean)
    currentView.value = 'create'
    currentTab.value = 'multiple'
    runMultipleTesting()
    return
  }
})
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <PageBreadcrumb />
    <div class="page-header">
      <div>
        <h2>Statistical Testing</h2>
        <span class="stats">{{ currentView === 'list' ? 'P-value significance & multiple testing correction' : 'Test Results' }}</span>
      </div>
      <button v-if="currentView !== 'list'" class="btn btn-sm" @click="backToList">← Back to List</button>
    </div>

    <!-- ═══ List View ═══ -->
    <template v-if="currentView === 'list'">
      <div class="stats-row">
        <div class="stat-card"><span class="stat-value">{{ stats.total }}</span><span class="stat-label">Total Tests</span></div>
        <div class="stat-card"><span class="stat-value" style="color: var(--green)">{{ stats.completed }}</span><span class="stat-label">Completed</span></div>
        <div class="stat-card"><span class="stat-value" style="color: var(--red)">{{ stats.failed }}</span><span class="stat-label">Failed</span></div>
      </div>

      <div class="toolbar">
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search tests..." />
        <select v-model="typeFilter" class="filter-select">
          <option value="all">All Types</option>
          <option value="significance">🔬 Significance</option>
          <option value="multiple">📊 Multiple Testing</option>
        </select>
        <div class="filter-row">
          <span class="filter-label">Status:</span>
          <button v-for="s in ['completed','failed']" :key="s" class="filter-btn" :class="{ active: statusFilter === s }"
                  @click="statusFilter = statusFilter === s ? '' : s">{{ s }}</button>
          <button class="filter-btn" :class="{ active: statusFilter === '' }" @click="statusFilter = ''">All</button>
        </div>
      </div>

      <div v-if="jobsLoading && jobs.length === 0" class="loading">Loading...</div>
      <div v-else-if="filteredJobs.length === 0 && jobs.length === 0" class="empty-state">
        <p>No tests yet. Click "+ New Test" to start.</p>
      </div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state">No matching tests.</div>
      <div v-else class="card table-card">
        <table class="af">
          <thead>
            <tr>
              <th style="width:100px">ID</th>
              <th>Name</th>
              <th style="width:80px">Type</th>
              <th style="width:70px">Factors</th>
              <th style="width:80px">Significant</th>
              <th style="width:80px">p-value</th>
              <th>Status</th>
              <th style="width:80px">Duration</th>
              <th style="width:140px">Created</th>
              <th style="width:100px">Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j)" class="clickable-row">
              <td class="mono job-id">{{ j.id }}</td>
              <td class="job-name">{{ j.name }}</td>
              <td><span class="type-tag" :class="j.test_type === 'significance' ? 'tag-sig' : 'tag-mt'">{{ j.test_type === 'significance' ? '🔬 Sig' : '📊 MT' }}</span></td>
              <td class="mono">{{ j.n_factors }}</td>
              <td class="mono" :class="j.significant_count > 0 ? 'positive' : 'negative'">{{ j.significant_count }}</td>
              <td class="mono" v-if="j.test_type === 'significance' && j.raw_p_value != null" :class="pClass(j.raw_p_value)">{{ j.raw_p_value.toFixed(6) }}</td>
              <td><span class="status-badge" :class="'status-' + j.status">{{ j.status }}</span></td>
              <td class="mono">{{ fmtDuration(j.duration_seconds) }}</td>
              <td class="mono">{{ j.created_at }}</td>
              <td class="actions-cell" @click.stop>
                <button class="btn btn-xs" @click="viewJob(j)">View</button>
                <button class="btn btn-xs btn-danger" @click="deleteJob(j.id)">×</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- New Test Buttons -->
      <div class="new-test-row">
        <button class="btn btn-primary btn-sm" @click="currentView = 'create'; currentTab = 'significance'">🔬 New Significance Test</button>
        <button class="btn btn-sm" @click="currentView = 'create'; currentTab = 'multiple'">📊 New Multiple Testing</button>
      </div>
    </template>

    <!-- ═══ Create View ═══ -->
    <template v-if="currentView === 'create'">
      <!-- Tab Switcher -->
      <div class="tab-bar">
        <button class="tab" :class="{ active: currentTab === 'significance' }" @click="currentTab = 'significance'">🔬 Factor Significance</button>
        <button class="tab" :class="{ active: currentTab === 'multiple' }" @click="currentTab = 'multiple'">📊 Multiple Testing Correction</button>
      </div>

      <!-- Significance Test -->
      <template v-if="currentTab === 'significance'">
        <div class="layout">
          <div class="left-panel">
            <div class="card">
              <div class="card-header"><span class="card-title">Select Factor</span></div>
              <input v-model="factorSearch" class="input-full" placeholder="Search..." />
              <div class="factor-list">
                <div v-for="f in filteredFactors" :key="f.factor_name"
                     class="factor-item" :class="{ selected: sigFactor === f.factor_name }"
                     @click="sigFactor = f.factor_name">
                  <span class="factor-name">{{ f.factor_name }}</span>
                  <span class="factor-ic" :class="icClass(f.ic_mean)">{{ fmtPct(f.ic_mean) }}</span>
                </div>
              </div>
            </div>
            <button class="btn btn-primary" :disabled="sigLoading || !sigFactor" @click="runSignificanceTest">
              {{ sigLoading ? 'Testing...' : 'Run Significance Test' }}
            </button>
          </div>
          <div class="right-panel">
            <div v-if="sigError" class="error-banner">{{ sigError }}</div>
            <div v-if="sigLoading" class="loading-state"><div class="spinner"></div><p>Testing...</p></div>
            <template v-if="sigResult && !sigLoading">
              <div class="card result-card">
                <div class="card-header"><span class="card-title">Result: {{ sigResult.factor_name }}</span></div>
                <div class="result-summary">
                  <div class="metric-box"><span class="metric-label">IC Mean</span><span class="metric-value mono" :class="icClass(sigResult.ic_mean || 0)">{{ fmtPct(sigResult.ic_mean) }}</span></div>
                  <div class="metric-box"><span class="metric-label">N Dates</span><span class="metric-value mono">{{ sigResult.n_dates || '—' }}</span></div>
                  <div class="metric-box"><span class="metric-label">Raw p-value</span><span class="metric-value mono" :class="pClass(sigResult.raw_p_value || 1)">{{ sigResult.raw_p_value?.toFixed(6) ?? '—' }}</span></div>
                  <div class="metric-box"><span class="metric-label">Factors Tested</span><span class="metric-value mono">{{ sigResult.n_factors_tested || '—' }}</span></div>
                </div>
                <div v-if="sigResult.bonferroni" class="correction-section">
                  <h4>Bonferroni Correction</h4>
                  <table class="af"><thead><tr><th>Adjusted p</th><th>Significant</th><th>Total Sig</th></tr></thead>
                    <tbody><tr><td class="mono" :class="pClass(sigResult.bonferroni.adjusted_p || 1)">{{ sigResult.bonferroni.adjusted_p?.toFixed(6) ?? '—' }}</td><td>{{ sigResult.bonferroni.significant ? '✅ Yes' : '❌ No' }}</td><td class="mono">{{ sigResult.bonferroni.n_significant }}/{{ sigResult.n_factors_tested }}</td></tr></tbody>
                  </table>
                </div>
                <div v-if="sigResult.fdr_bh" class="correction-section">
                  <h4>FDR (BH) Correction</h4>
                  <table class="af"><thead><tr><th>q-value</th><th>Significant</th><th>Total Sig</th></tr></thead>
                    <tbody><tr><td class="mono" :class="pClass(sigResult.fdr_bh.q_value || 1)">{{ sigResult.fdr_bh.q_value?.toFixed(6) ?? '—' }}</td><td>{{ sigResult.fdr_bh.significant ? '✅ Yes' : '❌ No' }}</td><td class="mono">{{ sigResult.fdr_bh.n_significant }}/{{ sigResult.n_factors_tested }}</td></tr></tbody>
                  </table>
                </div>
                <div v-if="sigResult.all_factor_p_values" class="correction-section">
                  <h4>All Factors p-values (top 30)</h4>
                  <table class="af"><thead><tr><th>Factor</th><th>p-value</th><th>Sig</th></tr></thead>
                    <tbody><tr v-for="[name, pval] in Object.entries(sigResult.all_factor_p_values).sort((a: any, b: any) => a[1] - b[1]).slice(0, 30)" :key="name">
                      <td class="mono">{{ name }}</td><td class="mono" :class="pClass(pval as number)">{{ (pval as number).toFixed(6) }}</td><td>{{ (pval as number) < sigAlpha ? '✅' : '❌' }}</td>
                    </tr></tbody>
                  </table>
                </div>

                <AnalysisQuickJump :factors="sigResult.all_factor_p_values ? Object.keys(sigResult.all_factor_p_values).slice(0, 30) : []" />
              </div>
            </template>
            <template v-if="!sigLoading && !sigResult">
              <div class="placeholder"><p>Select a factor to test its statistical significance.</p></div>
            </template>
          </div>
        </div>
      </template>

      <!-- Multiple Testing -->
      <template v-if="currentTab === 'multiple'">
        <div class="layout">
          <div class="left-panel">
            <div class="card">
              <div class="card-header"><span class="card-title">Select Factors ({{ mtSelected.length }})</span></div>
              <input v-model="mtSearch" class="input-full" placeholder="Search..." />
              <div class="factor-list">
                <div v-for="f in mtFiltered" :key="f.factor_name"
                     class="factor-item" :class="{ selected: mtSelected.includes(f.factor_name) }"
                     @click="toggleMtFactor(f.factor_name)">
                  <span class="factor-name">{{ f.factor_name }}</span>
                  <span class="factor-ic" :class="icClass(f.ic_mean)">{{ fmtPct(f.ic_mean) }}</span>
                </div>
              </div>
            </div>
            <button class="btn btn-primary" :disabled="mtLoading || mtSelected.length < 2" @click="runMultipleTesting">
              {{ mtLoading ? 'Computing...' : 'Run Correction' }}
            </button>
          </div>
          <div class="right-panel">
            <div v-if="mtError" class="error-banner">{{ mtError }}</div>
            <div v-if="mtLoading" class="loading-state"><div class="spinner"></div><p>Computing...</p></div>
            <template v-if="mtResult && !mtLoading">
              <div class="card result-card">
                <div class="card-header"><span class="card-title">{{ mtResult.n_tests }} Tests, α={{ mtResult.alpha }}</span></div>
                <div v-if="mtResult.factors" class="factors-table">
                  <table class="af"><thead><tr><th>Factor</th><th>IC Mean</th><th>IC Std</th><th>N</th><th>Raw p-value</th><th>Sig</th></tr></thead>
                    <tbody><tr v-for="f in mtResult.factors" :key="f.factor">
                      <td class="mono">{{ f.factor }}</td><td class="mono" :class="icClass(f.ic_mean || 0)">{{ fmtPct(f.ic_mean) }}</td><td class="mono">{{ f.ic_std?.toFixed(4) ?? '—' }}</td><td class="mono">{{ f.n_dates }}</td><td class="mono" :class="pClass(f.raw_p_value || 1)">{{ f.raw_p_value?.toFixed(6) ?? '—' }}</td><td>{{ f.raw_p_value < mtResult.alpha ? '✅' : '❌' }}</td>
                    </tr></tbody>
                  </table>
                </div>
                <div class="corrections-grid">
                  <div v-if="mtResult.bonferroni" class="correction-box"><h4>Bonferroni</h4><p>Sig: <strong>{{ mtResult.bonferroni.n_significant }}</strong> / {{ mtResult.n_tests }}</p><p>Threshold: <code class="mono">{{ (mtResult.alpha / mtResult.n_tests).toFixed(6) }}</code></p></div>
                  <div v-if="mtResult.fdr_bh" class="correction-box"><h4>FDR (BH)</h4><p>Sig: <strong>{{ mtResult.fdr_bh.n_significant }}</strong> / {{ mtResult.n_tests }}</p></div>
                  <div v-if="mtResult.fdr_by" class="correction-box"><h4>FDR (BY)</h4><p>Sig: <strong>{{ mtResult.fdr_by.n_significant }}</strong> / {{ mtResult.n_tests }}</p></div>
                </div>

                <AnalysisQuickJump :factors="mtSelected" />
              </div>
            </template>
            <template v-if="!mtLoading && !mtResult">
              <div class="placeholder"><p>Select 2+ factors to apply multiple testing corrections.</p></div>
            </template>
          </div>
        </div>
      </template>
    </template>

    <!-- ═══ Detail View ═══ -->
    <template v-if="currentView === 'detail' && jobResult">
      <div class="detail-banner">
        <span class="type-tag" :class="jobType === 'significance' ? 'tag-sig' : 'tag-mt'">{{ jobType === 'significance' ? '🔬 Significance Test' : '📊 Multiple Testing' }}</span>
        <span class="detail-name">{{ currentJob?.name }}</span>
      </div>

      <template v-if="jobType === 'significance'">
        <div class="result-summary">
          <div class="metric-box"><span class="metric-label">IC Mean</span><span class="metric-value mono" :class="icClass(jobResult.ic_mean || 0)">{{ fmtPct(jobResult.ic_mean) }}</span></div>
          <div class="metric-box"><span class="metric-label">N Dates</span><span class="metric-value mono">{{ jobResult.n_dates || '—' }}</span></div>
          <div class="metric-box"><span class="metric-label">Raw p-value</span><span class="metric-value mono" :class="pClass(jobResult.raw_p_value || 1)">{{ jobResult.raw_p_value?.toFixed(6) ?? '—' }}</span></div>
          <div class="metric-box"><span class="metric-label">Factors Tested</span><span class="metric-value mono">{{ jobResult.n_factors_tested || '—' }}</span></div>
        </div>
        <div v-if="jobResult.bonferroni" class="card correction-section"><h4>Bonferroni</h4>
          <table class="af"><thead><tr><th>Adj p</th><th>Sig</th><th>Total</th></tr></thead>
            <tbody><tr><td class="mono">{{ jobResult.bonferroni.adjusted_p?.toFixed(6) ?? '—' }}</td><td>{{ jobResult.bonferroni.significant ? '✅' : '❌' }}</td><td class="mono">{{ jobResult.bonferroni.n_significant }}/{{ jobResult.n_factors_tested }}</td></tr></tbody></table>
        </div>
        <div v-if="jobResult.fdr_bh" class="card correction-section"><h4>FDR (BH)</h4>
          <table class="af"><thead><tr><th>q-value</th><th>Sig</th><th>Total</th></tr></thead>
            <tbody><tr><td class="mono">{{ jobResult.fdr_bh.q_value?.toFixed(6) ?? '—' }}</td><td>{{ jobResult.fdr_bh.significant ? '✅' : '❌' }}</td><td class="mono">{{ jobResult.fdr_bh.n_significant }}/{{ jobResult.n_factors_tested }}</td></tr></tbody></table>
        </div>
      </template>

      <template v-if="jobType === 'multiple'">
        <div class="corrections-grid">
          <div v-if="jobResult.bonferroni" class="correction-box"><h4>Bonferroni</h4><p>Sig: <strong>{{ jobResult.bonferroni.n_significant }}</strong> / {{ jobResult.n_tests }}</p></div>
          <div v-if="jobResult.fdr_bh" class="correction-box"><h4>FDR (BH)</h4><p>Sig: <strong>{{ jobResult.fdr_bh.n_significant }}</strong> / {{ jobResult.n_tests }}</p></div>
          <div v-if="jobResult.fdr_by" class="correction-box"><h4>FDR (BY)</h4><p>Sig: <strong>{{ jobResult.fdr_by.n_significant }}</strong> / {{ jobResult.n_tests }}</p></div>
        </div>
        <div v-if="jobResult.factors" class="card" style="margin-top: 12px;">
          <h4>All Factors</h4>
          <table class="af"><thead><tr><th>Factor</th><th>IC Mean</th><th>IC Std</th><th>N</th><th>p-value</th><th>Sig</th></tr></thead>
            <tbody><tr v-for="f in jobResult.factors" :key="f.factor">
              <td class="mono">{{ f.factor }}</td><td class="mono" :class="icClass(f.ic_mean || 0)">{{ fmtPct(f.ic_mean) }}</td><td class="mono">{{ f.ic_std?.toFixed(4) ?? '—' }}</td><td class="mono">{{ f.n_dates }}</td><td class="mono" :class="pClass(f.raw_p_value || 1)">{{ f.raw_p_value?.toFixed(6) ?? '—' }}</td><td>{{ f.raw_p_value < jobResult.alpha ? '✅' : '❌' }}</td>
            </tr></tbody>
          </table>
        </div>
      </template>
    </template>

    <template v-if="currentView === 'detail' && !jobResult">
      <div class="empty-state"><p>No data for this test.</p><button class="btn btn-sm" @click="backToList">← Back</button></div>
    </template>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }

/* Stats */
.stats-row { display: flex; gap: 8px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; text-align: center; }
.stat-value { font-size: 22px; font-weight: 700; display: block; }
.stat-label { font-size: 11px; color: var(--text2); }

/* Toolbar */
.toolbar { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
.search-input { flex: 1; min-width: 150px; padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }
.filter-select { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); font-size: 12px; }
.filter-row { display: flex; align-items: center; gap: 4px; }
.filter-label { font-size: 11px; color: var(--text2); }
.filter-btn { padding: 3px 8px; font-size: 10px; border: 1px solid var(--border); border-radius: 4px; background: var(--card); color: var(--text2); cursor: pointer; }
.filter-btn.active { background: var(--primary); color: white; border-color: var(--primary); }

/* Tables */
.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-title { font-size: 13px; font-weight: 600; }
.table-card { overflow-x: auto; padding: 0; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.af td { padding: 5px 8px; border-bottom: 1px solid var(--border); }
.clickable-row { cursor: pointer; }
.clickable-row:hover td { background: var(--hover); }
.job-id { font-weight: 600; font-size: 10px; font-family: var(--mono); }
.job-name { font-weight: 500; }
.actions-cell { white-space: nowrap; }
.mono { font-family: var(--mono); }

.status-badge { font-size: 10px; padding: 2px 8px; border-radius: 3px; color: white; text-transform: capitalize; }
.status-completed { background: var(--green); }
.status-failed { background: var(--red); }
.status-pending { background: var(--amber); }

.type-tag { font-size: 10px; padding: 1px 6px; border-radius: 3px; font-weight: 600; }
.tag-sig { background: rgba(59,130,246,0.2); color: #60a5fa; }
.tag-mt { background: rgba(168,85,247,0.2); color: #c084fc; }

.positive { color: #059669; }
.negative { color: #dc2626; }

/* New Test Row */
.new-test-row { display: flex; gap: 8px; margin-top: 16px; }

/* Create View */
.tab-bar { display: flex; gap: 4px; margin-bottom: 16px; }
.tab { padding: 6px 14px; border: 1px solid var(--border); border-radius: 6px 6px 0 0; background: var(--card); color: var(--text2); cursor: pointer; font-size: 12px; }
.tab.active { background: var(--primary); color: white; border-color: var(--primary); }

.layout { display: grid; grid-template-columns: 300px 1fr; gap: 16px; align-items: start; }
.left-panel { display: flex; flex-direction: column; gap: 12px; position: sticky; top: 16px; }
.right-panel { display: flex; flex-direction: column; gap: 12px; min-width: 0; }

.input-full { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.factor-list { max-height: 300px; overflow-y: auto; }
.factor-item { display: flex; justify-content: space-between; padding: 5px 10px; font-size: 12px; border-radius: 4px; cursor: pointer; }
.factor-item:hover { background: var(--hover); }
.factor-item.selected { background: var(--selected-bg); border-left: 3px solid var(--primary); }
.factor-name { font-weight: 500; }
.factor-ic { font-size: 11px; color: var(--text2); }

.result-card { padding: 18px; }
.result-summary { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 16px; }
.metric-box { background: var(--bg); padding: 10px; border-radius: 6px; text-align: center; }
.metric-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.metric-value { font-size: 18px; font-weight: 700; display: block; margin-top: 4px; }

.correction-section { margin-top: 16px; }
.correction-section h4 { font-size: 13px; margin: 0 0 8px; color: var(--primary); }

.corrections-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 16px; }
.correction-box { background: var(--bg); padding: 14px; border-radius: 6px; text-align: center; }
.correction-box h4 { margin: 0 0 6px; color: var(--primary); font-size: 13px; }
.correction-box p { font-size: 12px; margin: 4px 0; }
.correction-box code { font-size: 14px; color: var(--primary); }

/* Detail View */
.detail-banner { display: flex; align-items: center; gap: 12px; padding: 10px 16px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); margin-bottom: 12px; }
.detail-name { font-size: 13px; font-weight: 500; }

.loading { text-align: center; padding: 30px; color: var(--text2); }
.empty-state { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; }
.placeholder { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.loading-state { text-align: center; padding: 60px; color: var(--text2); }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }
.error-banner { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.btn-xs.btn-danger { background: var(--red); color: white; }
.btn-xs:hover { opacity: 0.85; }
</style>
