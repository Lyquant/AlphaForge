<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { sourcesApi, syncJobsApi, poolsApi } from '@/services/data'

interface SyncJob {
  id: string
  source_id: string
  target: string
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled'
  progress: number
  symbols: string[]
  start_date: string
  end_date: string
  created_at: string
  updated_at: string
  error: string | null
}

interface Pool {
  id: string
  name: string
  symbol_count: number
  symbols: string[]
}

const jobs = ref<SyncJob[]>([])
const pools = ref<Pool[]>([])
const pollingTimer = ref<ReturnType<typeof setInterval> | null>(null)
const showCreateJob = ref(false)

const qmtSourceId = ref('')

const newJob = ref({
  target: 'daily' as 'daily' | 'minute',
  symbols: '',
  pool_id: '',
  start_date: '',
  end_date: '',
  minute_freq: '5m',
})

// Auto-set default dates
const today = new Date().toISOString().slice(0, 10)
const thirtyAgo = new Date(Date.now() - 30 * 86400000).toISOString().slice(0, 10)
newJob.value.start_date = thirtyAgo
newJob.value.end_date = today

const templates = [
  { id: 'daily_30', name: 'Daily (30 days)', desc: 'Last 30 days daily bars', target: 'daily', days: 30, icon: '📈' },
  { id: 'daily_90', name: 'Daily (90 days)', desc: 'Last 90 days daily bars', target: 'daily', days: 90, icon: '📊' },
  { id: 'minute_5', name: '5-Min Bars', desc: 'Last 7 days 5-minute bars', target: 'minute', days: 7, icon: '⏱️' },
  { id: 'minute_1', name: '1-Min Bars', desc: 'Last 3 days 1-minute bars', target: 'minute', days: 3, icon: '⚡' },
]

const targetLabel = (t: string) => t === 'daily' ? 'Daily' : t === 'minute' ? 'Minute' : t
const targetBadge = (t: string) => t === 'daily' ? 'blue' : t === 'minute' ? 'purple' : 'blue'

const poolSymbols = computed(() => {
  if (!newJob.value.pool_id) return []
  const pool = pools.value.find(p => p.id === newJob.value.pool_id)
  return pool?.symbols || []
})

function getStatusBadge(status: string) {
  const map: Record<string, string> = { pending: 'blue', running: 'amber', completed: 'green', failed: 'red', cancelled: 'blue' }
  return map[status] || 'blue'
}

function formatDate(d: string) {
  if (!d || d === '-') return '-'
  return d.replace(/T/, ' ').slice(0, 16)
}

async function loadQMTSource() {
  try {
    const sources = await sourcesApi.list()
    if (sources.length > 0) {
      qmtSourceId.value = sources[0].id
    }
  } catch {
    qmtSourceId.value = ''
  }
}

async function loadPools() {
  try {
    const res = await poolsApi.list()
    pools.value = res.pools || []
  } catch {
    pools.value = []
  }
}

async function loadJobs() {
  try {
    const res = await syncJobsApi.list()
    jobs.value = ((res as any).jobs || []) as unknown as SyncJob[]
  } catch {
    jobs.value = []
  }
}

async function runTemplate(t: { target: string; days: number }) {
  newJob.value.target = t.target as 'daily' | 'minute'
  const end = new Date()
  const start = new Date(Date.now() - t.days * 86400000)
  newJob.value.end_date = end.toISOString().slice(0, 10)
  newJob.value.start_date = start.toISOString().slice(0, 10)
  showCreateJob.value = true
}

async function createJob() {
  if (!qmtSourceId.value) {
    alert('QMT data source not available')
    return
  }

  const manualSymbols = newJob.value.symbols
    ? newJob.value.symbols.split(',').map(s => s.trim()).filter(Boolean)
    : []
  const poolId = newJob.value.pool_id || ''

  const symbols = poolId ? [] : manualSymbols
  const totalSymbols = symbols.length || (poolId ? poolSymbols.value.length : 0)

  // Rate limit check
  if (totalSymbols > 100) {
    alert(`Too many symbols: ${totalSymbols} (max 100). Split into smaller batches.`)
    return
  }

  const startDate = newJob.value.start_date.replace(/-/g, '')
  const endDate = newJob.value.end_date.replace(/-/g, '')
  const days = Math.round((new Date(endDate).getTime() - new Date(startDate).getTime()) / 86400000)
  if (days > 730) {
    alert(`Date range too large: ${days} days (max 730). Split into smaller batches.`)
    return
  }

  try {
    await sourcesApi.sync(qmtSourceId.value, {
      source_id: qmtSourceId.value,
      target: newJob.value.target,
      symbols,
      pool_id: poolId,
      start_date: startDate,
      end_date: endDate,
      minute_freq: newJob.value.minute_freq,
    })
    showCreateJob.value = false
    newJob.value.symbols = ''
    newJob.value.pool_id = ''
    startPolling()
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Failed to start sync job')
  }
}

async function cancelJob(jobId: string) {
  try {
    await syncJobsApi.cancel(jobId)
    loadJobs()
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Cancel failed')
  }
}

function startPolling() {
  if (pollingTimer.value) return
  pollingTimer.value = setInterval(async () => {
    await loadJobs()
    const hasRunning = jobs.value.some(j => j.status === 'running' || j.status === 'pending')
    if (!hasRunning) {
      stopPolling()
    }
  }, 2000)
}

function stopPolling() {
  if (pollingTimer.value) {
    clearInterval(pollingTimer.value)
    pollingTimer.value = null
  }
  loadJobs()
}

onMounted(() => {
  loadQMTSource()
  loadPools()
  loadJobs()
})

onUnmounted(stopPolling)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Data Update</h2>
      <button class="btn btn-primary btn-sm" @click="showCreateJob = true">+ New Job</button>
    </div>

    <div class="section-title">Quick Templates</div>
    <div class="grid grid-4" style="margin-bottom: 20px;">
      <div v-for="t in templates" :key="t.id" class="template-card" @click="runTemplate(t)">
        <div class="template-icon">{{ t.icon }}</div>
        <div class="template-info">
          <div class="template-name">{{ t.name }}</div>
          <div class="template-desc">{{ t.desc }}</div>
        </div>
      </div>
    </div>

    <div class="section-title">Sync Jobs</div>
    <div class="card">
      <table class="af">
        <thead>
          <tr>
            <th>Target</th>
            <th>Status</th>
            <th>Progress</th>
            <th>Symbols</th>
            <th>Date Range</th>
            <th>Updated</th>
            <th style="width:100px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="j in jobs" :key="j.id">
            <td><span class="badge" :class="targetBadge(j.target)">{{ targetLabel(j.target) }}</span></td>
            <td><span class="badge" :class="getStatusBadge(j.status)">{{ j.status }}</span></td>
            <td>
              <div class="progress-cell">
                <div class="progress-bar-bg">
                  <div class="progress-bar" :class="j.status" :style="{ width: j.progress + '%' }"></div>
                </div>
                <span class="progress-text">{{ Math.round(j.progress) }}%</span>
              </div>
            </td>
            <td class="symbol-cell">{{ j.symbols?.length ? j.symbols.join(', ') : 'All' }}</td>
            <td class="date-cell">{{ j.start_date ? j.start_date + ' ~ ' + j.end_date : '-' }}</td>
            <td class="date-cell">{{ formatDate(j.updated_at) }}</td>
            <td class="actions-cell">
              <button v-if="j.status === 'running' || j.status === 'pending'" class="btn btn-xs btn-danger" @click="cancelJob(j.id)">Stop</button>
              <span v-else class="text-muted">-</span>
            </td>
          </tr>
        </tbody>
      </table>
      <div v-if="jobs.length === 0" class="empty-state">No sync jobs yet. Create one to start.</div>
      <div v-if="jobs.find(j => j.error && j.status === 'failed')" class="error-box">
        <strong>Last error:</strong> {{ jobs.find(j => j.error && j.status === 'failed')?.error }}
      </div>
    </div>

    <!-- Create Job Modal -->
    <div v-if="showCreateJob" class="modal-overlay" @click.self="showCreateJob = false">
      <div class="modal-content">
        <h3>Create Sync Job</h3>
        <div class="form-row">
          <label>Frequency</label>
          <select v-model="newJob.target" class="input">
            <option value="daily">Daily Bars</option>
            <option value="minute">Minute Bars</option>
          </select>
        </div>
        <div v-if="newJob.target === 'minute'" class="form-row">
          <label>Minute Period</label>
          <select v-model="newJob.minute_freq" class="input">
            <option value="1m">1 Minute</option>
            <option value="5m">5 Minutes</option>
            <option value="15m">15 Minutes</option>
            <option value="30m">30 Minutes</option>
            <option value="60m">60 Minutes</option>
          </select>
        </div>
        <div class="form-row">
          <label>Symbols (comma-sep)</label>
          <input v-model="newJob.symbols" class="input" :disabled="!!newJob.pool_id" placeholder="Empty = all available, e.g. 000001.SZ,600519.SH" />
        </div>
        <div class="form-row">
          <label>Or pick pool</label>
          <select v-model="newJob.pool_id" class="input" :disabled="!!newJob.symbols.trim()">
            <option value="">-- No pool (use symbols above) --</option>
            <option v-for="p in pools" :key="p.id" :value="p.id">{{ p.name }} ({{ p.symbol_count }} symbols)</option>
          </select>
        </div>
        <div v-if="poolSymbols.length > 0" class="symbol-tags-preview">
          <span v-for="s in poolSymbols.slice(0, 10)" :key="s" class="sym-tag">{{ s }}</span>
          <span v-if="poolSymbols.length > 10" class="sym-tag more">+{{ poolSymbols.length - 10 }}</span>
        </div>
        <div class="form-row">
          <label>Start Date</label>
          <input v-model="newJob.start_date" type="date" class="input" />
        </div>
        <div class="form-row">
          <label>End Date</label>
          <input v-model="newJob.end_date" type="date" class="input" />
        </div>
        <div class="info-note">
          Limits: max 100 symbols, max 730 days per job. Large ranges will be rejected.
        </div>
        <div class="dialog-actions">
          <button class="btn btn-sm" @click="showCreateJob = false">Cancel</button>
          <button class="btn btn-primary btn-sm" @click="createJob">Start Sync</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.section-title { font-size: 14px; font-weight: 600; color: var(--text); margin-bottom: 12px; }

.template-card {
  display: flex; align-items: center; gap: 12px;
  background: var(--card); border: 1px solid var(--border);
  border-radius: var(--radius); padding: 14px; cursor: pointer;
  transition: all 0.12s;
}
.template-card:hover { border-color: var(--primary); box-shadow: 0 2px 8px rgba(59,130,246,0.15); }
.template-icon { font-size: 24px; }
.template-name { font-size: 13px; font-weight: 600; }
.template-desc { font-size: 11px; color: var(--text2); }

.name-cell { font-weight: 500; }
.date-cell { font-size: 11px; color: var(--text2); }
.symbol-cell { font-family: var(--mono); font-size: 11px; max-width: 200px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.text-muted { color: var(--text2); }

.progress-cell { display: flex; align-items: center; gap: 8px; }
.progress-bar-bg { width: 60px; height: 6px; background: var(--bg); border-radius: 3px; overflow: hidden; }
.progress-bar { height: 100%; border-radius: 3px; transition: width 0.3s; }
.progress-bar.completed { background: var(--green); }
.progress-bar.running { background: var(--primary); animation: pulse 1.5s infinite; }
.progress-bar.failed { background: var(--red); }
.progress-text { font-size: 10px; color: var(--text2); }

@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.6; } }

.actions-cell { white-space: nowrap; }
.empty-state { padding: 20px; text-align: center; color: var(--text2); font-size: 13px; }

.error-box { margin-top: 12px; padding: 10px; background: #fef2f2; border: 1px solid #fecaca; border-radius: 6px; color: #c5221f; font-size: 12px; }

.info-note { font-size: 11px; color: var(--text2); background: var(--bg); padding: 8px 12px; border-radius: 6px; margin-top: 8px; }

.dialog-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
.form-row { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }
.form-row label { font-size: 13px; color: var(--text2); min-width: 110px; }
.input { flex: 1; padding: 6px 10px; font-size: 13px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); }

.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal-content { background: var(--card); border-radius: var(--radius); padding: 24px; width: 460px; box-shadow: var(--shadow); }
.modal-content h3 { margin: 0 0 16px; font-size: 16px; }

.symbol-tags-preview { display: flex; flex-wrap: wrap; gap: 4px; margin-top: -4px; margin-bottom: 10px; padding-left: 122px; }
.sym-tag { font-family: var(--mono); font-size: 10px; background: var(--selected-bg); color: var(--primary); border-radius: 3px; padding: 2px 6px; }
.sym-tag.more { background: #f0f0f0; color: var(--text2); }
</style>
