<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { storageApi } from '@/services/data'

interface StorageVolume {
  id: string
  name: string
  type: string
  path: string
  total_gb: number
  used_gb: number
  files: number
  last_access: string
}

const volumes = ref<StorageVolume[]>([])
const stats = ref({ total_gb: 0, used_gb: 0, files: 0 })

async function loadData() {
  try {
    const [volRes, statsRes] = await Promise.all([
      storageApi.volumes(),
      storageApi.stats(),
    ])
    volumes.value = ((volRes as any).volumes || []).map((v: any) => ({
      id: v.id,
      name: v.type.replace('_', ' ').replace(/\b\w/g, c => c.toUpperCase()),
      type: v.format,
      path: v.path,
      total_gb: v.total_gb,
      used_gb: v.used_gb,
      files: v.files,
      last_access: v.last_access?.slice(0, 16).replace('T', ' '),
    }))
    stats.value = {
      total_gb: (statsRes as any).total_gb || 0,
      used_gb: (statsRes as any).used_gb || 0,
      files: (statsRes as any).total_files || 0,
    }
  } catch {
    volumes.value = []
    stats.value = { total_gb: 0, used_gb: 0, files: 0 }
  }
}

function getUsagePct(v: StorageVolume) {
  return v.total_gb > 0 ? Math.round((v.used_gb / v.total_gb) * 100) : 0
}

function getUsageClass(pct: number) {
  if (pct > 90) return 'critical'
  if (pct > 70) return 'warning'
  return 'normal'
}

function formatBytes(gb: number) {
  if (gb >= 1024) return (gb / 1024).toFixed(2) + ' TB'
  return gb.toFixed(1) + ' GB'
}

async function refreshVolume(id: string) {
  try {
    await storageApi.refresh(id)
    loadData()
  } catch (e) {
    console.error('Refresh failed:', e)
  }
}

async function clearCache(id: string) {
  try {
    await storageApi.clearCache(id)
    loadData()
  } catch (e) {
    console.error('Clear cache failed:', e)
  }
}

function browseVolume(id: string) {
  // Could navigate to a volume detail page
  console.log('Browse volume:', id)
}

onMounted(loadData)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Data Storage</h2>
    </div>

    <div class="stats-row">
      <div class="stat-card stat-blue">
        <span class="stat-label">Total Storage</span>
        <span class="stat-value">{{ formatBytes(stats.total_gb) }}</span>
      </div>
      <div class="stat-card stat-purple">
        <span class="stat-label">Used</span>
        <span class="stat-value">{{ formatBytes(stats.used_gb) }}</span>
      </div>
      <div class="stat-card stat-green">
        <span class="stat-label">Available</span>
        <span class="stat-value">{{ formatBytes(stats.total_gb - stats.used_gb) }}</span>
      </div>
      <div class="stat-card stat-orange">
        <span class="stat-label">Files</span>
        <span class="stat-value">{{ stats.files.toLocaleString() }}</span>
      </div>
    </div>

    <div class="card">
      <div class="card-title">Storage Volumes</div>
      <table class="af">
        <thead>
          <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Path</th>
            <th>Usage</th>
            <th>Used / Total</th>
            <th>Files</th>
            <th>Last Access</th>
            <th style="width:140px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="v in volumes" :key="v.id">
            <td class="name-cell">{{ v.name }}</td>
            <td><span class="badge blue">{{ v.type }}</span></td>
            <td class="path-cell">{{ v.path }}</td>
            <td>
              <div class="usage-bar-cell">
                <div class="usage-bar-bg">
                  <div class="usage-bar" :class="getUsageClass(getUsagePct(v))" :style="{ width: getUsagePct(v) + '%' }"></div>
                </div>
                <span class="usage-pct">{{ getUsagePct(v) }}%</span>
              </div>
            </td>
            <td class="size-cell">{{ v.used_gb.toFixed(1) }} / {{ v.total_gb }} GB</td>
            <td class="number-cell">{{ v.files.toLocaleString() }}</td>
            <td class="date-cell">{{ v.last_access }}</td>
            <td class="actions-cell">
              <button class="btn btn-xs" @click="browseVolume(v.id)">Browse</button>
              <button class="btn btn-xs" @click="refreshVolume(v.id)">Refresh</button>
              <button class="btn btn-xs" @click="clearCache(v.id)">Clear</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="grid grid-2" style="margin-top: 16px;">
      <div class="card">
        <div class="card-title">Storage by Type</div>
        <div class="storage-breakdown">
          <div class="breakdown-item">
            <span class="breakdown-label">PostgreSQL (Time-Series)</span>
            <span class="breakdown-bar"><span class="breakdown-fill" style="width:100%"></span></span>
            <span class="breakdown-value">2.3 GB</span>
          </div>
          <div class="breakdown-item">
            <span class="breakdown-label">SQLite (Metadata)</span>
            <span class="breakdown-bar"><span class="breakdown-fill" style="width:15%"></span></span>
            <span class="breakdown-value">0.3 GB</span>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-title">Storage Tips</div>
        <div class="tips-list">
          <div class="tip-item">
            <span class="tip-icon">💡</span>
            <span class="tip-text">TimescaleDB hypertables automatically partition time-series data for efficient querying</span>
          </div>
          <div class="tip-item">
            <span class="tip-icon">💡</span>
            <span class="tip-text">Minute bars can be downsampled to hourly for long-term backtesting to save space</span>
          </div>
          <div class="tip-item">
            <span class="tip-icon">💡</span>
            <span class="tip-text">Clear unused cache periodically to free up storage</span>
          </div>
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
.stat-purple .stat-value { color: var(--purple); }
.stat-green .stat-value { color: var(--green); }
.stat-orange .stat-value { color: var(--amber); }

.name-cell { font-weight: 600; }
.path-cell { font-family: var(--mono); font-size: 11px; color: var(--text2); }
.size-cell { font-size: 12px; }
.number-cell { font-family: var(--mono); }
.date-cell { font-size: 11px; color: var(--text2); }
.actions-cell { white-space: nowrap; }

.usage-bar-cell { display: flex; align-items: center; gap: 8px; }
.usage-bar-bg { width: 60px; height: 6px; background: var(--bg); border-radius: 3px; overflow: hidden; }
.usage-bar { height: 100%; border-radius: 3px; }
.usage-bar.normal { background: var(--green); }
.usage-bar.warning { background: var(--amber); }
.usage-bar.critical { background: var(--red); }
.usage-pct { font-size: 11px; color: var(--text2); min-width: 35px; }

.storage-breakdown { display: flex; flex-direction: column; gap: 12px; }
.breakdown-item { display: flex; align-items: center; gap: 12px; }
.breakdown-label { min-width: 100px; font-size: 12px; }
.breakdown-bar { flex: 1; height: 8px; background: var(--bg); border-radius: 4px; overflow: hidden; }
.breakdown-fill { height: 100%; background: var(--primary); border-radius: 4px; display: block; }
.breakdown-value { font-size: 12px; font-weight: 600; min-width: 80px; text-align: right; }

.tips-list { display: flex; flex-direction: column; gap: 10px; }
.tip-item { display: flex; gap: 8px; font-size: 12px; color: var(--text2); }
.tip-icon { flex-shrink: 0; }
.tip-text { line-height: 1.4; }
</style>