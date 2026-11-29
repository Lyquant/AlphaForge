<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { debounce, onRealtime, realtimeConnected } from '../composables/useRealtime'
import { agentFollow, setAgentFollow } from '../composables/useAgentFollow'
import { canLeaveTab } from '../composables/useTabGuard'
import { useLastEntity } from '../composables'
import { strategiesApi, type AgentActivityRow, type StrategyRow } from '../services/strategies'
import { useMarketsStore } from '../stores/markets'
import { useToast } from '../stores/toast'
import { useStrategyTabsStore, BROWSE_TAB_ID } from '../stores/strategyTabs'
import { t } from '../i18n'
import PythonStrategiesPanel from '../components/strategies/PythonStrategiesPanel.vue'
import StrategyBrowserCompact from '../components/strategies/StrategyBrowserCompact.vue'
import WorkbenchLayout from '../components/WorkbenchLayout.vue'
import StrategyWorkbench from './strategies/StrategyWorkbench.vue'

const { addToast } = useToast()
const route = useRoute()
const router = useRouter()
const marketsStore = useMarketsStore()
const tabs = useStrategyTabsStore()
const { last: lastStrategy, remember: rememberStrategy } = useLastEntity('strategy')
tabs.init()

const workbench = ref<any>(null)

// ── Strategy picker ──────────────────────────────────────────────────────
// `+` opens a *browse tab*: the list of strategies is the tab's body, so a new
// tab is never an empty form. Picking a row (or creating one) turns that same
// tab into the strategy's workbench.
const browseQuery = ref('')
const browseMarket = ref('')
const browseEngine = ref('')
const browseOrigin = ref('')
const browsePage = ref(1)
const browsePageSize = ref(25)
const browseTotal = ref(0)
const browseRows = ref<StrategyRow[]>([])
const browseLoading = ref(false)
const loadError = ref('')
let browseTimer: number | undefined

const browsing = computed(() => activeId.value === BROWSE_TAB_ID)
// Legacy deep link: `?pick=1` used to open a dialog.
const pickerOpen = computed(
  () => browsing.value || String(route.query.pick || '') === '1',
)

// ── Tabs ─────────────────────────────────────────────────────────────────
const requestedId = computed(() => String(route.query.id || ''))
const activeId = computed(() => requestedId.value || tabs.activeId || '')
const activeTab = computed(
  () => tabs.tabs.find((tab) => tab.id === activeId.value) || null,
)
function ensureTab(id: string, label = '', origin = '') {
  if (!id) return
  if (id === BROWSE_TAB_ID && !label) label = t('Open a strategy')
  if (tabs.tabs.some((tab) => tab.id === id)) {
    tabs.activate(id)
    if (label) tabs.rename(id, label, origin || undefined)
    return
  }
  tabs.open({ id, label: label || id, origin })
}

function openPicker() {
  if (!canLeaveTab()) return
  ensureTab(BROWSE_TAB_ID, t('Open a strategy'))
  void loadBrowse()
  const query: Record<string, string> = { id: BROWSE_TAB_ID }
  void router.push({ path: '/strategies', query })
}

function pickStrategy(row: StrategyRow) {
  rememberStrategy(row.strategy_id)
  const query: Record<string, string> = {}
  if (browsing.value) {
    // The browse tab becomes the strategy's workbench.
    tabs.replaceId(BROWSE_TAB_ID, {
      id: row.strategy_id,
      label: row.strategy_name,
      origin: row.origin || 'ui',
    })
    const remembered = tabs.tabOf(row.strategy_id)
    if (remembered) query.tab = remembered
  } else {
    ensureTab(row.strategy_id, row.strategy_name, row.origin || 'ui')
    const remembered = tabs.tabOf(row.strategy_id)
    if (remembered) query.tab = remembered
  }
  query.id = row.strategy_id
  void router.push({ path: '/strategies', query })
}

// A new tab opens on a real strategy: the row is created first so the tab has
// an id (and therefore its own assistant) from the first second.
const creating = ref(false)
async function startCreate() {
  if (!canLeaveTab() || creating.value) return
  creating.value = true
  try {
    const res: any = await strategiesApi.blank()
    const row = res?.strategy
    if (!row?.strategy_id) throw new Error('blank strategy was not created')
    if (browsing.value) {
      tabs.replaceId(BROWSE_TAB_ID, {
        id: row.strategy_id,
        label: row.strategy_name,
        origin: row.origin || 'ui',
      })
    } else {
      ensureTab(row.strategy_id, row.strategy_name, row.origin || 'ui')
    }
    void router.push({
      path: '/strategies',
      query: { id: row.strategy_id, tab: 'source' },
    })
    void loadBrowse()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not create a strategy'), 'error')
  } finally {
    creating.value = false
  }
}

function onSaved(payload: { id: string; name: string; origin: string }) {
  tabs.rename(payload.id, payload.name, payload.origin)
  void loadBrowse()
}

function onRenamed(payload: { id: string; name: string }) {
  tabs.rename(payload.id, payload.name)
}

function onDeleted(payload: { id: string }) {
  const wasActive = requestedId.value === payload.id
  const next = tabs.close(payload.id)
  if (wasActive) {
    void router.replace({ path: '/strategies', query: next ? { id: next } : {} })
  }
  void loadBrowse()
}

// ── Agent activity and follow ────────────────────────────────────────────
const agentActivity = ref<AgentActivityRow[]>([])
const showAgentPanel = ref(false)
const agentClock = ref(Date.now())
let agentClockTimer: ReturnType<typeof setInterval> | undefined

const agentRunning = computed(() =>
  agentActivity.value.filter(
    (row) => row.kind === 'job' && (row.status === 'queued' || row.status === 'running'),
  ),
)
const latestAgent = computed(() => agentActivity.value[0] || null)
const agentIdle = computed(() => {
  const last = latestAgent.value
  if (!last) return null
  return Math.max(0, Math.round((agentClock.value - Date.parse(last.ts)) / 1000))
})
const showAgentStrip = computed(
  () => agentActivity.value.length > 0 && (agentRunning.value.length > 0 || (agentIdle.value ?? 9999) < 300),
)
const agentHeadline = computed(() => {
  const running = agentRunning.value
  if (running.length) {
    const job = running[0]
    const name = job.strategy_name || job.strategy_id
    const suffix = running.length > 1 ? ` +${running.length - 1}` : ''
    return `${name} · v${job.version || '?'} · ${t('running backtests')} ${job.progress || 0}%${suffix}`
  }
  const last = latestAgent.value
  if (!last) return ''
  const name = last.strategy_name || last.strategy_id
  if (last.kind === 'run' && last.total_return !== null) {
    return `${name} · v${last.version} · ${(last.total_return * 100).toFixed(2)}%`
  }
  return `${name} · ${t('saved')}`
})

async function loadAgentActivity() {
  try {
    const res: any = await strategiesApi.agentActivity({ limit: 20 })
    agentActivity.value = (res.activity || []) as AgentActivityRow[]
    agentClock.value = Date.now()
  } catch {
    /* the strip is optional; the page still works without it */
  }
}

function toggleFollow() {
  const next = !agentFollow.value
  setAgentFollow(next)
  if (next && latestAgent.value?.strategy_id) {
    void followAgentTo(
      latestAgent.value.strategy_id,
      latestAgent.value.kind === 'strategy' ? 'code' : 'backtest',
    )
  }
}

/** Open what the agent is working on — unless the user is editing something. */
async function followAgentTo(id: string, tab: 'backtest' | 'code') {
  if (!id) return
  if (workbench.value?.isDirty?.()) return
  const known = agentActivity.value.find((row) => row.strategy_id === id)
  const alreadyActive = requestedId.value === id
  ensureTab(id, known?.strategy_name || '')
  if (alreadyActive) {
    // Inside the same strategy, follow means switching the canvas to the page
    // the agent is changing (backtests for a run/job, source for a version),
    // not only highlighting the tab.
    const current = String(route.query.tab || 'overview')
    if (current !== tab) {
      await router.replace({ path: '/strategies', query: { id, tab } })
    }
    return
  }
  await router.push({ path: '/strategies', query: { id, tab } })
}

function openAgentRow(row: AgentActivityRow) {
  if (!row.strategy_id) return
  setAgentFollow(true)
  void followAgentTo(row.strategy_id, row.kind === 'strategy' ? 'code' : 'backtest')
  showAgentPanel.value = false
}

function agentRowLabel(row: AgentActivityRow) {
  const name = row.strategy_name || row.strategy_id
  if (row.kind === 'job') {
    if (row.status === 'failed') {
      return t('{name} · backtest failed', { name })
    }
    if (row.status === 'cancelled') {
      return t('{name} · backtest cancelled', { name })
    }
    return t('{name} · running a backtest on v{version}', { name, version: row.version || '?' })
  }
  if (row.kind === 'run') {
    const pct = row.total_return === null ? '' : ` · ${(row.total_return * 100).toFixed(2)}%`
    return t('{name} · backtest on v{version} finished{result}', {
      name,
      version: row.version,
      result: pct,
    })
  }
  return t('{name} · strategy saved', { name })
}

function agentAgo(ts: string) {
  const seconds = Math.max(0, Math.round((agentClock.value - Date.parse(ts)) / 1000))
  if (seconds < 60) return t('{n}s ago', { n: seconds })
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return t('{n}m ago', { n: minutes })
  return t('{n}h ago', { n: Math.round(minutes / 60) })
}

// ── Picker list loading ──────────────────────────────────────────────────
async function loadBrowse() {
  browseLoading.value = true
  loadError.value = ''
  try {
    const res: any = await strategiesApi.list({
      q: browseQuery.value,
      market: browseMarket.value,
      engine: browseEngine.value,
      origin: browseOrigin.value,
      limit: browsePageSize.value,
      offset: (browsePage.value - 1) * browsePageSize.value,
    })
    browseRows.value = res.strategies || []
    browseTotal.value = Number(res.total || browseRows.value.length)
  } catch (e: any) {
    loadError.value = e?.response?.data?.detail || t('Failed to load strategies')
    addToast(loadError.value, 'error')
  } finally {
    browseLoading.value = false
  }
}

function onBrowseSearch() {
  if (browseTimer) window.clearTimeout(browseTimer)
  browseTimer = window.setTimeout(() => {
    browsePage.value = 1
    void loadBrowse()
  }, 250)
}

function changeBrowsePage(page: number) {
  browsePage.value = page
  void loadBrowse()
}

function changeBrowseSize(size: number) {
  browsePageSize.value = size
  browsePage.value = 1
  void loadBrowse()
}

function openPage(path: string) {
  void router.push({ path })
}

// ── Realtime ─────────────────────────────────────────────────────────────
let unsubscribeAgent: Array<() => void> = []
let fallbackTimer: number | undefined

onMounted(async () => {
  await marketsStore.load()
  await loadBrowse()

  const urlId = requestedId.value
  if (urlId) {
    ensureTab(urlId)
  } else if (tabs.tabs.length) {
    void router.replace({ path: '/strategies', query: { id: tabs.activeId } })
  } else if (browseRows.value.length) {
    const candidate = [lastStrategy.value, browseRows.value[0]?.strategy_id].find(
      (key) => key && browseRows.value.some((row) => row.strategy_id === key),
    )
    if (candidate) {
      ensureTab(String(candidate))
      void router.replace({ path: '/strategies', query: { id: String(candidate) } })
    }
  }
  if (String(route.query.view || '') === 'new') startCreate()

  const onAgentEvent = debounce((event: any) => {
    if (event.origin !== 'agent') return
    void loadAgentActivity()
    if (!agentFollow.value) return
    const id = String(event.strategy_id || event.factor_name || '')
    if (!id) return
    const tab = event.topic === 'job' || event.topic === 'run' ? 'backtest' : 'code'
    void followAgentTo(id, tab)
  }, 400)
  unsubscribeAgent = [
    onRealtime('job', onAgentEvent),
    onRealtime('run', onAgentEvent),
    onRealtime('event', onAgentEvent),
  ]
  await loadAgentActivity()
  agentClockTimer = window.setInterval(() => {
    agentClock.value = Date.now()
  }, 15000)

  watch(realtimeConnected, (connected) => {
    if (fallbackTimer) {
      window.clearInterval(fallbackTimer)
      fallbackTimer = undefined
    }
    if (connected) return
    fallbackTimer = window.setInterval(() => {
      void loadAgentActivity()
    }, 8000)
  })
})

onUnmounted(() => {
  for (const off of unsubscribeAgent) off()
  unsubscribeAgent = []
  if (agentClockTimer) window.clearInterval(agentClockTimer)
  agentClockTimer = undefined
  if (fallbackTimer) window.clearInterval(fallbackTimer)
  fallbackTimer = undefined
  if (browseTimer) window.clearTimeout(browseTimer)
})

watch(
  () => route.query.id,
  (value) => {
    const id = String(value || '')
    if (id) ensureTab(id)
  },
)

watch(
  () => route.query.view,
  (value) => {
    if (String(value || '') === 'new') startCreate()
  },
)

watch(pickerOpen, (open) => {
  if (open) void loadBrowse()
})

// `?pick=1` links from before the browse tab still work.
watch(
  () => route.query.pick,
  (value) => {
    if (String(value || '') !== '1') return
    const query = { ...route.query }
    delete query.pick
    void router.replace({ path: '/strategies', query })
    openPicker()
  },
  { immediate: true },
)

// Switching or closing a tab happens inside this route, so the shell owns the
// guard the same way the tab bar does.
onBeforeRouteUpdate((to, from) => {
  if (String(to.query.id || '') === String(from.query.id || '')) return true
  return canLeaveTab()
})
onBeforeRouteLeave(() => canLeaveTab())
</script>

<template>
  <WorkbenchLayout flush>
    <template v-if="showAgentStrip" #toolbar>
      <div class="agent-strip" :class="{ live: agentRunning.length > 0 }">
        <span class="agent-dot" aria-hidden="true"></span>
        <span class="agent-tag">{{ t('Agent') }}</span>
        <span class="agent-what" :title="agentHeadline">{{ agentHeadline }}</span>
        <span v-if="agentIdle !== null" class="agent-ago">{{ agentAgo(latestAgent?.ts || '') }}</span>
        <span class="agent-spacer"></span>
        <button class="btn btn-xs" :class="{ 'btn-primary': agentFollow }" @click="toggleFollow">
          {{ agentFollow ? t('Following') : t('Follow') }}
        </button>
        <button class="btn btn-xs" @click="showAgentPanel = !showAgentPanel">
          {{ t('Activity') }}
        </button>
        <div v-if="showAgentPanel" class="agent-panel">
          <div class="agent-panel-head">
            <span>{{ t('Agent activity') }}</span>
            <button class="btn btn-xs" @click="showAgentPanel = false">{{ t('Close') }}</button>
          </div>
          <button
            v-for="row in agentActivity"
            :key="`${row.kind}-${row.run_id}-${row.ts}`"
            class="agent-row"
            @click="openAgentRow(row)"
          >
            <span class="agent-row-kind" :class="row.kind">{{ row.kind === 'job' ? '▶' : row.kind === 'run' ? '✓' : '✎' }}</span>
            <span class="agent-row-text">{{ agentRowLabel(row) }}</span>
            <span class="agent-row-ago">{{ agentAgo(row.ts) }}</span>
          </button>
          <div v-if="!agentActivity.length" class="agent-row empty">{{ t('Nothing yet.') }}</div>
        </div>
      </div>
    </template>

    <template #canvas>
      <div v-if="browsing" class="strategy-browse">
        <Teleport to="#af-artifact-head">
          <div class="artifact-head">
            <span class="artifact-name">{{ t('Open a strategy') }}</span>
            <span class="artifact-sub">
              {{ t('Pick a strategy to open it in this tab, or create an empty one and let the assistant write it.') }}
            </span>
            <div class="artifact-actions">
              <button class="btn btn-primary" :disabled="creating" @click="startCreate">
                {{ creating ? t('Creating…') : `+ ${t('New strategy')}` }}
              </button>
            </div>
          </div>
        </Teleport>
        <StrategyBrowserCompact
          class="strategy-browse-list"
          :rows="browseRows"
          :total="browseTotal"
          :page="browsePage"
          :page-size="browsePageSize"
          :loading="browseLoading"
          :error="loadError"
          :markets="marketsStore.markets"
          :selected-id="''"
          v-model:query="browseQuery"
          v-model:market="browseMarket"
          v-model:engine="browseEngine"
          v-model:origin="browseOrigin"
          @search="onBrowseSearch"
          @select="pickStrategy"
          @page="changeBrowsePage"
          @page-size="changeBrowseSize"
          @update:market="loadBrowse"
          @update:engine="loadBrowse"
          @update:origin="loadBrowse"
        />
        <footer class="strategy-browse-foot">
          <PythonStrategiesPanel />
          <button class="btn btn-xs" @click="openPage('/strategies/results')">{{ t('All backtests') }}</button>
          <button class="btn btn-xs" @click="openPage('/strategies/portfolios')">{{ t('Portfolios') }}</button>
        </footer>
      </div>
      <StrategyWorkbench
        v-else-if="activeTab"
        :key="activeTab.id"
        ref="workbench"
        :strategy-id="activeTab.id"
        @saved="onSaved"
        @renamed="onRenamed"
        @deleted="onDeleted"
      />
      <div v-else class="card strategy-canvas-empty">
        <h3>{{ t('No strategy open') }}</h3>
        <p class="sub">{{ t('Each strategy opens in its own tab and keeps its own research context.') }}</p>
        <button class="btn btn-primary" @click="openPicker">{{ t('Open a strategy') }}</button>
      </div>
    </template>
  </WorkbenchLayout>


</template>

<style scoped>
.agent-strip {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  font-size: 12px;
  color: var(--text2);
}
.agent-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--text2);
  flex: none;
}
.agent-strip.live .agent-dot {
  background: var(--primary);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--primary) 22%, transparent);
}
.agent-tag {
  font-weight: 600;
  color: var(--text);
}
.agent-what {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 46ch;
}
.agent-ago { color: var(--text3, var(--text2)); }
.agent-spacer { flex: 1; }
.agent-panel {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: 40;
  width: min(460px, 90vw);
  max-height: 340px;
  overflow-y: auto;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 8px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.16);
  padding: 6px;
}
.agent-panel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 4px 6px 8px;
  font-weight: 600;
  color: var(--text);
}
.agent-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  border: none;
  background: transparent;
  color: var(--text2);
  font-size: 12px;
  text-align: left;
  padding: 6px;
  border-radius: 6px;
  cursor: pointer;
}
.agent-row:hover { background: var(--hover); color: var(--text); }
.agent-row.empty { cursor: default; justify-content: center; }
.agent-row-kind { width: 14px; flex: none; text-align: center; }
.agent-row-text { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.agent-row-ago { flex: none; color: var(--text3, var(--text2)); }
.strategy-browse {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
  height: 100%;
  padding: 14px 16px;
}
.strategy-browse-list { flex: 1; min-height: 0; }
.strategy-browse-foot { display: flex; align-items: center; gap: 6px; flex: none; }
.picker-footer { display: flex; align-items: center; gap: 6px; width: 100%; }
.picker-spacer { flex: 1; }
</style>
