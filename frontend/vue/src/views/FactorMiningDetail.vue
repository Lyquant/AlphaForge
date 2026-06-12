<script setup lang="ts">
/**
 * Factor Mining Detail — view a single mining job's results.
 */
import { ref, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'
import { miningApi } from '@/services/factors'
import { usePolling, useStatusColor, useFormatting } from '../composables'
import { paperApi } from '@/services/data'

interface MiningResult {
  name: string; category: string; ic_mean: number; ic_ir: number;
  ic_positive_ratio: number; score: number; passed: boolean;
}

interface MiningJob {
  id: string; name: string; stock_pool: string;
  status: 'running' | 'completed' | 'failed' | 'cancelled' | 'queued';
  progress: number; created_at: string; completed_at: string | null;
  total_candidates: number; passed: number; duration_seconds: number;
  error: string | null;
  results: MiningResult[];
  // Original params for retry
  min_abs_ic: number; min_ir: number; min_symbols: number;
}

const route = useRoute()
const router = useRouter()
const { statusColor } = useStatusColor()
const { fmtDuration } = useFormatting()

const job = ref<MiningJob | null>(null)
const loading = ref(true)

async function loadData() {
  try {
    const raw = await miningApi.getJob(route.params.id as string) as any
    const params = raw.params || {}
    const metrics = raw.metrics || {}
    const results = (metrics.top_factors || []).map((tf: any) => ({
      name: tf.name, category: 'mining', ic_mean: tf.ic_mean || 0, ic_ir: tf.ic_ir || 0,
      ic_positive_ratio: tf.ic_positive_ratio || 0, score: tf.score || 0,
      passed: tf.ic_mean !== undefined && Math.abs(tf.ic_mean) >= (params.min_abs_ic || 0.02) && Math.abs(tf.ic_ir || 0) >= (params.min_ir || 0.1),
    }))

    job.value = {
      id: raw.id, name: raw.name, stock_pool: params.stock_pool || 'all',
      status: raw.status, progress: raw.progress ?? 0,
      created_at: raw.created_at?.slice(0, 19).replace('T', ' ') || '',
      completed_at: raw.completed_at?.slice(0, 19).replace('T', ' ') || null,
      total_candidates: metrics.total_candidates || 0,
      passed: metrics.passed || 0,
      duration_seconds: raw.duration_seconds || 0,
      error: metrics.error || raw.error || null,
      results: results.sort((a: any, b: any) => b.score - a.score),
      min_abs_ic: params.min_abs_ic ?? 0.02,
      min_ir: params.min_ir ?? 0.15,
      min_symbols: params.min_symbols ?? 50,
    }
  } catch(_e) { job.value = null }
  finally { loading.value = false }
}

async function cancelJob() {
  if (!job.value) return
  try { await miningApi.cancelJob(job.value.id); await loadData() } catch(_e) { /* ignored */ }
}

async function retryJob() {
  if (!job.value) return
  try {
    await miningApi.createJob({
      name: `${job.value.name}-retry`,
      stock_pool: job.value.stock_pool === 'all' ? '' : job.value.stock_pool,
      min_abs_ic: job.value.min_abs_ic,
      min_ir: job.value.min_ir,
      min_symbols: job.value.min_symbols,
    })
    router.push('/factor-mining')
  } catch (e: any) {
    alert('Retry failed: ' + (e?.response?.data?.detail || 'Unknown error'))
  }
}

function goBack() { router.push('/factor-mining') }
function goToAnalysis(name: string) { router.push(`/factor/${encodeURIComponent(name)}`) }
function goToBacktest(name: string) { router.push(`/factor-group-backtest/${encodeURIComponent(name)}`) }

async function deployPassedFactors() {
  if (!job.value) return
  const factors = job.value.results.filter(r => r.passed).map(r => r.name)
  if (factors.length === 0) { alert('No passed factors to deploy'); return }
  try {
    const accts = await paperApi.listAccounts() as any
    const accounts = Array.isArray(accts) ? accts : (accts as any).accounts || []
    if (accounts.length === 0) { alert('No paper accounts. Create one first.'); return }
    router.push({ path: '/factor-combination', query: { factors: factors.slice(0, 10).join(','), deploy: accounts[0].id } })
  } catch(_e) { alert('Failed to load paper accounts') }
}

function goToPortfolio() {
  if (!job.value) return
  const factors = job.value.results.filter(r => r.passed).map(r => r.name)
  if (factors.length === 0) { alert('No passed factors'); return }
  router.push({ path: '/factor-combination', query: { factors: factors.join(',') } })
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }

const { start, stop } = usePolling(async () => {
  if (job.value && (job.value.status === 'running' || job.value.status === 'queued')) {
    await loadData()
  }
}, 3000)

onMounted(async () => { await loadData(); start() })
onUnmounted(stop)
</script>

<template>
  <ResearchWorkflowNav />
  <div v-if="loading" class="loading-page"><p>Loading job details...</p></div>

  <div v-else-if="job" class="mining-detail-page">
    <!-- Header -->
    <div class="page-header">
      <div class="header-left">
        <button class="btn btn-sm" @click="goBack">← Back</button>
        <h2>{{ job.name }}</h2>
        <span class="badge job-id">{{ job.id }}</span>
        <span class="status-badge" :class="'status-' + job.status">{{ job.status }}</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-sm" @click="router.push('/factor-screening')" title="Screening">Screening</button>
        <button v-if="job.status === 'running' || job.status === 'queued'" class="btn btn-danger btn-sm" @click="cancelJob">Cancel</button>
        <button v-else-if="job.status === 'failed'" class="btn btn-primary btn-sm" @click="retryJob">Retry</button>
      </div>
    </div>

    <!-- Job Info -->
    <div class="info-grid">
      <div class="info-card"><span class="info-label">Status</span><span class="info-value"><span class="status-badge" :class="'status-' + job.status">{{ job.status }}</span></span></div>
      <div class="info-card"><span class="info-label">Progress</span><span class="info-value">{{ Math.round(job.progress) }}%</span></div>
      <div class="info-card"><span class="info-label">Stock Pool</span><span class="info-value">{{ job.stock_pool || 'all' }}</span></div>
      <div class="info-card"><span class="info-label">Duration</span><span class="info-value">{{ fmtDuration(job.duration_seconds) }}</span></div>
      <div class="info-card"><span class="info-label">Created</span><span class="info-value mono">{{ fmtDate(job.created_at) }}</span></div>
      <div class="info-card"><span class="info-label">Completed</span><span class="info-value mono">{{ fmtDate(job.completed_at || '') }}</span></div>
      <div class="info-card"><span class="info-label">Total Evaluated</span><span class="info-value">{{ job.total_candidates }}</span></div>
      <div class="info-card"><span class="info-label">Passed</span><span class="info-value pass-count">{{ job.passed }}</span></div>
    </div>

    <!-- Progress Bar -->
    <div v-if="job.status === 'running' || job.status === 'queued'" class="progress-section">
      <div class="progress-bar-bg"><div class="progress-fill" :style="{ width: job.progress + '%' }"></div></div>
      <span class="progress-pct">{{ Math.round(job.progress) }}%</span>
    </div>

    <!-- Error -->
    <div v-if="job.error" class="error-card">
      <span class="error-icon">!</span> {{ job.error }}
    </div>

    <!-- Results -->
    <div v-if="job.results.length > 0">
      <!-- Passed Factors -->
      <div v-if="job.results.some(r => r.passed)" class="results-card passed-section">
        <div class="results-header">
          <span class="pass-title">✓ Passed Factors ({{ job.passed }})</span>
          <div class="result-actions">
            <button class="btn btn-xs btn-portfolio" @click="goToPortfolio">Portfolio</button>
            <button class="btn btn-xs btn-deploy" @click="deployPassedFactors">Deploy</button>
          </div>
        </div>
        <table class="af results-table">
          <thead>
            <tr><th>#</th><th>Factor</th><th>IC Mean</th><th>IC IR</th><th>Hit Rate</th><th>Score</th><th style="width:100px">Actions</th></tr>
          </thead>
          <tbody>
            <tr v-for="(r, idx) in job.results.filter(r => r.passed)" :key="r.name" class="passed-row">
              <td>{{ idx + 1 }}</td>
              <td class="mono factor-name"><span class="factor-link" @click="goToAnalysis(r.name)">{{ r.name }}</span></td>
              <td :class="r.ic_mean >= 0 ? 'pos' : 'neg'">{{ r.ic_mean.toFixed(4) }}</td>
              <td :class="r.ic_ir >= 0 ? 'pos' : 'neg'">{{ r.ic_ir.toFixed(2) }}</td>
              <td>{{ (r.ic_positive_ratio * 100).toFixed(1) }}%</td>
              <td><strong>{{ r.score.toFixed(1) }}</strong></td>
              <td class="factor-actions">
                <button class="btn btn-xs" @click="goToBacktest(r.name)">BT</button>
                <button class="btn btn-xs" @click="goToAnalysis(r.name)">IC</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Filtered Out -->
      <div v-if="job.results.some(r => !r.passed)" class="results-card filtered-section">
        <div class="results-header"><span class="filter-title">Filtered Out ({{ job.results.length - job.passed }})</span></div>
        <table class="af results-table">
          <thead>
            <tr><th>#</th><th>Factor</th><th>IC Mean</th><th>IC IR</th><th>Score</th></tr>
          </thead>
          <tbody>
            <tr v-for="(r, idx) in job.results.filter(r => !r.passed)" :key="r.name">
              <td>{{ idx + 1 }}</td>
              <td class="mono factor-name"><span class="factor-link" @click="goToAnalysis(r.name)">{{ r.name }}</span></td>
              <td :class="r.ic_mean >= 0 ? 'pos' : 'neg'">{{ r.ic_mean.toFixed(4) }}</td>
              <td :class="r.ic_ir >= 0 ? 'pos' : 'neg'">{{ r.ic_ir.toFixed(2) }}</td>
              <td>{{ r.score.toFixed(1) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Live indicator -->
    <div v-if="job.status === 'running' && job.results.length > 0" class="live-indicator">
      <span class="live-dot">●</span> Live — {{ job.results.length }} / {{ job.total_candidates }} evaluated
    </div>

    <!-- No results -->
    <div v-if="job.status === 'completed' && job.results.length === 0" class="no-results">
      <p>No factors evaluated. Check error logs above.</p>
    </div>
  </div>

  <div v-else class="empty-state">
    <p>Job not found.</p>
    <button class="btn btn-sm" @click="goBack">← Back to Mining</button>
  </div>
</template>

<style scoped>
.loading-page { text-align: center; padding: 60px; color: var(--text2); }
.empty-state { text-align: center; padding: 60px; color: var(--text2); }

.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.header-left { display: flex; align-items: center; gap: 8px; }
.header-left h2 { margin: 0; font-size: 18px; }

.badge { font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 500; }
.job-id { background: var(--hover); color: var(--text2); }
.status-badge { font-size: 10px; padding: 2px 8px; border-radius: 3px; color: white; text-transform: capitalize; }
.status-running { background: var(--primary); }
.status-queued { background: var(--amber); }
.status-completed { background: var(--green); }
.status-failed { background: var(--red); }
.status-cancelled { background: var(--text2); }

.info-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 16px; }
.info-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 10px; display: flex; flex-direction: column; gap: 2px; }
.info-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.info-value { font-size: 14px; font-weight: 600; }
.pass-count { color: var(--green); }

.progress-section { display: flex; align-items: center; gap: 8px; margin-bottom: 16px; }
.progress-bar-bg { flex: 1; height: 6px; background: var(--border); border-radius: 3px; overflow: hidden; }
.progress-fill { height: 100%; background: var(--primary); border-radius: 3px; transition: width 0.3s; }
.progress-pct { font-size: 11px; font-weight: 600; color: var(--primary); min-width: 36px; text-align: right; }

.error-card { background: #fef2f2; border: 1px solid #fecaca; border-radius: var(--radius); padding: 10px 14px; margin-bottom: 16px; font-size: 12px; color: #dc2626; display: flex; align-items: center; gap: 8px; }
.error-icon { display: inline-flex; align-items: center; justify-content: center; width: 18px; height: 18px; border-radius: 50%; background: #dc2626; color: white; font-size: 10px; font-weight: 700; flex-shrink: 0; }

.results-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); margin-bottom: 12px; overflow: hidden; }
.passed-section { border-color: rgba(5, 150, 105, 0.3); }
.results-header { display: flex; justify-content: space-between; align-items: center; padding: 10px 14px; border-bottom: 1px solid var(--border); }
.pass-title { font-size: 12px; color: var(--green); font-weight: 600; }
.filter-title { font-size: 12px; color: var(--text2); font-weight: 600; }
.result-actions { display: flex; gap: 4px; }

.af { width: 100%; border-collapse: collapse; font-size: 11px; }
.results-table th { text-align: left; padding: 6px 10px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.results-table td { padding: 5px 10px; border-bottom: 1px solid var(--border); }
.passed-row { background: rgba(5, 150, 105, 0.06); }
.mono { font-family: var(--mono); }
.factor-name { font-weight: 500; }
.factor-link { color: var(--primary); cursor: pointer; text-decoration: none; }
.factor-link:hover { text-decoration: underline; }
.pos { color: var(--green); }
.neg { color: var(--red); }
.factor-actions { display: flex; gap: 4px; }

.live-indicator { display: flex; align-items: center; gap: 6px; font-size: 11px; color: var(--red); margin-top: 8px; }
.live-dot { animation: pulse 1.5s infinite; }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.4; } }

.no-results { text-align: center; padding: 40px; color: var(--text2); }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
.btn-danger { background: var(--red); }
.btn-portfolio { background: #8b5cf6; color: white; }
.btn-deploy { background: var(--green); color: white; }
</style>
