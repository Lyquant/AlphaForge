<script setup lang="ts">
/**
 * Factor Mining — list of mining jobs. Click a job to view details.
 */
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { miningApi, factorsApi } from '@/services/factors'
import { useListData, usePolling, useStatusColor, useFormatting } from '../composables'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

interface MiningJob {
  id: string; name: string; stock_pool: string;
  status: 'running' | 'completed' | 'failed' | 'cancelled' | 'queued';
  progress: number; created_at: string; completed_at: string | null;
  total_candidates: number; passed: number; duration_seconds: number;
  error: string | null;
  // Original params for retry
  min_abs_ic: number; min_ir: number; min_symbols: number;
}

const router = useRouter()
const { statusColor } = useStatusColor()
const { fmtDuration } = useFormatting()

const statusFilter = ref('')
const showCreate = ref(false)
const pools = ref<any[]>([])
const submitError = ref('')
const submitting = ref(false)
const newJob = ref({ name: '', stock_pool: '', min_abs_ic: 0.02, min_ir: 0.15, min_symbols: 50 })

const { items: jobs, loading, searchQuery, filtered, load: loadJobs } = useListData<MiningJob>(
  () => miningApi.listJobs().then(r => {
    const arr = ((r as any).jobs || []).map((j: any) => {
      const params = j.params || {}
      const metrics = j.metrics || {}
      return {
        id: j.id, name: j.name, stock_pool: params.stock_pool || 'all',
        status: j.status, progress: j.progress ?? 0,
        created_at: j.created_at?.slice(0, 19).replace('T', ' ') || '',
        completed_at: j.completed_at?.slice(0, 19).replace('T', ' ') || null,
        total_candidates: metrics.total_candidates || 0,
        passed: metrics.passed || 0,
        duration_seconds: j.duration_seconds || 0,
        error: metrics.error || j.error || null,
        min_abs_ic: params.min_abs_ic ?? 0.02,
        min_ir: params.min_ir ?? 0.15,
        min_symbols: params.min_symbols ?? 50,
      }
    })
    return arr
  }),
  (items: MiningJob[]) => items,
  { filterBy: (j, q) => j.name.toLowerCase().includes(q) || j.id.toLowerCase().includes(q) },
)

const filteredJobs = computed(() => {
  let result = [...filtered.value]
  if (statusFilter.value) result = result.filter(j => j.status === statusFilter.value)
  return result
})

const stats = computed(() => {
  const all = jobs.value
  return {
    total: all.length,
    running: all.filter(j => j.status === 'running').length,
    queued: all.filter(j => j.status === 'queued').length,
    completed: all.filter(j => j.status === 'completed').length,
    failed: all.filter(j => j.status === 'failed').length,
  }
})

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch(_e) { pools.value = [] }
}

async function startMining() {
  if (!newJob.value.name) return
  submitting.value = true; submitError.value = ''
  try {
    await miningApi.createJob({
      name: newJob.value.name, stock_pool: newJob.value.stock_pool,
      min_abs_ic: newJob.value.min_abs_ic, min_ir: newJob.value.min_ir,
      min_symbols: newJob.value.min_symbols,
    })
    showCreate.value = false
    newJob.value = { name: '', stock_pool: '', min_abs_ic: 0.02, min_ir: 0.15, min_symbols: 50 }
    await loadJobs()
  } catch (e: any) {
    submitError.value = e?.response?.data?.detail || e?.message || 'Failed to start mining job'
  } finally { submitting.value = false }
}

async function cancelJob(job: MiningJob) {
  try { await miningApi.cancelJob(job.id); await loadJobs() } catch(_e) { /* ignored */ }
}

async function retryJob(job: MiningJob) {
  try {
    await miningApi.createJob({
      name: `${job.name}-retry`, stock_pool: job.stock_pool === 'all' ? '' : job.stock_pool,
      min_abs_ic: job.min_abs_ic, min_ir: job.min_ir,
      min_symbols: job.min_symbols,
    })
    await loadJobs()
  } catch (e: any) {
    alert('Retry failed: ' + (e?.response?.data?.detail || 'Unknown error'))
  }
}

async function deployJob(job: MiningJob) {
  router.push({ path: '/factor-combination', query: { mining_job: job.id } })
}

function viewJob(id: string) { router.push(`/factor-mining/${id}`) }

// ── Cross-Sectional Mining ──
const showCSMining = ref(false)
const csLoading = ref(false)
const csError = ref('')
const csResult = ref<any>(null)
const csConfig = ref({ stock_pool: '', min_abs_ic: 0.02, min_ir: 0.15, min_symbols: 50 })

async function runCSMining() {
  csLoading.value = true; csError.value = ''; csResult.value = null
  try {
    const resp = await miningApi.mineCrossSectional({
      stock_pool: csConfig.value.stock_pool || undefined,
      min_abs_ic: csConfig.value.min_abs_ic,
      min_ir: csConfig.value.min_ir,
      min_symbols: csConfig.value.min_symbols,
    }) as any
    csResult.value = resp
  } catch (e: any) {
    csError.value = e?.response?.data?.detail || 'Cross-sectional mining failed'
  } finally {
    csLoading.value = false
  }
}

function csGoToAnalysis(name: string) { router.push(`/factor/${encodeURIComponent(name)}`) }
function csGoToCombination() {
  if (!csResult.value?.top_factors?.length) return
  const passed = csResult.value.top_factors.filter((f: any) => f.passed).map((f: any) => f.name)
  // If no factors passed, allow combining all top factors for manual review
  const factors = passed.length > 0 ? passed : csResult.value.top_factors.map((f: any) => f.name)
  router.push({ path: '/factor-combination', query: { factors: factors.join(',') } })
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }

const { start, stop } = usePolling(async () => {
  const hasRunning = jobs.value.some(j => j.status === 'running' || j.status === 'queued')
  if (hasRunning) await loadJobs()
}, 3000)

onMounted(async () => { await loadJobs(); await loadPools(); start() })
onUnmounted(stop)
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Factor Mining</h2>
        <span class="hint">Explore factor parameter space and screen by IC quality</span>
      </div>
      <div style="display: flex; gap: 8px;">
        <button class="btn btn-sm" @click="showCSMining = true">⚡ Cross-Sectional</button>
        <button class="btn btn-sm" @click="router.push('/factor-screening')" title="Factor Screening">Screening</button>
        <button class="btn btn-sm" @click="router.push('/factor-correlation')" title="Correlation Matrix">Correlation</button>
        <button class="btn btn-primary btn-sm" @click="showCreate = true">+ New Mining Job</button>
      </div>
    </div>

    <!-- Stats Row -->
    <div class="stats-row">
      <div class="stat-card"><span class="stat-value">{{ stats.total }}</span><span class="stat-label">Total</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--primary)">{{ stats.running }}</span><span class="stat-label">Running</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--amber)">{{ stats.queued }}</span><span class="stat-label">Queued</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--green)">{{ stats.completed }}</span><span class="stat-label">Completed</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--red)">{{ stats.failed }}</span><span class="stat-label">Failed</span></div>
    </div>

    <!-- Toolbar -->
    <div class="toolbar">
      <input v-model="searchQuery" type="text" class="search-input" placeholder="Search jobs..." />
      <div class="filter-row">
        <span class="filter-label">Status:</span>
        <button v-for="s in ['running','queued','completed','failed']" :key="s"
                class="filter-btn" :class="{ active: statusFilter === s }"
                @click="statusFilter = statusFilter === s ? '' : s">{{ s }}</button>
        <button class="filter-btn" :class="{ active: statusFilter === '' }" @click="statusFilter = ''">All</button>
      </div>
    </div>

    <!-- Jobs Table -->
    <div v-if="loading && jobs.length === 0" class="loading">Loading...</div>
    <div v-else-if="filteredJobs.length === 0 && jobs.length === 0" class="empty-state">
      <p>No mining jobs yet. Click "+ New Mining Job" to start.</p>
    </div>
    <div v-else-if="filteredJobs.length === 0" class="empty-state">No matching jobs.</div>
    <div v-else class="card table-card">
      <table class="af">
        <thead>
          <tr>
            <th style="width:100px">ID</th>
            <th>Name</th>
            <th>Stock Pool</th>
            <th>Status</th>
            <th style="width:120px">Progress</th>
            <th style="width:60px">Passed</th>
            <th style="width:80px">Duration</th>
            <th style="width:140px">Created</th>
            <th style="width:80px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j.id)" class="clickable-row">
            <td class="mono job-id">{{ j.id }}</td>
            <td class="job-name">{{ j.name }}</td>
            <td><span class="badge pool-badge">{{ j.stock_pool || 'all' }}</span></td>
            <td>
              <span class="status-badge" :class="'status-' + j.status">{{ j.status }}</span>
            </td>
            <td>
              <div class="progress-cell">
                <div class="progress-bar-bg"><div class="progress-fill" :style="{ width: j.progress + '%', background: j.status === 'failed' ? 'var(--red)' : j.status === 'completed' ? 'var(--green)' : 'var(--primary)' }"></div></div>
                <span>{{ Math.round(j.progress) }}%</span>
              </div>
            </td>
            <td class="mono">{{ j.passed }}/{{ j.total_candidates }}</td>
            <td class="mono">{{ fmtDuration(j.duration_seconds) }}</td>
            <td class="mono">{{ fmtDate(j.created_at) }}</td>
            <td class="actions-cell" @click.stop>
              <button v-if="j.status === 'running' || j.status === 'queued'" class="btn btn-xs btn-danger" @click="cancelJob(j)">Cancel</button>
              <button v-else-if="j.status === 'failed'" class="btn btn-xs" @click="retryJob(j)">Retry</button>
              <button v-else class="btn btn-xs btn-primary" @click="router.push(`/factor-mining/${j.id}`)">{{ j.passed > 0 ? 'Deploy' : 'View' }}</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Cross-Sectional Mining Modal -->
    <div v-if="showCSMining" class="modal-overlay" @click.self="showCSMining = false">
      <div class="modal modal-wide">
        <h3>Cross-Sectional Factor Mining</h3>
        <p class="modal-desc">Mine valuation, quality, and growth ranking factors from fundamental data. Tests PE/PB/ROE ranking variants and composite factors.</p>

        <div v-if="!csResult">
          <div class="form-row">
            <div class="form-group"><label>Stock Pool</label>
              <select v-model="csConfig.stock_pool"><option value="">All Stocks</option><option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option></select>
            </div>
            <div class="form-group"><label>Min |IC| Mean</label><input v-model.number="csConfig.min_abs_ic" type="number" step="0.005" min="0" /></div>
            <div class="form-group"><label>Min |IC| IR</label><input v-model.number="csConfig.min_ir" type="number" step="0.05" min="0" /></div>
          </div>
          <div v-if="csError" class="error-msg">{{ csError }}</div>
          <div class="modal-actions">
            <button class="btn btn-sm" @click="showCSMining = false">Cancel</button>
            <button class="btn btn-primary btn-sm" :disabled="csLoading" @click="runCSMining">{{ csLoading ? 'Mining...' : 'Start Mining' }}</button>
          </div>
        </div>

        <div v-else>
          <div class="cs-summary">
            <span class="cs-stat"><strong>{{ csResult.total_candidates }}</strong> candidates</span>
            <span class="cs-stat"><strong style="color: var(--green);">{{ csResult.passed }}</strong> passed</span>
          </div>
          <table class="af cs-table" v-if="csResult.top_factors?.length">
            <thead><tr><th>Factor</th><th>Category</th><th>|IC| Mean</th><th>IC IR</th><th>Hit Rate</th><th>Score</th><th></th></tr></thead>
            <tbody>
              <tr v-for="f in csResult.top_factors" :key="f.name" :class="{ 'passed-row': f.passed }">
                <td class="mono">{{ f.name }}</td>
                <td><span class="badge">{{ f.category }}</span></td>
                <td :class="f.ic_mean >= 0 ? 'pos' : 'neg'">{{ (f.ic_mean * 100).toFixed(2) }}%</td>
                <td>{{ f.ic_ir.toFixed(2) }}</td>
                <td>{{ (f.ic_positive_ratio * 100).toFixed(0) }}%</td>
                <td><strong>{{ f.score.toFixed(1) }}</strong></td>
                <td>
                  <button class="btn btn-xs" @click="csGoToAnalysis(f.name)">IC</button>
                  <button class="btn btn-xs" :class="f.passed ? 'btn-primary' : ''" @click="csGoToCombination()" :title="f.passed ? 'Combine passed factors' : 'Combine for manual review'">{{ f.passed ? 'Combine' : 'Combine*' }}</button>
                </td>
              </tr>
            </tbody>
          </table>
          <div class="modal-actions">
            <button class="btn btn-sm" @click="showCSMining = false">Close</button>
          </div>
        </div>
      </div>
    </div>

    <!-- Create Modal -->
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate = false">
      <div class="modal">
        <h3>New Mining Job</h3>
        <div class="form-group"><label>Job Name</label><input v-model="newJob.name" type="text" placeholder="e.g., explore-v1" /></div>
        <div class="form-group"><label>Stock Pool</label>
          <select v-model="newJob.stock_pool"><option value="">All Stocks</option><option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option></select>
        </div>
        <div class="form-row">
          <div class="form-group"><label>Min |IC| Mean</label><input v-model.number="newJob.min_abs_ic" type="number" step="0.005" min="0" /></div>
          <div class="form-group"><label>Min |IC| IR</label><input v-model.number="newJob.min_ir" type="number" step="0.05" min="0" /></div>
          <div class="form-group"><label>Min Symbols</label><input v-model.number="newJob.min_symbols" type="number" step="10" min="10" /></div>
        </div>
        <div v-if="submitError" class="error-msg">{{ submitError }}</div>
        <div class="modal-actions">
          <button class="btn btn-sm" @click="showCreate = false">Cancel</button>
          <button class="btn btn-primary btn-sm" :disabled="submitting" @click="startMining">{{ submitting ? 'Starting...' : 'Start Mining' }}</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.hint { font-size: 11px; color: var(--text2); margin-left: 12px; }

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

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.table-card { overflow-x: auto; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); position: sticky; top: 0; background: var(--card); z-index: 1; }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.clickable-row { cursor: pointer; }
.clickable-row:hover td { background: var(--hover); }
.mono { font-family: var(--mono); font-size: 10px; }
.job-id { font-weight: 600; }
.job-name { font-weight: 500; }
.actions-cell { white-space: nowrap; }

.badge { font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 500; }
.pool-badge { background: var(--hover); color: var(--text2); }
.status-badge { font-size: 10px; padding: 2px 8px; border-radius: 3px; color: white; text-transform: capitalize; }
.status-running { background: var(--primary); }
.status-queued { background: var(--amber); }
.status-completed { background: var(--green); }
.status-failed { background: var(--red); }
.status-cancelled { background: var(--text2); }

.progress-cell { display: flex; align-items: center; gap: 6px; }
.progress-bar-bg { width: 60px; height: 4px; background: var(--border); border-radius: 2px; overflow: hidden; }
.progress-fill { height: 100%; border-radius: 2px; transition: width 0.3s; }

.empty-state { text-align: center; padding: 40px; color: var(--text2); font-size: 13px; }
.loading { text-align: center; padding: 30px; color: var(--text2); }

.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.6); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: #1e1e1e; color: #e0e0e0; border: 1px solid #333; border-radius: 10px; padding: 24px; width: 420px; max-width: 90vw; box-shadow: 0 8px 32px rgba(0,0,0,0.5); }
.modal h3 { margin: 0 0 16px; font-size: 15px; font-weight: 600; color: #fff; }
.form-group { margin-bottom: 14px; }
.form-group label { display: block; font-size: 12px; color: #999; margin-bottom: 6px; font-weight: 500; }
.form-group input, .form-group select { width: 100%; padding: 8px 10px; border: 1px solid #444; border-radius: 6px; background: #2a2a2a; color: #e0e0e0; font-size: 13px; }
.form-group input:focus, .form-group select:focus { outline: none; border-color: var(--primary); }
.form-row { display: flex; gap: 12px; }
.form-row .form-group { flex: 1; }
.modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
.modal-actions .btn:disabled { opacity: 0.5; cursor: not-allowed; }
.error-msg { font-size: 11px; color: #dc2626; margin-top: 8px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
.btn-danger { background: var(--red); }

/* CS Mining */
.modal-wide { width: 640px; max-width: 90vw; }
.modal-wide h3 { margin: 0 0 8px; font-size: 15px; }
.modal-desc { font-size: 12px; color: var(--text2); margin: 0 0 16px; }
.cs-summary { display: flex; gap: 16px; margin-bottom: 12px; font-size: 13px; }
.cs-table { width: 100%; border-collapse: collapse; font-size: 11px; }
.cs-table th { text-align: left; padding: 4px 8px; color: var(--text2); font-weight: 600; font-size: 10px; border-bottom: 1px solid var(--border); }
.cs-table td { padding: 3px 8px; border-bottom: 1px solid var(--border); }
.passed-row { background: rgba(5, 150, 105, 0.06); }
.pos { color: var(--green); }
.neg { color: var(--red); }
.badge { font-size: 9px; padding: 1px 5px; border-radius: 3px; background: var(--hover); color: var(--text2); }
</style>
