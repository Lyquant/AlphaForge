<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { t, useI18n } from '../i18n'
import { systemApi } from '../services/system'
import { formatApiError } from '../services/client'
import { useToast } from '../stores/toast'
import SettingsField from '../components/SettingsField.vue'
import type { ResourceUsage, SystemInfo } from '../types'

const { addToast } = useToast()
const { locale, setLocale, availableLocales } = useI18n()
const PAGE_TITLES: Record<string, string> = {
  general: 'General',
  factor: 'Factor defaults',
  system: 'System & Health',
}
const pageTitle = computed(() => PAGE_TITLES[view.value] || 'Settings')

const TABS = [
  { key: 'factor', label: 'Factor defaults' },
  { key: 'system', label: 'System' },
  { key: 'runtime', label: 'Runtime' },
] as const

const view = computed(() => {
  const raw = String(route.query.view || '')
  if (raw === 'general' || raw === 'factor' || raw === 'system') return raw
  const legacy = String(route.query.tab || '')
  if (legacy === 'factor' || legacy === 'system') return legacy
  return 'general'
})

type TabKey = (typeof TABS)[number]['key']

const route = useRoute()
const requestedTab = String(route.query.tab || '')
const activeTab = ref<TabKey>(
  TABS.some(tab => tab.key === requestedTab) ? (requestedTab as TabKey) : 'factor'
)
watch(view, value => {
  if (value === 'factor' || value === 'system') activeTab.value = value
}, { immediate: true })
watch(
  () => route.query.tab,
  value => {
    const key = String(value || '')
    if (TABS.some(tab => tab.key === key)) activeTab.value = key as TabKey
  }
)
const sections = reactive<Record<string, any>>({})
const loading = ref(true)
const loadError = ref('')
const saving = ref(false)
const dirtyTabs = reactive<Record<TabKey, boolean>>({ factor: false, system: false, runtime: false })

const currentTab = computed(() => TABS.find(tab => tab.key === activeTab.value))
const currentSection = computed(() => sections[activeTab.value])
const dirty = computed(() => dirtyTabs[activeTab.value])
const canSave = computed(
  () => !saving.value && !loading.value && !loadError.value && !!currentSection.value,
)

function markDirty() {
  dirtyTabs[activeTab.value] = true
}

function errorText(error: unknown, fallback: string) {
  const message = formatApiError(error)
  return message && message !== 'Unknown error' ? message : t(fallback)
}

function shortVersion(value?: string) {
  if (!value) return '—'
  return value.split(' ').slice(0, 2).join(' ')
}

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
  loadError.value = ''
  try {
    const resp = (await systemApi.settings()) as Record<string, any>
    for (const t of TABS) sections[t.key] = resp[t.key] ?? {}
    for (const tab of TABS) dirtyTabs[tab.key] = false
  } catch (e: any) {
    loadError.value = errorText(e, 'Failed to load settings')
  } finally {
    loading.value = false
  }
}

async function save() {
  if (!canSave.value) return
  saving.value = true
  try {
    await systemApi.updateSection(activeTab.value, sections[activeTab.value])
    dirtyTabs[activeTab.value] = false
    if (activeTab.value === 'runtime') await loadSandbox()
    const tab = TABS.find(item => item.key === activeTab.value)
    addToast(t('{section} settings saved', { section: t(tab?.label || activeTab.value) }), 'success')
  } catch {
    // The API client renders the error, including readable 422 field details.  } finally {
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
    <div v-if="loadError" class="app-error-banner">
      <span>{{ loadError }}</span>
      <button class="btn btn-xs" @click="loadSettings">{{ t('Retry') }}</button>
    </div>

    <template v-if="view === 'system'">
    <!-- ── Health ── -->
    <div class="card health-banner">
      <span class="badge" :class="statusBadge(overall)">{{ t(overall) }}</span>
      <span class="banner-text">{{ t('Last checked {time}', { time: health.last_refresh ? health.last_refresh.slice(11, 19) : '—' }) }}</span>
      <button class="btn btn-sm" :disabled="refreshing" @click="refreshHealth">{{ refreshing ? t('Refreshing…') : t('Refresh') }}</button>
    </div>

    <div class="grid grid-3">
      <div class="card">
        <h3>{{ t('Server') }} <span class="badge" :class="statusBadge(server?.status || 'offline')">{{ t(server?.status || 'unknown') }}</span></h3>
        <table class="af">
          <tbody>
            <tr><td class="lbl">{{ t('Hostname') }}</td><td>{{ server?.hostname || info?.hostname || '—' }}</td></tr>
            <tr><td class="lbl">{{ t('OS') }}</td><td>{{ server?.os || (info ? `${info.os} ${info.os_version}` : '—') }}</td></tr>
            <tr><td class="lbl">{{ t('Python') }}</td><td>{{ server?.python || info?.python_version || '—' }}</td></tr>
            <tr><td class="lbl">{{ t('CPU') }}</td><td>{{ t('{n} cores', { n: info?.cpu_cores ?? server?.cpu?.cpu_count ?? '—' }) }}<template v-if="resources"> — {{ resources.cpu_percent }}%</template></td></tr>
            <tr><td class="lbl">{{ t('Memory') }}</td><td><template v-if="resources">{{ resources.memory_used_gb }} / {{ resources.memory_total_gb }} GB ({{ resources.memory_percent }}%)</template><template v-else>—</template></td></tr>
            <tr><td class="lbl">{{ t('Disk') }}</td><td><template v-if="resources">{{ resources.disk_used_gb }} / {{ resources.disk_total_gb }} GB ({{ resources.disk_percent }}%)</template><template v-else>—</template></td></tr>
            <tr><td class="lbl">{{ t('Uptime') }}</td><td>{{ fmtUptime(server?.uptime) }}</td></tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>{{ t('PostgreSQL') }} <span class="badge" :class="statusBadge(database?.status || 'offline')">{{ t(database?.status || 'unknown') }}</span></h3>
        <div v-if="database?.error" class="err">{{ database.error }}</div>
        <table class="af" v-else>
          <tbody>
            <tr><td class="lbl">{{ t('Backend') }}</td><td>{{ database?.display_name || 'PostgreSQL' }}</td></tr>
            <tr><td class="lbl">{{ t('Version') }}</td><td class="mono" :title="database?.details?.version">{{ shortVersion(database?.details?.version) }}</td></tr>
            <tr><td class="lbl">{{ t('Tables') }}</td><td>{{ database?.details?.tables ?? '—' }}</td></tr>
            <tr><td class="lbl">{{ t('Registered factors') }}</td><td>{{ database?.details?.factors ?? '—' }}</td></tr>
            <tr><td class="lbl">{{ t('IC summaries') }}</td><td>{{ (database?.details?.ic_metrics ?? 0).toLocaleString() }}</td></tr>
          </tbody>
        </table>
        <p class="note">{{ t('PostgreSQL holds factor metadata, IC summaries and monitoring history. Factor values are never stored — IC results arrive through ingest or local computation.') }}</p>
      </div>

      <div class="card">
        <h3>{{ t('Market data') }} <span class="badge" :class="statusBadge(marketData?.status || 'offline')">{{ t(marketData?.status || 'unknown') }}</span></h3>
        <div v-if="marketData?.error" class="err">{{ marketData.error }}</div>
        <table class="af" v-else>
          <tbody>
            <tr><td class="lbl">{{ t('Backend') }}</td><td>{{ t('PostgreSQL (read-only)') }}</td></tr>
            <tr><td class="lbl">{{ t('Database') }}</td><td class="mono">{{ marketData?.details?.database || '—' }}</td></tr>
            <tr><td class="lbl">{{ t('Coverage') }}</td><td>{{ marketData?.details?.min_date || '—' }} → {{ marketData?.details?.max_date || '—' }}</td></tr>
            <tr><td class="lbl">{{ t('Stocks') }}</td><td>{{ (marketData?.details?.stocks ?? 0).toLocaleString() }}</td></tr>
          </tbody>
        </table>
        <p class="note">{{ t('The compute engine reads daily bars from this PostgreSQL database. Adjusted prices are already backward-adjusted.') }}</p>
      </div>
    </div>
    </template>

    <template v-else-if="view === 'general'">
      <div class="card general-card">
        <h3>{{ t('Interface language') }}</h3>
        <p class="note">{{ t('Applies to this browser and is stored locally.') }}</p>
        <div class="lang-options" role="radiogroup" :aria-label="t('Interface language')">
          <button
            v-for="item in availableLocales"
            :key="item.key"
            class="lang-option"
            :class="{ active: locale === item.key }"
            role="radio"
            :aria-checked="locale === item.key"
            @click="setLocale(item.key)"
          >
            <span class="lang-name">{{ item.label }}</span>
            <span class="lang-code">{{ item.key === 'zh' ? 'ZH' : 'EN' }}</span>
          </button>
        </div>
      </div>
    </template>

    <template v-else>
    <!-- ── Settings tabs ── -->
    <div class="card">
      <div class="tab-bar">
        <button
          v-for="tab in TABS"
          :key="tab.key"
          class="tab-btn"
          :class="{ active: activeTab === tab.key }"
          @click="activeTab = tab.key"
        >
          {{ t(tab.label) }}
        </button>
        <button
          class="btn btn-primary btn-sm save-btn"
          :disabled="!canSave"
          @click="save"
        >
          {{ saving ? t('Saving…') : t('Save {tab}', { tab: t(currentTab?.label || activeTab) }) }}
        </button>
        <span v-if="dirty" class="dirty-mark" :title="t('Unsaved changes')">
          ● {{ t('Unsaved changes') }}
        </span>
      </div>

      <div v-if="loading" class="placeholder"><p>{{ t('Loading settings…') }}</p></div>
      <div v-else-if="loadError" class="placeholder"><p>{{ loadError }}</p></div>
      <div v-else class="settings-grid" @input="markDirty" @change="markDirty">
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
    </template>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 12px; }
.lang-control { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text2); }
.general-card { max-width: 620px; }
.lang-options { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
.lang-option {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 170px;
  padding: 9px 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
  color: var(--text);
  text-align: left;
  cursor: pointer;
}
.lang-option:hover { background: var(--hover); }
.lang-option.active {
  border-color: var(--primary);
  box-shadow: inset 0 0 0 1px var(--primary);
}
.lang-name { flex: 1; font-size: 13px; font-weight: 600; }
.lang-code {
  flex: none;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--hover);
  color: var(--text2);
  font-size: 9.5px;
  letter-spacing: 0.06em;
}
.lang-option.active .lang-code { background: rgba(59, 130, 246, 0.14); color: var(--primary); }
.health-banner { display: flex; align-items: center; gap: 10px; padding: 10px 12px; }
.banner-text { flex: 1; font-size: 12px; color: var(--text2); }
.save-btn { margin-left: auto; }
.dirty-mark { margin-left: 8px; font-size: 11px; color: var(--amber); white-space: nowrap; }
.settings-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px 14px; }
.grid .af td:last-child { white-space: normal; overflow-wrap: anywhere; }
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
