<script setup lang="ts">
import { ref } from 'vue'
import { sourcesApi, syncJobsApi } from '@/services/data'

interface DataSource {
  id: string
  name: string
  source_type: string
  status: 'active' | 'inactive' | 'error' | 'syncing'
  last_sync: string | null
  records: number
  coverage: string
  created_at: string
  config?: Record<string, any>
}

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

const sources = ref<DataSource[]>([])
const loading = ref(false)
const showAddSource = ref(false)
const syncJobs = ref<SyncJob[]>([])
const pollingTimer = ref<ReturnType<typeof setInterval> | null>(null)

const newSource = ref({ name: '', source_type: 'qmt', qmt_url: 'http://127.0.0.1:9000' })

async function loadSources() {
  loading.value = true
  try {
    sources.value = await sourcesApi.list()
  } catch {
    sources.value = []
  } finally {
    loading.value = false
  }
}

async function loadSyncJobs() {
  try {
    const res = await syncJobsApi.list()
    syncJobs.value = ((res as any).jobs || []) as unknown as SyncJob[]
  } catch {
    // ignore
  }
}

function getStatusBadge(status: string) {
  const map: Record<string, string> = { active: 'green', inactive: 'blue', error: 'red', syncing: 'amber' }
  return map[status] || 'blue'
}

async function syncSource(id: string) {
  const source = sources.value.find(s => s.id === id)
  if (!source) return

  try {
    // Default sync: last 30 days, all symbols if not specified
    const today = new Date()
    const endDate = today.toISOString().slice(0, 10).replace(/-/g, '')
    const startDate = new Date(today.getTime() - 30 * 86400000).toISOString().slice(0, 10).replace(/-/g, '')

    await sourcesApi.sync(id, {
      source_id: id,
      target: 'daily',
      symbols: [],
      start_date: startDate,
      end_date: endDate,
    })
    loadSources()
    startJobPolling()
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Sync failed')
  }
}

async function testConnection(id: string) {
  try {
    const res = await sourcesApi.testConnection(id)
    alert((res as any).message || 'Connection successful')
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Connection failed')
  }
}

async function deleteSource(id: string) {
  if (!confirm('Delete this data source?')) return
  try {
    await sourcesApi.delete(id)
    loadSources()
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Delete failed')
  }
}

async function addSource() {
  if (!newSource.value.name) return
  try {
    const config: Record<string, any> = {}
    if (newSource.value.source_type === 'qmt') {
      config.qmt_url = newSource.value.qmt_url || 'http://127.0.0.1:9000'
    }
    await sourcesApi.create({
      name: newSource.value.name,
      source_type: newSource.value.source_type,
      config,
    })
    showAddSource.value = false
    newSource.value = { name: '', source_type: 'qmt', qmt_url: 'http://127.0.0.1:9000' }
    loadSources()
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Add source failed')
  }
}

function startJobPolling() {
  if (pollingTimer.value) return
  pollingTimer.value = setInterval(async () => {
    await loadSyncJobs()
    const hasRunning = syncJobs.value.some(j => j.status === 'running' || j.status === 'pending')
    if (!hasRunning) {
      stopJobPolling()
      loadSources()
    }
  }, 2000)
}

function stopJobPolling() {
  if (pollingTimer.value) {
    clearInterval(pollingTimer.value)
    pollingTimer.value = null
  }
}

function hasRunningJob(sourceId: string) {
  return syncJobs.value.some(j => j.source_id === sourceId && (j.status === 'running' || j.status === 'pending'))
}

function getJobProgress(sourceId: string) {
  const job = syncJobs.value.find(j => j.source_id === sourceId && (j.status === 'running' || j.status === 'pending'))
  return job?.progress ?? 0
}

loadSources()
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Data Sources</h2>
      <button class="btn btn-primary btn-sm" @click="showAddSource = true">+ Add Source</button>
    </div>

    <div class="stats-row">
      <div class="stat-card stat-blue">
        <span class="stat-label">Total Sources</span>
        <span class="stat-value">{{ sources.length }}</span>
      </div>
      <div class="stat-card stat-green">
        <span class="stat-label">Active</span>
        <span class="stat-value">{{ sources.filter(s => s.status === 'active').length }}</span>
      </div>
      <div class="stat-card stat-purple">
        <span class="stat-label">Total Records</span>
        <span class="stat-value">{{ (sources.reduce((sum, s) => sum + (s.records || 0), 0) / 10000).toFixed(0) }}W</span>
      </div>
      <div class="stat-card stat-orange">
        <span class="stat-label">Syncing</span>
        <span class="stat-value">{{ sources.filter(s => s.status === 'syncing').length }}</span>
      </div>
    </div>

    <div class="card">
      <table class="af">
        <thead>
          <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Status</th>
            <th>Last Sync</th>
            <th>Records</th>
            <th>Coverage</th>
            <th style="width:200px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in sources" :key="s.id">
            <td class="name-cell">{{ s.name }}</td>
            <td><span class="badge blue">{{ s.source_type }}</span></td>
            <td>
              <span class="badge" :class="getStatusBadge(s.status)">{{ s.status }}</span>
              <div v-if="hasRunningJob(s.id)" class="mini-progress">
                <div class="mini-progress-bar" :style="{ width: getJobProgress(s.id) + '%' }"></div>
              </div>
            </td>
            <td class="date-cell">{{ s.last_sync ? s.last_sync.slice(0, 16).replace('T', ' ') : '-' }}</td>
            <td class="number-cell">{{ (s.records || 0).toLocaleString() }}</td>
            <td class="coverage-cell">{{ s.coverage || '-' }}</td>
            <td class="actions-cell">
              <button class="btn btn-xs" @click="testConnection(s.id)">Test</button>
              <button class="btn btn-xs btn-primary" @click="syncSource(s.id)" :disabled="hasRunningJob(s.id)">Sync</button>
              <button class="btn btn-xs btn-danger" @click="deleteSource(s.id)">Del</button>
            </td>
          </tr>
        </tbody>
      </table>
      <div v-if="sources.length === 0 && !loading" class="empty-state">
        No data sources configured. Click "Add Source" to get started.
      </div>
    </div>

    <div v-if="showAddSource" class="modal-overlay" @click.self="showAddSource = false">
      <div class="modal-content">
        <h3>Add Data Source</h3>
        <div class="form-row">
          <label>Name</label>
          <input v-model="newSource.name" class="input" placeholder="e.g. QMT Server" />
        </div>
        <div class="form-row">
          <label>Type</label>
          <select v-model="newSource.source_type" class="input">
            <option value="qmt">QMT (MiniQMT)</option>
            <option value="akshare">AkShare (Free)</option>
            <option value="baostock">BaoStock (Free)</option>
            <option value="tushare">Tushare</option>
            <option value="wind">Wind</option>
            <option value="joinquant">JoinQuant</option>
          </select>
        </div>
        <div v-if="newSource.source_type === 'qmt'" class="form-row">
          <label>QMT URL</label>
          <input v-model="newSource.qmt_url" class="input" placeholder="http://127.0.0.1:9000" />
        </div>
        <div class="dialog-actions">
          <button class="btn btn-sm" @click="showAddSource = false">Cancel</button>
          <button class="btn btn-primary btn-sm" @click="addSource">Add</button>
        </div>
      </div>
    </div>

    <div class="info-section">
      <div class="info-icon">ℹ️</div>
      <div class="info-content">
        <div class="info-title">Supported Data Sources</div>
        <div class="info-text">
          QMT (MiniQMT) provides real-time and historical data via xtquant SDK.
          AkShare and BaoStock are free alternatives for daily and minute bars.
          Configure the QMT server URL when using the QMT source type.
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stats-row { display: flex; gap: 12px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 18px; display: flex; flex-direction: column; gap: 4px; }
.stat-label { font-size: 11px; color: var(--text2); }
.stat-value { font-size: 22px; font-weight: 700; }
.stat-blue .stat-value { color: var(--primary); }
.stat-green .stat-value { color: var(--green); }
.stat-purple .stat-value { color: var(--purple); }
.stat-orange .stat-value { color: var(--amber); }

.name-cell { font-weight: 600; }
.date-cell { font-size: 12px; color: var(--text2); }
.number-cell { font-family: var(--mono); }
.coverage-cell { font-size: 11px; }
.actions-cell { white-space: nowrap; }

.mini-progress { width: 50px; height: 3px; background: var(--bg); border-radius: 2px; margin-top: 3px; }
.mini-progress-bar { height: 100%; background: var(--primary); border-radius: 2px; transition: width 0.3s; }

.empty-state { padding: 24px; text-align: center; color: var(--text2); font-size: 13px; }

.info-section { display: flex; gap: 12px; margin-top: 20px; padding: 16px; background: var(--bg); border-radius: var(--radius); }
.info-icon { font-size: 20px; }
.info-title { font-size: 13px; font-weight: 600; margin-bottom: 4px; }
.info-text { font-size: 12px; color: var(--text2); line-height: 1.5; }

.dialog-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
.form-row { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }
.form-row label { font-size: 13px; color: var(--text2); min-width: 100px; }
.input { flex: 1; padding: 6px 10px; font-size: 13px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); }

.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal-content { background: var(--card); border-radius: var(--radius); padding: 24px; width: 420px; box-shadow: var(--shadow); }
.modal-content h3 { margin: 0 0 16px; font-size: 16px; }
</style>
