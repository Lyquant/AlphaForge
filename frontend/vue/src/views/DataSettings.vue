<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { settingsApi, syncApi, financialApi } from '@/services/data'
import type { DataSettings } from '@/types'

const settings = ref<DataSettings>({
  frequencies: {
    daily: { auto_sync: true, retention_days: 730 },
    minute: { auto_sync: true, retention_days: 90 },
    tick: { auto_sync: false, retention_days: 30 },
  },
})

const loading = ref(true)
const saving = ref(false)
const saved = ref(false)
const syncingFreq = ref('')

const FREQ = [
  { key: 'daily', label: 'Daily' },
  { key: 'minute', label: 'Minute' },
  { key: 'tick', label: 'Tick' },
]

// ── Financial sync ──
const finSync = ref<{ status: string; progress: number; message: string; last_sync: string | null }>({
  status: 'idle', progress: 0, message: '', last_sync: null,
})
const syncingFin = ref(false)
const finPollTimer = ref<ReturnType<typeof setInterval> | null>(null)

const FINANCIAL_TYPES = [
  { key: 'balance_sheet', label: 'Balance Sheet' },
  { key: 'income_statement', label: 'Income Statement' },
  { key: 'cash_flow', label: 'Cash Flow' },
  { key: 'indicators', label: 'Indicators' },
  { key: 'valuation', label: 'Valuation' },
]

async function load() {
  loading.value = true
  try {
    const resp = await settingsApi.get() as DataSettings
    settings.value = resp
  } catch(_e) { /* use defaults */ }
  finally { loading.value = false }
}

async function save() {
  saving.value = true
  saved.value = false
  try {
    await settingsApi.update(settings.value)
    saved.value = true
    setTimeout(() => { saved.value = false }, 2000)
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Failed to save settings')
  } finally {
    saving.value = false
  }
}

async function triggerSync(freq: string) {
  syncingFreq.value = freq
  try {
    await syncApi.trigger(freq)
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Failed to start sync')
  }
}

async function loadFinSyncStatus() {
  try { finSync.value = await financialApi.syncStatus() } catch(_e) { /* ignore */ }
}

async function triggerFinSync() {
  syncingFin.value = true
  try {
    await financialApi.triggerSync('annual')
    if (finPollTimer.value) clearInterval(finPollTimer.value)
    finPollTimer.value = setInterval(async () => {
      await loadFinSyncStatus()
      if (finSync.value.status !== 'running' && finPollTimer.value) {
        clearInterval(finPollTimer.value)
        finPollTimer.value = null
        syncingFin.value = false
      }
    }, 3000)
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Failed to start financial sync')
    syncingFin.value = false
  }
}

function fmtLastSync(ts: string | null) {
  if (!ts) return 'Never'
  return ts.slice(0, 19).replace('T', ' ')
}

onMounted(() => { load(); loadFinSyncStatus() })
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Data Settings</h2>
      <div class="header-actions">
        <span v-if="saved" class="save-success">Saved ✓</span>
        <button class="btn btn-primary btn-sm" :disabled="saving || loading" @click="save">
          {{ saving ? 'Saving...' : 'Save' }}
        </button>
      </div>
    </div>

    <div v-if="loading" class="loading-state">Loading...</div>

    <div v-else class="settings-grid">

      <!-- ── Data Retention & Sync ── -->
      <div class="card">
        <h3>Data Sync</h3>
        <table class="af settings-table">
          <thead>
            <tr>
              <th>Frequency</th>
              <th>Auto</th>
              <th>Retention (days)</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="f in FREQ" :key="f.key">
              <td><span class="badge" :class="f.key">{{ f.label }}</span></td>
              <td>
                <label class="toggle-label">
                  <input type="checkbox" v-model="settings.frequencies[f.key].auto_sync" />
                  <span class="toggle-track"><span class="toggle-thumb"></span></span>
                </label>
              </td>
              <td>
                <input type="number" v-model.number="settings.frequencies[f.key].retention_days"
                  class="num-input" min="0" />
              </td>
              <td class="actions-cell">
                <button class="btn btn-xs" :disabled="syncingFreq === f.key" @click="triggerSync(f.key)">
                  {{ syncingFreq === f.key ? 'Syncing...' : 'Sync' }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
        <p class="hint">Auto-sync runs after market close (weekdays 16:00+). Disable for frequencies you don't need.</p>
      </div>

      <!-- ── Financial Sync ── -->
      <div class="card">
        <h3>Financial Data</h3>
        <div class="fin-status">
          <div class="fin-row">
            <span class="label">Status</span>
            <span :class="['status-badge', finSync.status]">
              {{ { idle: 'Idle', running: 'Syncing...', completed: 'Completed', failed: 'Failed' }[finSync.status] || finSync.status }}
            </span>
          </div>
          <div v-if="finSync.status === 'running'" class="fin-row">
            <span class="label">Progress</span>
            <div class="progress-bar-container">
              <div class="progress-bar" :style="{ width: finSync.progress + '%' }"></div>
              <span class="progress-text">{{ finSync.progress }}%</span>
            </div>
          </div>
          <div class="fin-row">
            <span class="label">Last Sync</span>
            <span class="muted">{{ fmtLastSync(finSync.last_sync) }}</span>
          </div>
          <div class="fin-row" v-if="finSync.message">
            <span class="label">Message</span>
            <span class="muted mono">{{ finSync.message }}</span>
          </div>
          <div class="fin-tags">
            <span v-for="t in FINANCIAL_TYPES" :key="t.key" class="info-tag">{{ t.label }}</span>
          </div>
          <div class="card-actions">
            <button class="btn btn-xs" :disabled="syncingFin || finSync.status === 'running'" @click="triggerFinSync">
              {{ finSync.status === 'running' ? 'Syncing...' : 'Sync Financial Data' }}
            </button>
          </div>
        </div>
      </div>

    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.header-actions { display: flex; gap: 8px; align-items: center; }
.save-success { font-size: 12px; color: #059669; font-weight: 600; }
.loading-state { padding: 40px; text-align: center; color: var(--text2); font-size: 13px; }

.settings-grid { display: flex; flex-direction: column; gap: 16px; max-width: 640px; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 16px; }
.card h3 { margin: 0 0 10px; font-size: 14px; font-weight: 600; }
.card-actions { display: flex; justify-content: flex-end; padding-top: 8px; border-top: 1px solid var(--border); margin-top: 8px; }

.settings-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.settings-table th { text-align: left; padding: 6px 6px; color: var(--text2); font-weight: 600; font-size: 9px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.settings-table td { padding: 6px 6px; border-bottom: 1px solid var(--border); }
.actions-cell { text-align: right; }
.muted { font-size: 11px; color: var(--text2); }
.mono { font-family: var(--mono); }
.hint { margin: 8px 0 0; font-size: 10px; color: var(--text2); }

.num-input { width: 60px; padding: 3px 6px; font-size: 11px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-family: var(--mono); text-align: right; }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }
.badge.daily { background: #dbeafe; color: #1e40af; }
.badge.minute { background: #ede9fe; color: #6d28d9; }
.badge.tick { background: #ffedd5; color: #c2410c; }

/* Financial card */
.fin-status { display: flex; flex-direction: column; gap: 6px; }
.fin-row { display: flex; justify-content: space-between; align-items: center; }
.fin-row .label { font-size: 12px; color: var(--text2); }
.fin-tags { display: flex; gap: 4px; flex-wrap: wrap; margin: 4px 0; }
.info-tag { font-size: 10px; padding: 2px 6px; background: #f0fdf4; color: #166534; border-radius: 4px; border: 1px solid #bbf7d0; }

.toggle-label { display: inline-flex; align-items: center; cursor: pointer; }
.toggle-label input { display: none; }
.toggle-track { width: 28px; height: 14px; background: #ccc; border-radius: 7px; position: relative; transition: background 0.2s; }
.toggle-label input:checked + .toggle-track { background: var(--primary); }
.toggle-thumb { width: 10px; height: 10px; background: white; border-radius: 50%; position: absolute; top: 2px; left: 2px; transition: left 0.2s; }
.toggle-label input:checked + .toggle-track .toggle-thumb { left: 16px; }

.status-badge { font-size: 11px; padding: 2px 8px; border-radius: 4px; font-weight: 500; }
.status-badge.idle { background: #f3f4f6; color: #6b7280; }
.status-badge.running { background: #dbeafe; color: #1e40af; }
.status-badge.completed { background: #d1fae5; color: #065f46; }
.status-badge.failed { background: #fee2e2; color: #991b1b; }

.progress-bar-container { display: flex; align-items: center; gap: 8px; width: 200px; }
.progress-bar { height: 6px; background: var(--primary); border-radius: 3px; transition: width 1s; }
.progress-text { font-size: 10px; color: var(--text2); font-family: var(--mono); white-space: nowrap; }

.btn { padding: 5px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); cursor: pointer; }
.btn:disabled { opacity: 0.4; cursor: default; }
.btn-primary { background: var(--primary, #409EFF); color: white; border-color: var(--primary, #409EFF); }
.btn-xs { padding: 2px 7px; font-size: 10px; }
.btn-sm { padding: 4px 10px; font-size: 11px; }
</style>
