<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { systemApi } from '../services/system'

interface ComponentCheck {
  connected: boolean
  label: string
}

interface ComponentHealth {
  status: 'ok' | 'degraded' | 'error' | 'offline' | 'idle' | 'stale' | 'busy'
  component: string
  display_name?: string
  url?: string
  latency_ms?: number
  last_seen?: string | null
  error?: string
  checks?: Record<string, ComponentCheck>
  hostname?: string
  os?: string
  python?: string
  uptime?: number
  disk_used_pct?: number
  disk_total_gb?: number
  memory?: { total_gb: number; used_gb: number; used_pct: number }
  cpu?: { cpu_count: number; cpu_pct?: number }
  system_info?: {
    hostname?: string
    os?: string
    python?: string
    cpu?: { cpu_count: number; cpu_pct: number }
    memory?: { total_gb: number; used_gb: number; used_pct: number }
    disk_used_pct?: number
    disk_total_gb?: number
  }
  details?: {
    version?: string
    timescaledb?: string
    database?: string
    total_size_mb?: number
    active_connections?: number
  }
  // Training nodes fields
  node_count?: number
  online?: number
  busy?: number
  offline?: number
  nodes?: Array<{
    id: string
    name: string
    status: string
    gpu: string
    gpu_count: number
    envs: string[]
    last_heartbeat: string | null
    current_task: string | null
    total_completed: number
    total_failed: number
    hostname: string
    system_info: {
      os?: string
      python?: string
      cpu?: { cpu_count: number; cpu_pct: number }
      memory?: { total_gb: number; used_gb: number; used_pct: number }
      disk_used_pct?: number
      disk_total_gb?: number
    }
  }>
}

interface HealthState {
  components: Record<string, ComponentHealth>
  last_refresh: string | null
}

const health = ref<HealthState>({ components: {}, last_refresh: null })
const loading = ref(false)
const autoRefresh = ref(true)
const refreshTimer = ref<ReturnType<typeof setInterval> | null>(null)

async function fetchHealth() {
  loading.value = true
  try {
    const resp = await systemApi.health()
    health.value = (resp as any).data || (resp as any)
  } catch {
    health.value = { components: {}, last_refresh: null }
  } finally {
    loading.value = false
  }
}

async function refresh() {
  try {
    await systemApi.refresh()
    await fetchHealth()
  } catch {
    await fetchHealth()
  }
}

function toggleAutoRefresh() {
  autoRefresh.value = !autoRefresh.value
  if (autoRefresh.value) {
    startAutoRefresh()
  } else {
    stopAutoRefresh()
  }
}

function startAutoRefresh() {
  stopAutoRefresh()
  refreshTimer.value = setInterval(fetchHealth, 10000)
}

function stopAutoRefresh() {
  if (refreshTimer.value) {
    clearInterval(refreshTimer.value)
    refreshTimer.value = null
  }
}

function statusColor(status: string) {
  const colors: Record<string, string> = {
    ok: 'var(--green)',
    degraded: 'var(--amber)',
    error: 'var(--red)',
    offline: 'var(--text2)',
    idle: '#94a3b8',
    busy: 'var(--primary)',
    stale: 'var(--amber)',
  }
  return colors[status] || 'var(--text2)'
}

function statusBadgeClass(status: string) {
  const map: Record<string, string> = {
    ok: 'green',
    degraded: 'amber',
    error: 'red',
    offline: 'gray',
    idle: 'gray',
    busy: 'amber',
    stale: 'amber',
  }
  return map[status] || 'gray'
}

function formatUptime(seconds: number) {
  if (seconds < 60) return `${Math.round(seconds)}s`
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h`
  return `${Math.round(seconds / 86400)}d ${Math.round((seconds % 86400) / 3600)}h`
}

function timeSince(ts: string | null | undefined) {
  if (!ts) return 'never'
  const diff = Date.now() - new Date(ts).getTime()
  if (diff < 0) return 'just now'
  if (diff < 60000) return `${Math.round(diff / 1000)}s ago`
  if (diff < 3600000) return `${Math.round(diff / 60000)}m ago`
  return `${Math.round(diff / 3600000)}h ago`
}

const overallStatus = computed(() => {
  const comps = Object.values(health.value.components)
  if (!comps.length) return 'unknown'
  if (comps.some(c => c.status === 'error' || c.status === 'offline')) return 'error'
  if (comps.some(c => c.status === 'degraded')) return 'degraded'
  return 'ok'
})

onMounted(() => {
  fetchHealth()
  if (autoRefresh.value) startAutoRefresh()
})

onUnmounted(() => stopAutoRefresh())
</script>

<template>
  <div>
    <div class="page-header">
      <h2>System Health</h2>
      <div class="header-actions">
        <label class="toggle-label">
          <input type="checkbox" v-model="autoRefresh" @change="toggleAutoRefresh" />
          Auto-refresh (10s)
        </label>
        <button class="btn btn-primary btn-sm" @click="refresh" :disabled="loading">
          {{ loading ? 'Refreshing...' : 'Refresh Now' }}
        </button>
      </div>
    </div>

    <!-- Overall status banner -->
    <div class="status-banner" :class="overallStatus">
      <div class="banner-icon">
        <svg v-if="overallStatus === 'ok'" width="24" height="24" viewBox="0 0 24 24" fill="none">
          <circle cx="12" cy="12" r="10" stroke="currentColor" stroke-width="1.5"/>
          <path d="M8 12l3 3 5-6" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <svg v-else-if="overallStatus === 'degraded'" width="24" height="24" viewBox="0 0 24 24" fill="none">
          <circle cx="12" cy="12" r="10" stroke="currentColor" stroke-width="1.5"/>
          <path d="M12 8v4M12 16h.01" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
        </svg>
        <svg v-else width="24" height="24" viewBox="0 0 24 24" fill="none">
          <circle cx="12" cy="12" r="10" stroke="currentColor" stroke-width="1.5"/>
          <path d="M15 9l-6 6M9 9l6 6" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
        </svg>
      </div>
      <div class="banner-text">
        <span class="banner-title">{{ overallStatus.toUpperCase() }}</span>
        <span class="banner-sub">Last checked: {{ timeSince(health.last_refresh) }}</span>
      </div>
      <div class="banner-stats">
        <span v-for="(comp, name) in health.components" :key="name" class="mini-stat"
          :class="comp.status === 'ok' ? 'ok' : 'fail'">
          <span class="mini-dot" :style="{ background: statusColor(comp.status) }"></span>
          {{ comp.display_name || name }}
        </span>
      </div>
    </div>

    <!-- Component cards -->
    <div class="component-grid">
      <!-- Server card -->
      <div v-if="health.components.server" class="comp-card">
        <div class="comp-header">
          <span class="comp-icon">
            <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
              <rect x="2" y="2" width="14" height="6" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <rect x="2" y="10" width="14" height="6" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <circle cx="5" cy="5" r="0.8" fill="currentColor"/>
              <circle cx="5" cy="13" r="0.8" fill="currentColor"/>
            </svg>
          </span>
          <span class="comp-name">Server</span>
          <span class="badge" :class="'badge ' + statusBadgeClass(health.components.server.status)">
            {{ health.components.server.status }}
          </span>
        </div>
        <div class="comp-details">
          <div class="detail-row">
            <span class="detail-label">Hostname</span>
            <span class="detail-value">{{ health.components.server.hostname || '—' }}</span>
          </div>
          <div class="detail-row">
            <span class="detail-label">OS</span>
            <span class="detail-value">{{ health.components.server.os || '—' }}</span>
          </div>
          <div class="detail-row">
            <span class="detail-label">Python</span>
            <span class="detail-value mono">{{ health.components.server.python || '—' }}</span>
          </div>
          <div class="detail-row">
            <span class="detail-label">Uptime</span>
            <span class="detail-value">{{ health.components.server.uptime ? formatUptime(health.components.server.uptime) : '—' }}</span>
          </div>
          <div class="detail-row">
            <span class="detail-label">CPU</span>
            <span class="detail-value">
              <template v-if="health.components.server.cpu">
                {{ health.components.server.cpu.cpu_count }} cores
                <span v-if="health.components.server.cpu.cpu_pct != null">— {{ health.components.server.cpu.cpu_pct }}%</span>
              </template>
              <span v-else>—</span>
            </span>
          </div>
          <div class="detail-row">
            <span class="detail-label">Memory</span>
            <span class="detail-value">
              <template v-if="health.components.server.memory">
                {{ health.components.server.memory.used_gb }} / {{ health.components.server.memory.total_gb }} GB ({{ health.components.server.memory.used_pct }}%)
              </template>
            </span>
          </div>
          <div class="detail-row">
            <span class="detail-label">Disk</span>
            <span class="detail-value">{{ health.components.server.disk_used_pct ?? '—' }}% / {{ health.components.server.disk_total_gb ?? '—' }} GB</span>
          </div>
        </div>
      </div>

      <!-- Database card -->
      <div v-if="health.components.database" class="comp-card">
        <div class="comp-header">
          <span class="comp-icon">
            <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
              <ellipse cx="9" cy="5" rx="7" ry="3" stroke="currentColor" stroke-width="1.2"/>
              <path d="M2 5v8c0 1.7 3.1 3 7 3s7-1.3 7-3V5" stroke="currentColor" stroke-width="1.2"/>
              <path d="M2 9c0 1.7 3.1 3 7 3s7-1.3 7-3" stroke="currentColor" stroke-width="1.2"/>
            </svg>
          </span>
          <span class="comp-name">{{ health.components.database.display_name || 'Database' }}</span>
          <span class="badge" :class="'badge ' + statusBadgeClass(health.components.database.status)">
            {{ health.components.database.status }}
          </span>
        </div>

        <div v-if="health.components.database.status === 'offline' || health.components.database.error" class="comp-details">
          <div class="detail-row error">
            <span class="detail-value mono err-text">{{ health.components.database.error || 'Connection failed' }}</span>
          </div>
        </div>

        <div v-else class="comp-details">
          <div class="detail-row">
            <span class="detail-label">Version</span>
            <span class="detail-value">{{ health.components.database.details?.version || '—' }}</span>
          </div>
          <div class="detail-row">
            <span class="detail-label">TimescaleDB</span>
            <span class="detail-value">{{ health.components.database.details?.timescaledb || '—' }}</span>
          </div>
          <div class="detail-row">
            <span class="detail-label">Database</span>
            <span class="detail-value">{{ health.components.database.details?.database || '—' }}</span>
          </div>
          <div class="detail-row">
            <span class="detail-label">Total Size</span>
            <span class="detail-value">{{ health.components.database.details?.total_size_mb ? `${health.components.database.details.total_size_mb} MB` : '—' }}</span>
          </div>
          <div class="detail-row">
            <span class="detail-label">Connections</span>
            <span class="detail-value">{{ health.components.database.details?.active_connections ?? '—' }} active</span>
          </div>
        </div>
      </div>

      <!-- QMT Server card -->
      <div v-if="health.components.qmt" class="comp-card">
        <div class="comp-header">
          <span class="comp-icon">
            <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
              <rect x="2" y="4" width="14" height="10" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <path d="M6 4V3a2 2 0 012-2h2a2 2 0 012 2v1" stroke="currentColor" stroke-width="1.2"/>
              <path d="M2 10h14" stroke="currentColor" stroke-width="1.2"/>
            </svg>
          </span>
          <span class="comp-name">{{ health.components.qmt.display_name || 'QMT Server' }}</span>
          <span class="badge" :class="'badge ' + statusBadgeClass(health.components.qmt.status)">
            {{ health.components.qmt.status }}
          </span>
        </div>
        <div class="comp-details">
          <div class="detail-row">
            <span class="detail-label">URL</span>
            <span class="detail-value mono">{{ health.components.qmt.url || '—' }}</span>
          </div>
          <div v-if="health.components.qmt.latency_ms" class="detail-row">
            <span class="detail-label">Latency</span>
            <span class="detail-value">{{ health.components.qmt.latency_ms }}ms</span>
          </div>
          <div v-if="health.components.qmt.system_info?.hostname" class="detail-row">
            <span class="detail-label">Host</span>
            <span class="detail-value mono">{{ health.components.qmt.system_info.hostname }}</span>
          </div>
          <div v-if="health.components.qmt.system_info?.os" class="detail-row">
            <span class="detail-label">OS</span>
            <span class="detail-value">{{ health.components.qmt.system_info.os }}</span>
          </div>
          <div v-if="health.components.qmt.system_info?.python" class="detail-row">
            <span class="detail-label">Python</span>
            <span class="detail-value mono">{{ health.components.qmt.system_info.python }}</span>
          </div>
          <div v-if="health.components.qmt.system_info?.cpu" class="detail-row">
            <span class="detail-label">CPU</span>
            <span class="detail-value">{{ health.components.qmt.system_info.cpu.cpu_count }} cores — {{ health.components.qmt.system_info.cpu.cpu_pct }}%</span>
          </div>
          <div v-if="health.components.qmt.system_info?.memory" class="detail-row">
            <span class="detail-label">Memory</span>
            <span class="detail-value">{{ health.components.qmt.system_info.memory.used_gb }} / {{ health.components.qmt.system_info.memory.total_gb }} GB ({{ health.components.qmt.system_info.memory.used_pct }}%)</span>
          </div>
          <div v-if="health.components.qmt.system_info?.disk_used_pct != null" class="detail-row">
            <span class="detail-label">Disk</span>
            <span class="detail-value">{{ health.components.qmt.system_info.disk_used_pct }}% / {{ health.components.qmt.system_info.disk_total_gb }} GB</span>
          </div>
          <div class="detail-row">
            <span class="detail-label">Last Check</span>
            <span class="detail-value">{{ timeSince(health.components.qmt.last_seen) }}</span>
          </div>
          <div v-if="health.components.qmt.error" class="detail-row error">
            <span class="detail-label">Error</span>
            <span class="detail-value mono err-text">{{ health.components.qmt.error }}</span>
          </div>
        </div>

        <!-- QMT sub-checks (XtData, XtTrader, etc.) -->
        <div v-if="health.components.qmt.checks && Object.keys(health.components.qmt.checks).length > 0" class="sub-checks">
          <div v-for="(check, key) in health.components.qmt.checks" :key="key" class="sub-check"
            :class="check.connected ? 'pass' : 'fail'">
            <span class="sub-dot" :style="{ background: check.connected ? 'var(--green)' : 'var(--red)' }"></span>
            <span class="sub-label">{{ check.label }}</span>
          </div>
        </div>
      </div>
      <!-- Training Workers -->
      <div v-if="health.components.training_nodes && health.components.training_nodes.node_count === 0" class="comp-card">
        <div class="comp-header">
          <span class="comp-icon">
            <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
              <rect x="1" y="3" width="16" height="12" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <path d="M7 7l4 2-4 2V7z" fill="currentColor"/>
            </svg>
          </span>
          <span class="comp-name">No Workers</span>
        </div>
        <div class="comp-details">
          <div class="detail-row">
            <span class="detail-value" style="color: var(--text2)">No training nodes registered</span>
          </div>
        </div>
      </div>

      <div v-for="node in health.components.training_nodes?.nodes" :key="node.id" class="comp-card worker-card"
        :class="node.status">
        <div class="comp-header">
          <span class="comp-icon">
            <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
              <rect x="1" y="3" width="16" height="12" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <path d="M7 7l4 2-4 2V7z" fill="currentColor"/>
            </svg>
          </span>
          <span class="comp-name">{{ node.name }}</span>
          <span class="badge" :class="'badge ' + statusBadgeClass(node.status)">{{ node.status }}</span>
        </div>
        <div class="comp-details">
          <div v-if="node.hostname" class="detail-row">
            <span class="detail-label">Host</span>
            <span class="detail-value mono">{{ node.hostname }}</span>
          </div>
          <div v-if="node.system_info?.os" class="detail-row">
            <span class="detail-label">OS</span>
            <span class="detail-value">{{ node.system_info.os }}</span>
          </div>
          <div v-if="node.system_info?.python" class="detail-row">
            <span class="detail-label">Python</span>
            <span class="detail-value mono">{{ node.system_info.python }}</span>
          </div>
          <div v-if="node.gpu" class="detail-row">
            <span class="detail-label">GPU</span>
            <span class="detail-value mono">{{ node.gpu }}<span v-if="node.gpu_count > 1"> x{{ node.gpu_count }}</span></span>
          </div>
          <div v-if="node.system_info?.cpu" class="detail-row">
            <span class="detail-label">CPU</span>
            <span class="detail-value">{{ node.system_info.cpu.cpu_count }} cores — {{ node.system_info.cpu.cpu_pct }}%</span>
          </div>
          <div v-if="node.system_info?.memory" class="detail-row">
            <span class="detail-label">Memory</span>
            <span class="detail-value">{{ node.system_info.memory.used_gb }} / {{ node.system_info.memory.total_gb }} GB ({{ node.system_info.memory.used_pct }}%)</span>
          </div>
          <div v-if="node.system_info?.disk_used_pct != null" class="detail-row">
            <span class="detail-label">Disk</span>
            <span class="detail-value">{{ node.system_info.disk_used_pct }}% / {{ node.system_info.disk_total_gb }} GB</span>
          </div>
          <div v-if="node.envs.length" class="detail-row">
            <span class="detail-label">Envs</span>
            <span class="detail-value mono">{{ node.envs.join(', ') }}</span>
          </div>
          <div v-if="node.current_task" class="detail-row">
            <span class="detail-label">Task</span>
            <span class="detail-value mono">{{ node.current_task }}</span>
          </div>
          <div class="detail-row">
            <span class="detail-label">Results</span>
            <span class="detail-value">{{ node.total_completed }} done / {{ node.total_failed }} failed</span>
          </div>
          <div class="detail-row">
            <span class="detail-label">Heartbeat</span>
            <span class="detail-value">{{ node.last_heartbeat ? timeSince(node.last_heartbeat) : 'never' }}</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.page-header h2 { margin: 0; font-size: 18px; }
.header-actions { display: flex; align-items: center; gap: 12px; }
.toggle-label { font-size: 12px; color: var(--text2); display: flex; align-items: center; gap: 6px; cursor: pointer; }

/* Banner */
.status-banner {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 16px 20px;
  border-radius: 10px;
  margin-bottom: 20px;
  border: 1px solid var(--border);
}
.status-banner.ok { background: #f0fdf4; border-color: #86efac; }
.status-banner.degraded { background: #fefce8; border-color: #fcd34d; }
.status-banner.error { background: #fef2f2; border-color: #fca5a5; }
.banner-icon { flex-shrink: 0; }
.status-banner.ok .banner-icon { color: var(--green); }
.status-banner.degraded .banner-icon { color: var(--amber); }
.status-banner.error .banner-icon { color: var(--red); }
.banner-text { display: flex; flex-direction: column; }
.banner-title { font-size: 16px; font-weight: 700; }
.status-banner.ok .banner-title { color: #15803d; }
.status-banner.degraded .banner-title { color: #a16207; }
.status-banner.error .banner-title { color: var(--red); }
.banner-sub { font-size: 11px; color: var(--text2); }
.banner-stats { margin-left: auto; display: flex; gap: 12px; }
.mini-stat { font-size: 11px; display: flex; align-items: center; gap: 4px; color: var(--text2); }
.mini-dot { width: 6px; height: 6px; border-radius: 50%; }

/* Component grid */
.component-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 16px; }
.comp-card {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
}
.comp-header { display: flex; align-items: center; gap: 10px; margin-bottom: 14px; }
.comp-icon { color: var(--text2); }
.comp-name { font-size: 14px; font-weight: 600; }
.comp-header .badge { margin-left: auto; }

.comp-details { display: flex; flex-direction: column; gap: 6px; }
.detail-row { display: flex; align-items: center; font-size: 12px; gap: 8px; }
.detail-row.error { color: var(--red); }
.detail-label { color: var(--text2); min-width: 90px; }
.detail-value { flex: 1; }
.mono { font-family: var(--mono, monospace); }
.err-text { word-break: break-all; }

/* Sub-checks */
.sub-checks { display: flex; gap: 12px; margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--border); }
.sub-check { display: flex; align-items: center; gap: 6px; font-size: 11px; }
.sub-dot { width: 8px; height: 8px; border-radius: 50%; }
.sub-check.pass .sub-label { color: #15803d; }
.sub-check.fail .sub-label { color: var(--red); }

/* Worker cards (training nodes) */
.worker-card {
  border-left: 3px solid var(--green);
}
.worker-card.stale { border-left-color: var(--amber); }
.worker-card.offline { border-left-color: var(--text2); }
.worker-card.busy { border-left-color: var(--primary); }
.worker-card.error { border-left-color: var(--red); }

/* Badges — use global .badge.* classes */
</style>
