<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { systemApi } from '../services/system'
import { useToast } from '../stores/toast'
import SettingsField from '../components/SettingsField.vue'
import type { ResourceUsage, SystemInfo } from '../types'

const { addToast } = useToast()

const TABS = [
  { key: 'factor', label: 'Factor' },
  { key: 'system', label: 'System' },
  { key: 'runtime', label: 'Runtime' },
] as const

type TabKey = (typeof TABS)[number]['key']

const activeTab = ref<TabKey>('factor')
const sections = reactive<Record<string, any>>({})
const loading = ref(false)
const saving = ref(false)

const sandboxInfo = ref<any>(null)
const sandboxTest = ref<any>(null)
const testing = ref(false)
const testWorkers = ref(4)
const testBars = ref(160)

async function loadSandbox() {
  try {
    sandboxInfo.value = (await systemApi.sandbox()) as any
  } catch {
    sandboxInfo.value = null
  }
}

async function runSandboxTest() {
  testing.value = true
  sandboxTest.value = null
  try {
    sandboxTest.value = (await systemApi.sandboxTest(testWorkers.value, testBars.value)) as any
    await loadSandbox()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Sandbox test failed', 'error')
  } finally {
    testing.value = false
  }
}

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
    if (activeTab.value === 'runtime') await loadSandbox()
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
const marketData = computed(() => health.value.components.market_data)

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
  await Promise.all([loadSettings(), loadHealth(), loadSandbox()])
})
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Settings</h2>
        <span class="sub">Registry configuration and system health</span>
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
        <h3>PostgreSQL <span class="badge" :class="statusBadge(database?.status || 'offline')">{{ database?.status || 'unknown' }}</span></h3>
        <div v-if="database?.error" class="err">{{ database.error }}</div>
        <table class="af" v-else>
          <tbody>
            <tr><td class="lbl">Backend</td><td>{{ database?.display_name || 'PostgreSQL' }}</td></tr>
            <tr><td class="lbl">Version</td><td class="mono">{{ database?.details?.version || '—' }}</td></tr>
            <tr><td class="lbl">Tables</td><td>{{ database?.details?.tables ?? '—' }}</td></tr>
            <tr><td class="lbl">Registered factors</td><td>{{ database?.details?.factors ?? '—' }}</td></tr>
            <tr><td class="lbl">IC summaries</td><td>{{ (database?.details?.ic_metrics ?? 0).toLocaleString() }}</td></tr>
          </tbody>
        </table>
        <p class="note">PostgreSQL holds factor metadata, IC summaries and monitoring history. Factor values are never stored — IC results arrive through ingest or local computation.</p>
      </div>

      <div class="card">
        <h3>Market data <span class="badge" :class="statusBadge(marketData?.status || 'offline')">{{ marketData?.status || 'unknown' }}</span></h3>
        <div v-if="marketData?.error" class="err">{{ marketData.error }}</div>
        <table class="af" v-else>
          <tbody>
            <tr><td class="lbl">Backend</td><td>PostgreSQL (read-only)</td></tr>
            <tr><td class="lbl">Database</td><td class="mono">{{ marketData?.details?.database || '—' }}</td></tr>
            <tr><td class="lbl">Coverage</td><td>{{ marketData?.details?.min_date || '—' }} → {{ marketData?.details?.max_date || '—' }}</td></tr>
            <tr><td class="lbl">Stocks</td><td>{{ (marketData?.details?.stocks ?? 0).toLocaleString() }}</td></tr>
          </tbody>
        </table>
        <p class="note">The compute engine reads daily bars from this PostgreSQL database. Adjusted prices are already backward-adjusted.</p>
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

      <div v-if="activeTab === 'runtime' && !loading" class="runtime-panel">
        <div class="runtime-head">
          <span class="badge" :class="sandboxInfo?.effective === 'bwrap' ? 'green' : 'amber'">
            {{ sandboxInfo?.effective || 'unknown' }}
          </span>
          <span class="note">
            requested {{ sandboxInfo?.requested || '—' }} · active
            {{ sandboxInfo?.active ?? 0 }} / {{ sandboxInfo?.max_concurrency ?? '—' }} ·
            queue {{ sandboxInfo?.queue_timeout_seconds ?? '—' }}s
          </span>
          <span v-if="sandboxInfo?.warning" class="err">{{ sandboxInfo.warning }}</span>
        </div>

        <table v-if="sandboxInfo" class="af runtime-table">
          <tbody>
            <tr>
              <td class="lbl">Limits</td>
              <td class="mono">
                CPU {{ sandboxInfo.limits?.cpu_seconds }}s · RAM
                {{ sandboxInfo.limits?.memory_mb }}MB · bars
                {{ sandboxInfo.limits?.max_points }}
              </td>
            </tr>
            <tr>
              <td class="lbl">Timeouts</td>
              <td class="mono">
                indicator {{ sandboxInfo.timeouts?.indicator }}s · strategy
                {{ sandboxInfo.timeouts?.strategy }}s
              </td>
            </tr>
          </tbody>
        </table>

        <div class="test-row">
          <label class="test-field">
            <span class="field-label">Workers</span>
            <input v-model.number="testWorkers" class="input" type="number" min="1" max="16" />
          </label>
          <label class="test-field">
            <span class="field-label">Bars</span>
            <input v-model.number="testBars" class="input" type="number" min="20" max="2000" />
          </label>
          <button class="btn btn-primary btn-sm" :disabled="testing" @click="runSandboxTest">
            {{ testing ? 'Testing…' : 'Run test' }}
          </button>
        </div>

        <div v-if="sandboxTest" class="test-result mono">
          {{ sandboxTest.workers }} workers · {{ sandboxTest.wall_ms }} ms wall ·
          {{ sandboxTest.per_run_ms }} ms/run · {{ sandboxTest.throughput_per_second }} runs/s
        </div>
        <p class="note">
          The probe uses the same worker and limiter as real scripts. Raise Max concurrency above
          the worker count to see raw capacity; keep it below the CPU count for interactive use.
        </p>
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
.runtime-panel { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--border); }
.runtime-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.runtime-table { margin-top: 8px; }
.test-row { display: flex; align-items: flex-end; gap: 10px; margin-top: 10px; flex-wrap: wrap; }
.test-field { display: flex; flex-direction: column; gap: 4px; width: 110px; }
.test-result { margin-top: 8px; font-size: 12px; color: var(--text); }
</style>
