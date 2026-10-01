<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { systemApi } from '../services/system'
import { useToast } from '../stores/toast'
import SettingsField from '../components/SettingsField.vue'
import type { ResourceUsage, SystemInfo } from '../types'

const { addToast } = useToast()

const TABS = [
  { key: 'factor', label: 'Factor' },
  { key: 'backtest', label: 'Backtest' },
  { key: 'system', label: 'System' },
] as const

type TabKey = (typeof TABS)[number]['key']

const activeTab = ref<TabKey>('factor')
const sections = reactive<Record<string, any>>({})
const loading = ref(false)
const saving = ref(false)

async function loadSettings() {
  loading.value = true
  try {
    const resp = (await systemApi.settings()) as Record<string, any>
    for (const t of TABS) sections[t.key] = resp[t.key] ?? {}
  } catch {
    addToast('Failed to load settings', 'error')
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  try {
    await systemApi.updateSection(activeTab.value, sections[activeTab.value])
    addToast(`${activeTab.value} settings saved`, 'success')
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || 'Save failed', 'error')
  } finally {
    saving.value = false
  }
}

// ── Health ──────────────────────────────────────────────────────────
interface ComponentHealth {
  status: string
  component: string
  display_name?: string
  error?: string
  hostname?: string
  os?: string
  python?: string
  uptime?: number
  disk_used_pct?: number
  disk_total_gb?: number
  memory?: { total_gb: number; used_gb: number; used_pct: number }
  cpu?: { cpu_count: number; cpu_pct?: number }
  details?: Record<string, any>
}

const health = ref<{ components: Record<string, ComponentHealth>; last_refresh: string | null }>({ components: {}, last_refresh: null })
const info = ref<SystemInfo | null>(null)
const resources = ref<ResourceUsage | null>(null)
const refreshing = ref(false)

const server = computed(() => health.value.components.server)
const database = computed(() => health.value.components.database)
const qlibStore = computed(() => health.value.components.qlib_store)

const overall = computed(() => {
  const comps = Object.values(health.value.components)
  if (!comps.length) return 'unknown'
  if (comps.some(c => c.status === 'error' || c.status === 'offline')) return 'error'
  if (comps.some(c => c.status === 'degraded')) return 'degraded'
  return 'ok'
})

async function loadHealth() {
  try {
    const resp = (await systemApi.health()) as any
    health.value = resp.data || resp
  } catch {
    health.value = { components: {}, last_refresh: null }
  }
  try { info.value = (await systemApi.info()) as unknown as SystemInfo } catch { /* optional */ }
  try { resources.value = (await systemApi.resources()) as unknown as ResourceUsage } catch { /* optional */ }
}

async function refreshHealth() {
  refreshing.value = true
  try {
    await systemApi.refresh()
    await loadHealth()
  } finally {
    refreshing.value = false
  }
}

function statusBadge(s: string) {
  return { ok: 'green', degraded: 'amber', error: 'red', offline: 'gray' }[s] || 'gray'
}
function fmtUptime(sec: number | undefined) {
  if (!sec) return '—'
  const h = Math.floor(sec / 3600)
  const m = Math.floor((sec % 3600) / 60)
  return h > 0 ? `${h}h ${m}m` : `${m}m`
}

onMounted(async () => {
  await Promise.all([loadSettings(), loadHealth()])
})
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Settings</h2>
        <span class="sub">Factor engine configuration and system health</span>
      </div>
    </div>

    <!-- ── Health ── -->
    <div class="card health-banner">
      <span class="badge" :class="statusBadge(overall)">{{ overall }}</span>
      <span class="banner-text">Last checked {{ health.last_refresh ? health.last_refresh.slice(11, 19) : '—' }}</span>
      <button class="btn btn-sm" :disabled="refreshing" @click="refreshHealth">{{ refreshing ? 'Refreshing…' : 'Refresh' }}</button>
    </div>

    <div class="grid grid-3">
      <div class="card">
        <h3>Server <span class="badge" :class="statusBadge(server?.status || 'offline')">{{ server?.status || 'unknown' }}</span></h3>
        <table class="af">
          <tbody>
            <tr><td class="lbl">Hostname</td><td>{{ server?.hostname || info?.hostname || '—' }}</td></tr>
            <tr><td class="lbl">OS</td><td>{{ server?.os || (info ? `${info.os} ${info.os_version}` : '—') }}</td></tr>
            <tr><td class="lbl">Python</td><td>{{ server?.python || info?.python_version || '—' }}</td></tr>
            <tr><td class="lbl">CPU</td><td>{{ info?.cpu_cores ?? server?.cpu?.cpu_count ?? '—' }} cores<template v-if="resources"> — {{ resources.cpu_percent }}%</template></td></tr>
            <tr><td class="lbl">Memory</td><td><template v-if="resources">{{ resources.memory_used_gb }} / {{ resources.memory_total_gb }} GB ({{ resources.memory_percent }}%)</template><template v-else>—</template></td></tr>
            <tr><td class="lbl">Disk</td><td><template v-if="resources">{{ resources.disk_used_gb }} / {{ resources.disk_total_gb }} GB ({{ resources.disk_percent }}%)</template><template v-else>—</template></td></tr>
            <tr><td class="lbl">Uptime</td><td>{{ fmtUptime(server?.uptime) }}</td></tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Qlib data store <span class="badge" :class="statusBadge(qlibStore?.status || 'offline')">{{ qlibStore?.status || 'unknown' }}</span></h3>
        <div v-if="qlibStore?.error" class="err">{{ qlibStore.error }}</div>
        <table class="af" v-else>
          <tbody>
            <tr><td class="lbl">Provider</td><td class="mono">{{ qlibStore?.details?.provider_uri || '—' }}</td></tr>
            <tr><td class="lbl">Markets</td><td>{{ (qlibStore?.details?.markets || []).join(', ') || '—' }}</td></tr>
            <tr><td class="lbl">Coverage</td><td>{{ qlibStore?.details?.min_date || '—' }} → {{ qlibStore?.details?.max_date || '—' }}</td></tr>
            <tr><td class="lbl">Trading days</td><td>{{ (qlibStore?.details?.trading_days ?? 0).toLocaleString() }}</td></tr>
          </tbody>
        </table>
        <p class="note">Market data and factor computation both come from this Qlib store, read-only.</p>
      </div>

      <div class="card">
        <h3>Factor store <span class="badge" :class="statusBadge(database?.status || 'offline')">{{ database?.status || 'unknown' }}</span></h3>
        <div v-if="database?.error" class="err">{{ database.error }}</div>
        <table class="af" v-else>
          <tbody>
            <tr><td class="lbl">Backend</td><td>{{ database?.display_name || 'SQLite' }}</td></tr>
            <tr><td class="lbl">Version</td><td>{{ database?.details?.version || '—' }}</td></tr>
            <tr><td class="lbl">Tables</td><td>{{ database?.details?.tables ?? '—' }}</td></tr>
            <tr><td class="lbl">Registered factors</td><td>{{ database?.details?.factors ?? '—' }}</td></tr>
            <tr><td class="lbl">IC summaries</td><td>{{ (database?.details?.ic_metrics ?? 0).toLocaleString() }}</td></tr>
          </tbody>
        </table>
        <p class="note">SQLite holds factor metadata and IC summaries — the factor values themselves live in Qlib, which recomputes them from each expression. Disposable — delete it and re-run seed + compute.</p>
      </div>
    </div>

    <!-- ── Settings tabs ── -->
    <div class="card">
      <div class="tabs">
        <button
          v-for="t in TABS"
          :key="t.key"
          class="tab"
          :class="{ active: activeTab === t.key }"
          @click="activeTab = t.key"
        >
          {{ t.label }}
        </button>
        <button class="btn btn-primary btn-sm save-btn" :disabled="saving || loading" @click="save">
          {{ saving ? 'Saving…' : 'Save' }}
        </button>
      </div>

      <div v-if="loading" class="placeholder"><p>Loading settings…</p></div>
      <div v-else class="settings-grid">
        <SettingsField
          v-for="(_, key) in sections[activeTab]"
          :key="`${activeTab}-${key}`"
          :label="String(key)"
          :model="sections[activeTab]"
          :field="String(key)"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 12px; }
.health-banner { display: flex; align-items: center; gap: 10px; padding: 10px 12px; }
.banner-text { flex: 1; font-size: 12px; color: var(--text2); }
.tabs { display: flex; align-items: center; gap: 6px; border-bottom: 1px solid var(--border); padding-bottom: 8px; margin-bottom: 12px; }
.tab {
  padding: 5px 12px; border: 1px solid var(--border); border-radius: 6px;
  background: var(--card); color: var(--text2); font-size: 12px; cursor: pointer;
}
.tab:hover { background: var(--hover); }
.tab.active { background: var(--primary); color: #fff; border-color: var(--primary); }
.save-btn { margin-left: auto; }
.settings-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px 14px; }
.lbl { color: var(--text2); width: 150px; }
.err { color: var(--red); font-size: 12px; }
.note { margin-top: 8px; font-size: 11px; color: var(--text2); }
.placeholder { padding: 32px; text-align: center; color: var(--text2); font-size: 13px; }
</style>
