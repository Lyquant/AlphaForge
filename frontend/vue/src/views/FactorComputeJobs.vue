<script setup lang="ts">
/**
 * Factor Compute Jobs — monitor factor computation jobs.
 * Shows status, progress, logs, duration.
 */
import { ref, computed, onMounted } from 'vue'
import { factorsApi } from '@/services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

interface ComputeJob {
  id: string
  library_id: string
  library_name: string
  stock_pool: string
  status: string
  progress: number
  total_factors: number
  computed_factors: number
  error: string
  created_at: string
  started_at: string | null
  completed_at: string | null
  duration_seconds: number | null
}

const jobs = ref<ComputeJob[]>([])
const loading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')
const selectedJob = ref<ComputeJob | null>(null)
const jobLogs = ref<any[]>([])
const logsLoading = ref(false)

async function loadJobs() {
  loading.value = true
  try {
    const resp = await factorsApi.listComputeJobs(statusFilter.value || undefined, 200) as any
    jobs.value = (resp.jobs || []).map((j: any) => ({
      ...j,
      created_at: j.created_at?.slice(0, 19).replace('T', ' ') || '',
      started_at: j.started_at?.slice(0, 19).replace('T', ' ') || null,
      completed_at: j.completed_at?.slice(0, 19).replace('T', ' ') || null,
    }))
  } catch(_e) { /* ignored */ }
  finally { loading.value = false }
}

const filteredJobs = computed(() => {
  let result = [...jobs.value]
  if (statusFilter.value) result = result.filter(j => j.status === statusFilter.value)
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    result = result.filter(j =>
      j.id.toLowerCase().includes(q) ||
      (j.library_name || '').toLowerCase().includes(q) ||
      (j.stock_pool || '').toLowerCase().includes(q)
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

async function viewJob(job: ComputeJob) {
  selectedJob.value = job
  logsLoading.value = true
  try {
    const resp = await factorsApi.getComputeJob(job.id, 200) as any
    jobLogs.value = resp.logs || []
  } catch(_e) { jobLogs.value = [] }
  finally { logsLoading.value = false }
}

async function deleteJob(id: string) {
  if (!confirm('Delete this compute job?')) return
  try { await factorsApi.deleteComputeJob(id); await loadJobs(); selectedJob.value = null } catch(_e) { /* ignored */ }
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }
function fmtDuration(s: number | null) {
  if (s == null) return '—'
  const m = Math.floor(s / 60)
  return m > 0 ? `${m}m ${s % 60}s` : `${s}s`
}

onMounted(async () => { await loadJobs() })
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Compute Jobs</h2>
        <span class="stats">Factor computation job history and logs</span>
      </div>
      <div style="display: flex; gap: 8px;">
        <button v-if="selectedJob" class="btn btn-sm" @click="selectedJob = null">← Back to List</button>
        <button class="btn btn-sm" @click="loadJobs">↻ Refresh</button>
        <button class="btn btn-primary btn-sm" @click="$router.push('/factor-registry')">Go to Registry</button>
      </div>
    </div>

    <!-- Stats -->
    <div class="stats-row">
      <div class="stat-card"><span class="stat-value">{{ stats.total }}</span><span class="stat-label">Total</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--green)">{{ stats.completed }}</span><span class="stat-label">Completed</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--amber)">{{ stats.running }}</span><span class="stat-label">Running</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--red)">{{ stats.failed }}</span><span class="stat-label">Failed</span></div>
    </div>

    <!-- ═══ Job List ═══ -->
    <template v-if="!selectedJob">
      <div class="toolbar">
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search jobs..." />
        <div class="filter-row">
          <span class="filter-label">Status:</span>
          <button class="filter-btn" :class="{ active: statusFilter === '' }" @click="statusFilter = ''">All</button>
          <button v-for="s in ['running','completed','failed']" :key="s" class="filter-btn" :class="{ active: statusFilter === s }" @click="statusFilter = statusFilter === s ? '' : s">{{ s }}</button>
        </div>
      </div>

      <div v-if="loading" class="loading">Loading...</div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state">
        <p>No compute jobs yet. Trigger factor computation from the Registry.</p>
      </div>
      <div v-else class="table-wrap">
        <table class="af">
          <thead>
            <tr>
              <th style="width:120px">ID</th>
              <th>Library</th>
              <th style="width:100px">Pool</th>
              <th style="width:90px">Status</th>
              <th style="width:120px">Progress</th>
              <th style="width:80px">Factors</th>
              <th style="width:80px">Duration</th>
              <th style="width:140px">Created</th>
              <th style="width:100px">Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j)" class="clickable-row">
              <td class="mono job-id">{{ j.id }}</td>
              <td class="name-cell">{{ j.library_name || j.library_id || '—' }}</td>
              <td>{{ j.stock_pool || 'All' }}</td>
              <td><span class="status-badge" :class="'status-' + j.status">{{ j.status }}</span></td>
              <td>
                <div class="progress-cell">
                  <div class="progress-bar">
                    <div class="progress-fill" :style="{ width: j.progress + '%' }"></div>
                  </div>
                  <span>{{ j.progress }}%</span>
                </div>
              </td>
              <td class="mono">{{ j.computed_factors }}/{{ j.total_factors }}</td>
              <td class="mono">{{ fmtDuration(j.duration_seconds) }}</td>
              <td class="mono">{{ fmtDate(j.created_at) }}</td>
              <td class="actions-cell" @click.stop>
                <button class="btn btn-xs" @click="viewJob(j)">View</button>
                <button class="btn btn-xs btn-danger" @click="deleteJob(j.id)">×</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <!-- ═══ Job Detail ═══ -->
    <template v-if="selectedJob">
      <div class="detail-section">
        <div class="card">
          <div class="card-header"><span class="card-title">Job: {{ selectedJob.id }}</span></div>
          <div class="detail-grid">
            <div class="detail-item">
              <span class="detail-label">Status</span>
              <span class="status-badge" :class="'status-' + selectedJob.status">{{ selectedJob.status }}</span>
            </div>
            <div class="detail-item">
              <span class="detail-label">Library</span>
              <span class="mono">{{ selectedJob.library_name || selectedJob.library_id || '—' }}</span>
            </div>
            <div class="detail-item">
              <span class="detail-label">Stock Pool</span>
              <span>{{ selectedJob.stock_pool || 'All' }}</span>
            </div>
            <div class="detail-item">
              <span class="detail-label">Progress</span>
              <div class="detail-progress">
                <div class="progress-bar wide">
                  <div class="progress-fill" :style="{ width: selectedJob.progress + '%' }"></div>
                </div>
                <span class="mono">{{ selectedJob.progress }}% ({{ selectedJob.computed_factors }}/{{ selectedJob.total_factors }})</span>
              </div>
            </div>
            <div class="detail-item">
              <span class="detail-label">Created</span>
              <span class="mono">{{ fmtDate(selectedJob.created_at) }}</span>
            </div>
            <div class="detail-item">
              <span class="detail-label">Started</span>
              <span class="mono">{{ selectedJob.started_at ? fmtDate(selectedJob.started_at) : '—' }}</span>
            </div>
            <div class="detail-item">
              <span class="detail-label">Completed</span>
              <span class="mono">{{ selectedJob.completed_at ? fmtDate(selectedJob.completed_at) : '—' }}</span>
            </div>
            <div class="detail-item">
              <span class="detail-label">Duration</span>
              <span class="mono">{{ fmtDuration(selectedJob.duration_seconds) }}</span>
            </div>
            <div v-if="selectedJob.error" class="detail-item error">
              <span class="detail-label">Error</span>
              <span class="error-text">{{ selectedJob.error }}</span>
            </div>
          </div>
        </div>

        <div class="card log-card">
          <div class="card-header"><span class="card-title">Logs ({{ jobLogs.length }} entries)</span></div>
          <div v-if="logsLoading" class="loading-sm">Loading logs...</div>
          <div v-else-if="jobLogs.length === 0" class="empty-sm">No logs available</div>
          <div v-else class="log-container">
            <div v-for="(log, i) in jobLogs" :key="i" class="log-line">
              <span class="log-ts">{{ log?.log_ts?.slice(11, 19) || '' }}</span>
              <span class="log-msg">{{ log?.log_msg || log }}</span>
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

.stats-row { display: flex; gap: 8px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; text-align: center; }
.stat-value { font-size: 22px; font-weight: 700; display: block; }
.stat-label { font-size: 11px; color: var(--text2); }

.toolbar { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; }
.filter-row { display: flex; align-items: center; gap: 4px; }
.filter-label { font-size: 11px; color: var(--text2); }
.filter-btn { padding: 3px 8px; font-size: 10px; border: 1px solid var(--border); border-radius: 4px; background: var(--card); color: var(--text2); cursor: pointer; }
.filter-btn.active { background: var(--primary); color: white; border-color: var(--primary); }
.search-input { flex: 1; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; }

.table-wrap { overflow-x: auto; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.af th { text-align: left; padding: 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.clickable-row { cursor: pointer; }
.clickable-row:hover td { background: var(--hover); }
.job-id { font-weight: 600; font-size: 10px; font-family: var(--mono); }
.name-cell { font-weight: 500; max-width: 200px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.actions-cell { white-space: nowrap; }

.progress-cell { display: flex; align-items: center; gap: 6px; }
.progress-bar { height: 6px; background: var(--border); border-radius: 3px; overflow: hidden; }
.progress-bar.wide { width: 120px; display: inline-block; vertical-align: middle; }
.progress-fill { height: 100%; background: var(--primary); border-radius: 3px; transition: width 0.3s; }

.status-badge { font-size: 10px; padding: 2px 8px; border-radius: 3px; color: white; text-transform: capitalize; }
.status-completed { background: var(--green); }
.status-failed { background: var(--red); }
.status-pending { background: var(--amber); }
.status-running { background: #3b82f6; }

.detail-section { display: flex; flex-direction: column; gap: 12px; }
.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-title { font-size: 13px; font-weight: 600; }

.detail-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px; }
.detail-item { display: flex; flex-direction: column; gap: 4px; padding: 8px; background: var(--bg); border-radius: 6px; }
.detail-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.detail-item.error { grid-column: 1 / -1; }
.error-text { color: #dc2626; font-size: 12px; }
.detail-progress { display: flex; align-items: center; gap: 8px; }

.log-card { padding: 0; overflow: hidden; }
.log-card .card-header { padding: 14px; margin-bottom: 0; border-bottom: 1px solid var(--border); }
.log-container { max-height: 400px; overflow-y: auto; font-family: var(--mono); font-size: 10px; background: #0f172a; padding: 8px 14px; }
.log-line { display: flex; gap: 8px; line-height: 1.5; padding: 1px 0; }
.log-ts { color: #64748b; min-width: 60px; flex-shrink: 0; }
.log-msg { color: #e2e8f0; word-break: break-all; }

.loading { text-align: center; padding: 60px; color: var(--text2); }
.empty-state { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.loading-sm { text-align: center; color: var(--text2); font-size: 12px; padding: 16px; }
.empty-sm { text-align: center; color: var(--text2); font-size: 12px; padding: 16px; }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.btn-xs.btn-danger { background: var(--red); color: white; }
.btn-xs:hover { opacity: 0.85; }

.mono { font-family: var(--mono); }
</style>
