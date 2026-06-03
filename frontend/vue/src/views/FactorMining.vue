<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { miningApi, factorsApi } from '@/services/factors'
import { usePolling, useStatusColor } from '../composables'

interface MiningJob {
  id: string; name: string; stock_pool: string;
  status: 'running' | 'completed' | 'failed' | 'cancelled';
  progress: number; created_at: string; completed_at: string | null;
  total_candidates: number; passed: number;
  results: Array<{ name: string; category: string; ic_mean: number; ic_ir: number; ic_positive_ratio: number; score: number; passed: boolean; symbol_count: number; date_count: number; params?: Record<string, any> }>;
  error: string | null;
}

const router = useRouter()
const { statusColor } = useStatusColor()
const jobs = ref<MiningJob[]>([])
const pools = ref<any[]>([])
const loading = ref(false)
const expandedJobs = ref<Set<string>>(new Set())
const showCreate = ref(false)
const submitError = ref('')
const submitting = ref(false)
const newJob = ref({ name: '', stock_pool: '', min_abs_ic: 0.02, min_ir: 0.15, min_symbols: 50 })

async function loadData() {
  loading.value = true
  try {
    const jobsRes = await miningApi.listJobs()
    jobs.value = ((jobsRes as any).jobs || []).map((j: any) => {
      const params = j.params || {}; const metrics = j.metrics || {}
      const jobError = metrics.error || j.error || null
      const results = (metrics.top_factors || []).map((tf: any) => ({
        name: tf.name, category: 'mining', ic_mean: tf.ic_mean || 0, ic_ir: tf.ic_ir || 0,
        ic_positive_ratio: tf.ic_positive_ratio || 0, score: tf.score || 0, passed: true,
        symbol_count: 0, date_count: 0, params: {},
      })) || []
      return {
        id: j.id, name: j.name, stock_pool: params.stock_pool || 'all', status: j.status,
        progress: j.progress ?? 0, created_at: j.created_at?.slice(0, 19).replace('T', ' ') || '',
        completed_at: j.completed_at?.slice(0, 19).replace('T', ' ') || null,
        total_candidates: metrics.total_candidates || 0, passed: metrics.passed || 0,
        results: results.sort((a: any, b: any) => b.score - a.score), error: jobError,
      }
    })
  } catch { jobs.value = [] } finally { loading.value = false }
}

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch { pools.value = [] }
}

async function startMining() {
  if (!newJob.value.name) return
  submitting.value = true; submitError.value = ''
  try {
    await miningApi.createJob({ name: newJob.value.name, stock_pool: newJob.value.stock_pool, min_abs_ic: newJob.value.min_abs_ic, min_ir: newJob.value.min_ir, min_symbols: newJob.value.min_symbols })
    showCreate.value = false; newJob.value = { name: '', stock_pool: '', min_abs_ic: 0.02, min_ir: 0.15, min_symbols: 50 }
    await loadData()
  } catch (e: any) { submitError.value = e?.response?.data?.detail || e?.message || 'Failed to start mining job' }
  finally { submitting.value = false }
}

function toggleExpand(jobId: string) {
  if (expandedJobs.value.has(jobId)) expandedJobs.value.delete(jobId)
  else expandedJobs.value.add(jobId)
  expandedJobs.value = new Set(expandedJobs.value)
}

function goToAnalysis(factorName: string) { router.push(`/factor/${encodeURIComponent(factorName)}`) }
function goToPortfolio(factors: string[]) { router.push({ path: '/factor-portfolio', query: { factors: factors.join(',') } }) }
function goToBacktest(factorName: string) { router.push(`/factor-backtest/${encodeURIComponent(factorName)}`) }

async function deployPassedFactors(factors: string[]) {
  // Load paper accounts and navigate to portfolio for deploy
  try {
    const accts = (await (await import('../services/data')).paperApi.listAccounts()) as any[]
    const accounts = Array.isArray(accts) ? accts : (accts as any).accounts || []
    if (accounts.length === 0) {
      alert('No paper accounts found. Create one first in Paper Trading.')
      return
    }
    // Navigate to portfolio with deploy param for first account
    router.push({
      path: '/factor-portfolio',
      query: { factors: factors.slice(0, 10).join(','), deploy: accounts[0].id },
    })
  } catch (e) {
    alert('Failed to load paper accounts')
  }
}

async function retryJob(job: MiningJob) {
  if (!confirm(`Retry mining job "${job.name}"?`)) return
  submitting.value = true
  try {
    await miningApi.createJob({
      name: `${job.name}-retry`,
      stock_pool: job.stock_pool === 'all' ? '' : job.stock_pool,
      min_abs_ic: 0.02, min_ir: 0.15, min_symbols: 50,
    })
    await loadData()
  } catch (e: any) {
    alert('Retry failed: ' + (e?.response?.data?.detail || 'Unknown error'))
  } finally {
    submitting.value = false
  }
}

const { start: startPolling, stop: stopPolling } = usePolling(async () => {
  const hasRunning = jobs.value.some(j => j.status === 'running')
  if (hasRunning) await loadData()
}, 3000)

onMounted(() => { loadData(); loadPools(); startPolling() })
onUnmounted(stopPolling)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Factor Mining</h2>
      <button class="btn btn-primary btn-sm" @click="showCreate = true">+ New Mining Job</button>
    </div>
    <p class="section-desc">Explores factor parameter space and screens by IC quality. Passing factors are automatically saved to the registry.</p>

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

    <div v-if="loading && jobs.length === 0" class="loading">Loading...</div>
    <div v-else-if="jobs.length === 0" class="empty-state">No mining jobs yet. Click "+ New Mining Job" to start.</div>
    <div v-else>
      <div v-for="job in jobs" :key="job.id" class="card mining-job">
        <div class="job-header">
          <div class="job-title-row">
            <button class="expand-btn" @click="toggleExpand(job.id)">
              <span class="expand-arrow" :class="{ open: expandedJobs.has(job.id) }">▸</span>
              <span class="job-name">{{ job.name }}</span>
            </button>
            <span class="badge pool-badge">{{ job.stock_pool || 'all' }}</span>
            <span class="status-dot" :style="{ background: statusColor(job.status) }">{{ job.status }}</span>
          </div>
        </div>

        <div v-if="job.status === 'running'" class="progress-section">
          <div class="progress-bar"><div class="progress-fill" :style="{ width: job.progress + '%' }"></div></div>
          <div class="progress-stats">
            <span>Progress: {{ job.progress }}%</span>
            <span>Evaluated: {{ job.results.length }} / {{ job.total_candidates }}</span>
            <span>Passed so far: <strong class="pass-count">{{ job.passed }}</strong></span>
          </div>
        </div>

        <div v-if="job.error" class="error-msg">
          <span class="error-icon">!</span> {{ job.error }}
          <button class="btn btn-xs btn-retry" @click.stop="retryJob(job)">Retry</button>
        </div>

        <div v-if="expandedJobs.has(job.id)" class="results-section">
          <div v-if="job.status === 'running' && job.results.length > 0" class="live-results">
            <div class="results-header"><span class="live-indicator">● Live</span><span>{{ job.results.length }} / {{ job.total_candidates }} evaluated</span></div>
            <table>
              <thead><tr><th>#</th><th>Factor</th><th>Category</th><th>IC Mean</th><th>IC IR</th><th>Hit Rate</th><th>Score</th><th>Status</th></tr></thead>
              <tbody>
                <tr v-for="(r, idx) in job.results" :key="r.name" :class="{ passed: r.passed }">
                  <td>{{ idx + 1 }}</td>
                  <td class="mono"><span class="factor-link" @click="goToAnalysis(r.name)">{{ r.name }}</span></td>
                  <td>{{ r.category }}</td>
                  <td :class="r.ic_mean >= 0 ? 'pos' : 'neg'">{{ r.ic_mean.toFixed(4) }}</td>
                  <td :class="r.ic_ir >= 0 ? 'pos' : 'neg'">{{ r.ic_ir.toFixed(4) }}</td>
                  <td>{{ (r.ic_positive_ratio * 100).toFixed(1) }}%</td>
                  <td><strong>{{ r.score.toFixed(1) }}</strong></td>
                  <td><span v-if="r.passed" class="pass-badge">PASS</span><span v-else class="fail-label">filtered</span></td>
                </tr>
              </tbody>
            </table>
          </div>

          <div v-else-if="job.status === 'completed' && job.results.length > 0" class="completed-results">
            <div class="results-header"><span>{{ job.results.length }} factors evaluated</span><span class="pass-summary"><strong class="pass-count">{{ job.passed }}</strong> passed screening</span></div>
            <div v-if="job.results.some(r => r.passed)" class="factor-group">
              <h4 class="group-title">
                ✓ Passed Factors ({{ job.passed }})
                <span class="action-group">
                  <button class="btn btn-xs btn-portfolio" @click="goToPortfolio(job.results.filter(r => r.passed).map(r => r.name))" title="Build portfolio with these factors">Portfolio</button>
                  <button class="btn btn-xs btn-deploy" @click="deployPassedFactors(job.results.filter(r => r.passed).map(r => r.name))" title="Deploy to paper trading account">Deploy</button>
                </span>
              </h4>
              <table>
                <thead><tr><th>#</th><th>Factor</th><th>Category</th><th>IC Mean</th><th>IC IR</th><th>Hit Rate</th><th>Score</th><th>Action</th></tr></thead>
                <tbody>
                  <tr v-for="(r, idx) in job.results.filter(r => r.passed)" :key="r.name" class="passed-row">
                    <td>{{ idx + 1 }}</td>
                    <td class="mono"><span class="factor-link" @click="goToAnalysis(r.name)">{{ r.name }}</span></td>
                    <td>{{ r.category }}</td>
                    <td :class="r.ic_mean >= 0 ? 'pos' : 'neg'">{{ r.ic_mean.toFixed(4) }}</td>
                    <td :class="r.ic_ir >= 0 ? 'pos' : 'neg'">{{ r.ic_ir.toFixed(4) }}</td>
                    <td>{{ (r.ic_positive_ratio * 100).toFixed(1) }}%</td>
                    <td><strong>{{ r.score.toFixed(1) }}</strong></td>
                    <td class="factor-actions">
                      <button class="btn btn-xs" @click="goToBacktest(r.name)">BT</button>
                      <button class="btn btn-xs" @click="goToAnalysis(r.name)">Analyze</button>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div v-if="job.results.some(r => !r.passed)" class="factor-group">
              <h4 class="group-title">Filtered Out ({{ job.results.length - job.passed }})</h4>
              <table>
                <thead><tr><th>#</th><th>Factor</th><th>Category</th><th>IC Mean</th><th>IC IR</th><th>Score</th></tr></thead>
                <tbody>
                  <tr v-for="(r, idx) in job.results.filter(r => !r.passed)" :key="r.name">
                    <td>{{ idx + 1 }}</td>
                    <td class="mono"><span class="factor-link" @click="goToAnalysis(r.name)">{{ r.name }}</span></td>
                    <td>{{ r.category }}</td>
                    <td :class="r.ic_mean >= 0 ? 'pos' : 'neg'">{{ r.ic_mean.toFixed(4) }}</td>
                    <td :class="r.ic_ir >= 0 ? 'pos' : 'neg'">{{ r.ic_ir.toFixed(4) }}</td>
                    <td>{{ r.score.toFixed(1) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <div v-else-if="job.status === 'completed' && job.results.length === 0" class="no-results">No factors evaluated. Check error logs.</div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.section-desc { font-size: 12px; color: var(--text2); margin-bottom: 16px; }
.mining-job { margin-bottom: 12px; cursor: default; }
.job-title-row { display: flex; align-items: center; gap: 8px; }
.expand-btn { background: none; border: none; cursor: pointer; padding: 0; display: flex; align-items: center; gap: 4px; }
.expand-arrow { font-size: 10px; transition: transform 0.2s; display: inline-block; }
.expand-arrow.open { transform: rotate(90deg); }
.job-name { font-weight: 600; font-size: 13px; color: var(--text); }
.pool-badge { font-size: 9px; background: var(--hover); padding: 2px 6px; border-radius: 3px; }
.status-dot { font-size: 10px; padding: 2px 8px; border-radius: 3px; color: white; text-transform: capitalize; }
.progress-section { margin: 8px 0; }
.progress-bar { height: 4px; background: var(--border); border-radius: 2px; }
.progress-fill { height: 100%; background: var(--primary); border-radius: 2px; transition: width 0.3s; }
.progress-stats { display: flex; gap: 16px; font-size: 11px; color: var(--text2); margin-top: 4px; }
.pass-count { color: #059669; }
.error-msg { font-size: 11px; color: #dc2626; margin-top: 8px; display: flex; align-items: center; gap: 6px; }
.error-icon { display: inline-flex; align-items: center; justify-content: center; width: 16px; height: 16px; border-radius: 50%; background: #dc2626; color: white; font-size: 10px; font-weight: 700; flex-shrink: 0; }
.btn-retry { background: #f59e0b; color: #000; }
.results-section { margin-top: 12px; }
.results-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 11px; color: var(--text2); }
.live-indicator { color: #dc2626; font-weight: 600; animation: pulse 1.5s infinite; }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }
table { width: 100%; border-collapse: collapse; font-size: 11px; }
th { text-align: left; padding: 5px 8px; color: var(--text2); font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
td { padding: 4px 8px; border-bottom: 1px solid var(--border); }
.mono { font-family: var(--mono); }
.pos { color: #059669; }
.neg { color: #dc2626; }
.passed { background: rgba(5, 150, 105, 0.05); }
.passed-row { background: rgba(5, 150, 105, 0.08); }
.factor-link { color: var(--primary); cursor: pointer; text-decoration: none; font-weight: 500; }
.factor-link:hover { text-decoration: underline; }
.pass-badge { font-size: 9px; padding: 1px 5px; border-radius: 2px; background: #059669; color: white; font-weight: 600; }
.fail-label { font-size: 9px; color: var(--text2); }
.factor-group { margin-top: 12px; }
.group-title { font-size: 12px; margin: 0 0 6px; color: var(--text); }
.group-title:first-child { color: #059669; }
.no-results { text-align: center; padding: 20px; color: var(--text2); font-size: 12px; }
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
.empty-state { text-align: center; padding: 40px; color: var(--text2); font-size: 12px; }
.loading { text-align: center; padding: 30px; color: var(--text2); }
.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: var(--primary); color: white; }
.btn-portfolio { background: #8b5cf6; color: white; }
.btn-deploy { background: #059669; color: white; }
.factor-actions { display: flex; gap: 4px; }
.action-group { margin-left: 8px; display: inline-flex; gap: 4px; }
</style>
