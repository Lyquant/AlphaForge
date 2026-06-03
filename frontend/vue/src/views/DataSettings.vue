<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { settingsApi, syncApi } from '@/services/data'
import type { DataSettings } from '@/types'

const settings = ref<DataSettings>({
  frequencies: {
    daily: { auto_sync: true, interval: 86400, sync_start: '09:30', sync_end: '15:30', days: [1,2,3,4,5], retention_days: 730 },
    minute: { auto_sync: true, interval: 1800, sync_start: '09:30', sync_end: '15:00', days: [1,2,3,4,5], retention_days: 90 },
    tick: { auto_sync: false, interval: 300, sync_start: '09:30', sync_end: '15:00', days: [1,2,3,4,5], retention_days: 30 },
  },
})

const saving = ref(false)
const loading = ref(true)
const saved = ref(false)
const syncingFreq = ref('')

const FREQ = [
  { key: 'daily', label: 'Daily' },
  { key: 'minute', label: 'Minute' },
  { key: 'tick', label: 'Tick' },
]

const INTERVAL_OPTIONS = [
  { value: 300, label: '5 min' },
  { value: 1800, label: '30 min' },
  { value: 3600, label: '1 hour' },
  { value: 14400, label: '4 hours' },
  { value: 28800, label: '8 hours' },
  { value: 86400, label: '1 day' },
  { value: 172800, label: '2 days' },
]

const WEEK_DAYS = [
  { value: 1, label: 'Mon' },
  { value: 2, label: 'Tue' },
  { value: 3, label: 'Wed' },
  { value: 4, label: 'Thu' },
  { value: 5, label: 'Fri' },
  { value: 6, label: 'Sat' },
  { value: 0, label: 'Sun' },
]

function toggleDay(freqKey: string, day: number) {
  const arr = settings.value.frequencies[freqKey].days
  const idx = arr.indexOf(day)
  if (idx >= 0) arr.splice(idx, 1)
  else arr.push(day)
}

function hasDay(freqKey: string, day: number) {
  return settings.value.frequencies[freqKey].days.includes(day)
}

async function load() {
  loading.value = true
  try {
    const resp = await settingsApi.get() as DataSettings
    settings.value = resp
    for (const f of FREQ) {
      if (!settings.value.frequencies[f.key]) {
        settings.value.frequencies[f.key] = { auto_sync: true, interval: 86400, sync_start: '09:30', sync_end: '15:30', days: [1,2,3,4,5], retention_days: 365 }
      }
    }
  } catch { /* use defaults */ }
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

onMounted(() => { load() })
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Data Settings</h2>
      <div class="header-actions">
        <span v-if="saved" class="save-success">Saved ✓</span>
        <button class="btn btn-primary btn-sm" :disabled="saving || loading" @click="save">
          {{ saving ? 'Saving...' : 'Save Settings' }}
        </button>
      </div>
    </div>

    <div v-if="loading" class="loading-state">Loading settings...</div>

    <div v-else>
      <div v-for="f in FREQ" :key="f.key" class="section">
        <h3>{{ f.label }}</h3>
        <div class="card">
          <!-- Auto sync -->
          <div class="setting-row">
            <span class="setting-label">Auto sync</span>
            <label class="toggle-label">
              <input type="checkbox" v-model="settings.frequencies[f.key].auto_sync" />
              <span class="toggle-track"><span class="toggle-thumb"></span></span>
            </label>
          </div>

          <!-- Interval -->
          <div v-if="settings.frequencies[f.key].auto_sync" class="setting-row">
            <span class="setting-label">Interval</span>
            <select v-model.number="settings.frequencies[f.key].interval" class="select-input">
              <option v-for="opt in INTERVAL_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
            </select>
          </div>

          <!-- Sync window -->
          <div v-if="settings.frequencies[f.key].auto_sync" class="setting-row">
            <span class="setting-label">Sync window</span>
            <div class="time-range">
              <input type="time" v-model="settings.frequencies[f.key].sync_start" class="time-input" />
              <span class="time-sep">–</span>
              <input type="time" v-model="settings.frequencies[f.key].sync_end" class="time-input" />
            </div>
          </div>

          <!-- Days -->
          <div v-if="settings.frequencies[f.key].auto_sync" class="setting-row days-row">
            <span class="setting-label">Days</span>
            <div class="day-chips">
              <span v-for="d in WEEK_DAYS" :key="d.value"
                    class="day-chip" :class="{ active: hasDay(f.key, d.value) }"
                    @click="toggleDay(f.key, d.value)">
                {{ d.label }}
              </span>
            </div>
          </div>

          <!-- Divider -->
          <div class="divider" v-if="settings.frequencies[f.key].auto_sync"></div>

          <!-- Retention -->
          <div class="setting-row">
            <span class="setting-label">Retention</span>
            <span class="retention-group">
              <input type="number" v-model.number="settings.frequencies[f.key].retention_days" class="num-input" min="0" />
              <span class="unit">days</span>
            </span>
          </div>

          <div class="card-actions">
            <button class="btn btn-xs" :disabled="syncingFreq === f.key" @click="triggerSync(f.key)">
              {{ syncingFreq === f.key ? 'Syncing...' : 'Sync Now' }}
            </button>
          </div>
        </div>
      </div>

      <!-- ── Financial Data Sync Card ── -->
      <div class="section">
        <h3>Financial Data</h3>
        <div class="card">
          <div class="setting-row">
            <span class="setting-label">同步状态</span>
            <span :class="['status-badge', finSync.status]">
              {{ { idle: '空闲', running: '同步中...', completed: '已完成', failed: '失败' }[finSync.status] || finSync.status }}
            </span>
          </div>

          <div v-if="finSync.status === 'running'" class="setting-row">
            <span class="setting-label">进度</span>
            <div class="progress-bar-container">
              <div class="progress-bar" :style="{ width: finSync.progress + '%' }"></div>
              <span class="progress-text">{{ finSync.progress }}%</span>
            </div>
          </div>

          <div class="setting-row">
            <span class="setting-label">最近同步</span>
            <span class="value-text">{{ fmtLastSync(finSync.last_sync) }}</span>
          </div>

          <div class="setting-row" v-if="finSync.message">
            <span class="setting-label">消息</span>
            <span class="value-text mono" style="font-size: 10px;">{{ finSync.message }}</span>
          </div>

          <div class="divider"></div>

          <div class="setting-row">
            <span class="setting-label">数据类型</span>
            <div class="tag-group">
              <span v-for="t in FINANCIAL_TYPES" :key="t.key" class="info-tag">{{ t.label }}</span>
            </div>
          </div>

          <div class="card-actions">
            <button class="btn btn-xs" :disabled="syncingFin || finSync.status === 'running'" @click="triggerFinSync">
              {{ finSync.status === 'running' ? '同步中...' : '触发财务同步' }}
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

.section { margin-bottom: 20px; width: 50%; }
.section h3 { font-size: 13px; font-weight: 600; margin: 0 0 10px; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 10px 16px; }
.card-actions { display: flex; justify-content: flex-end; padding-top: 8px; border-top: 1px solid var(--border); margin-top: 6px; }

.setting-row { display: flex; justify-content: space-between; align-items: center; padding: 5px 0; }
.setting-label { font-size: 12px; color: var(--text2); }
.value-text { font-size: 12px; color: var(--text); }
.divider { border-top: 1px solid var(--border); margin: 4px 0; }

.status-badge { font-size: 11px; padding: 2px 8px; border-radius: 4px; font-weight: 500; }
.status-badge.idle { background: #f3f4f6; color: #6b7280; }
.status-badge.running { background: #dbeafe; color: #1e40af; }
.status-badge.completed { background: #d1fae5; color: #065f46; }
.status-badge.failed { background: #fee2e2; color: #991b1b; }

.progress-bar-container { display: flex; align-items: center; gap: 8px; width: 200px; }
.progress-bar { height: 6px; background: var(--primary); border-radius: 3px; transition: width 1s; }
.progress-text { font-size: 10px; color: var(--text2); font-family: var(--mono); white-space: nowrap; }

.tag-group { display: flex; gap: 4px; flex-wrap: wrap; }
.info-tag { font-size: 10px; padding: 2px 6px; background: #f0fdf4; color: #166534; border-radius: 4px; border: 1px solid #bbf7d0; }

.toggle-label { display: inline-flex; align-items: center; cursor: pointer; }
.toggle-label input { display: none; }
.toggle-track { width: 30px; height: 15px; background: #ccc; border-radius: 8px; position: relative; transition: background 0.2s; }
.toggle-label input:checked + .toggle-track { background: var(--primary); }
.toggle-thumb { width: 11px; height: 11px; background: white; border-radius: 50%; position: absolute; top: 2px; left: 2px; transition: left 0.2s; }
.toggle-label input:checked + .toggle-track .toggle-thumb { left: 17px; }

.select-input, .time-input, .date-input { padding: 3px 6px; font-size: 11px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); }
.select-input:focus, .time-input:focus, .date-input:focus { outline: none; border-color: var(--primary); }

.time-range { display: inline-flex; align-items: center; gap: 4px; }
.time-sep { font-size: 10px; color: var(--text2); }

.retention-group { display: inline-flex; align-items: center; gap: 4px; }
.num-input { width: 56px; padding: 3px 6px; font-size: 11px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-family: var(--mono); text-align: right; }
.num-input:focus { outline: none; border-color: var(--primary); }
.unit { font-size: 10px; color: var(--text2); }

.days-row { align-items: flex-start; }
.day-chips { display: flex; gap: 3px; flex-wrap: wrap; }
.day-chip { padding: 2px 6px; font-size: 10px; border: 1px solid var(--border); border-radius: 3px; color: var(--text2); cursor: pointer; transition: all 0.15s; user-select: none; }
.day-chip.active { background: var(--primary); color: white; border-color: var(--primary); }

.btn { padding: 5px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); cursor: pointer; }
.btn:disabled { opacity: 0.4; cursor: default; }
.btn-primary { background: var(--primary, #409EFF); color: white; border-color: var(--primary, #409EFF); }
.btn-xs { padding: 2px 7px; font-size: 10px; }
.btn-sm { padding: 4px 10px; font-size: 11px; }
.mono { font-family: var(--mono); }
</style>
