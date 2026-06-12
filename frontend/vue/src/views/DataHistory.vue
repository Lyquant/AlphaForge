<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { syncApi } from '@/services/data'
import { useFormatting } from '../composables'
import type { SyncHistoryEntry } from '@/types'

const { fmtFull, fmtDuration } = useFormatting()

const historyEntries = ref<SyncHistoryEntry[]>([])
const loading = ref(false)
const freqFilter = ref('')
const showLogModal = ref(false)
const modalLog = ref('')
const modalTitle = ref('')

function statusColor(s: string) {
  if (s === 'completed') return '#059669'
  if (s === 'failed') return '#dc2626'
  if (s === 'running') return '#3b82f6'
  return '#6b7280'
}

function freqBadgeClass(f: string) {
  return { daily: 'blue', minute: 'purple', tick: 'orange' }[f] || 'grey'
}

async function loadHistory() {
  loading.value = true
  try {
    historyEntries.value = await syncApi.history(freqFilter.value || undefined) as SyncHistoryEntry[]
  } catch(_e) { historyEntries.value = [] }
  finally { loading.value = false }
}

function viewLogs(entry: SyncHistoryEntry) {
  modalTitle.value = `${entry.frequency} #${entry.id}`
  modalLog.value = entry.log || 'No logs'
  showLogModal.value = true
}

function confirmDelete(entry: SyncHistoryEntry) {
  if (!confirm(`Delete sync history #${entry.id} (${entry.frequency})?`)) return
  syncApi.deleteHistory(entry.id).then(() => loadHistory())
}

onMounted(() => { loadHistory() })
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Sync History</h2>
      <div class="header-actions">
        <select v-model="freqFilter" class="select-sm" @change="loadHistory()">
          <option value="">All Frequencies</option>
          <option value="daily">Daily</option>
          <option value="minute">Minute</option>
          <option value="tick">Tick</option>
        </select>
        <button class="btn btn-sm" @click="loadHistory()">Refresh</button>
      </div>
    </div>

    <div class="card table-card" v-if="!loading && historyEntries.length">
      <table class="af history-table">
        <thead>
          <tr>
            <th>Finished At</th>
            <th>Frequency</th>
            <th>Status</th>
            <th>Duration</th>
            <th>Stored</th>
            <th>Skipped</th>
            <th>Failed</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="e in historyEntries" :key="e.id">
            <td class="date-cell">{{ e.finished_at ? fmtFull(e.finished_at) : '-' }}</td>
            <td><span class="badge" :class="freqBadgeClass(e.frequency)">{{ e.frequency }}</span></td>
            <td><span class="status-text" :style="{ color: statusColor(e.status) }">{{ e.status }}</span></td>
            <td>{{ e.duration_sec ? fmtDuration(e.duration_sec) : '-' }}</td>
            <td class="num-cell">{{ e.symbols_stored }}</td>
            <td class="num-cell">{{ e.symbols_skipped }}</td>
            <td class="num-cell">{{ e.symbols_failed }}</td>
            <td class="actions-cell">
              <button class="btn btn-xs" @click="viewLogs(e)">Logs</button>
              <button class="btn btn-xs btn-danger" @click="confirmDelete(e)" :disabled="e.status === 'running'">Del</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else-if="loading" class="empty-state">Loading...</div>
    <div v-else class="empty-state"><p>No sync history yet.</p></div>

    <!-- Log modal -->
    <div v-if="showLogModal" class="modal-overlay" @click.self="showLogModal = false">
      <div class="modal">
        <div class="modal-header">
          <h3>Logs — {{ modalTitle }}</h3>
          <button class="close-btn" @click="showLogModal = false">✕</button>
        </div>
        <div class="modal-logs">
          <div class="log-line" v-for="(line, i) in modalLog.split('\n').filter(l => l)" :key="i">
            <span class="log-text">{{ line }}</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.header-actions { display: flex; gap: 8px; align-items: center; }

.select-sm { padding: 5px 8px; font-size: 11px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }

.table-card { overflow-x: auto; }
.history-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.history-table th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.history-table td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.history-table tr:hover td { background: var(--hover); }

.date-cell { font-size: 10px; color: var(--text2); }
.num-cell { font-family: var(--mono); }
.actions-cell { text-align: right; }

.status-text { font-size: 11px; font-weight: 600; text-transform: capitalize; }

.empty-state { text-align: center; padding: 40px; color: var(--text2); font-size: 13px; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }
.badge.blue { background: #dbeafe; color: #1e40af; }
.badge.purple { background: #ede9fe; color: #6d28d9; }
.badge.orange { background: #ffedd5; color: #c2410c; }

.btn { padding: 5px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); cursor: pointer; }
.btn-sm { padding: 4px 10px; font-size: 11px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; }
.btn-xs.btn-danger { background: #7f1d1d; color: #fca5a5; border-color: #991b1b; }
.btn-xs.btn-danger:hover { background: #991b1b; }

/* Log modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.6); display: flex; align-items: center; justify-content: center; z-index: 200; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); width: 80%; max-width: 900px; max-height: 80vh; display: flex; flex-direction: column; }
.modal-header { display: flex; justify-content: space-between; align-items: center; padding: 12px 16px; border-bottom: 1px solid var(--border); }
.modal-header h3 { margin: 0; font-size: 14px; }
.close-btn { background: none; border: none; color: var(--text2); cursor: pointer; font-size: 16px; }
.modal-logs { flex: 1; overflow-y: auto; background: #0d1117; font-family: var(--mono); font-size: 10px; padding: 8px; max-height: 60vh; }
.log-line { line-height: 1.6; }
.log-text { color: #d1d5db; }
</style>
