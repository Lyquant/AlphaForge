<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { searchApi } from '../services/search'
import type { SearchGroup } from '../services/search'
import { checkConnection, checking, offline } from '../services/connectivity'
import { strategiesApi } from '../services/strategies'
import { useJobsStore } from '../stores/jobs'
import { useLayoutStore } from '../stores/layout'
import { useDrawerStore } from '../stores/drawer'
import { useStrategyPanelStore } from '../stores/strategyPanel'
import { BROWSE_TAB_ID, useStrategyTabsStore } from '../stores/strategyTabs'
import { useToast } from '../stores/toast'
import { modules, moduleForRoute, pageKeyForRoute, isSessionRoute, type Module } from '../navigation'
import { iconPaths } from '../navigationIcons'
import { workbenchActive } from '../composables/useWorkbenchFrame'
import { onRealtime, startRealtime, stopRealtime } from '../composables/useRealtime'
import { useWorkspaceSync } from '../composables/useWorkspaceSync'
import ModuleBar from './ModuleBar.vue'
import PanelIcon from './PanelIcon.vue'
import PageMenuDrawer from './PageMenuDrawer.vue'
import SessionList from './SessionList.vue'
import { t, useI18n } from '../i18n'
import SessionSwitcher from './SessionSwitcher.vue'
import ToastNotification from './ToastNotification.vue'

const route = useRoute()
const router = useRouter()
useWorkspaceSync()
const jobsStore = useJobsStore()
const layout = useLayoutStore()
const drawer = useDrawerStore()
const strategyPanel = useStrategyPanelStore()
const tabs = useStrategyTabsStore()
tabs.init()
const { locale } = useI18n()
const { addToast } = useToast()
const notificationsOpen = ref(false)
const notifications = ref<any[]>([])
const notificationsLoading = ref(false)
const unreadCount = ref(0)
let unsubscribeNotification: (() => void) | null = null

async function loadNotifications(showLoading = false) {
  if (showLoading) notificationsLoading.value = true
  try {
    const res: any = await strategiesApi.notifications(true, 20)
    notifications.value = res.notifications || []
    unreadCount.value = notifications.value.filter(item => !item.is_read).length
  } catch {
    // Notifications are non-critical; keep the header quiet.
  } finally {
    if (showLoading) notificationsLoading.value = false
  }
}

// A "new strategy" session is a page of its own: the conversation takes the
// window beside the rail, and there is no workbench to show until the
// assistant has created the strategy.
const harness = computed(() => {
  if (route.name !== 'Strategies') return false
  const id = String(route.query.id || '')
  return tabs.tabs.some(tab => tab.id === id && tab.creating)
})
const contentHidden = computed(() => layout.contentHidden || harness.value)

function toggleContent() {
  layout.toggleContent()
  // The session panel becomes the main surface: make sure it is on screen.
  if (layout.contentHidden) drawer.setOpen(true)
}

async function toggleNotifications() {
  notificationsOpen.value = !notificationsOpen.value
  if (notificationsOpen.value) await loadNotifications(true)
}

async function markRead(id: number) {
  try {
    await strategiesApi.markRead(id)
  } catch {
    // Keep the panel usable even if the mark-read call fails.
  }
  await loadNotifications()
}

async function markAllRead() {
  try {
    await strategiesApi.markAllRead()
  } catch {
    // Leave the badge alone; the next poll retries.
  }
  await loadNotifications()
}


const pages = computed(() => modules.flatMap(m => m.pages))
const baseKey = computed(() => (route.name as string) || 'Factors')
const activeKey = computed(() => pageKeyForRoute(route))
const activeModule = computed(() => moduleForRoute(route))
const sessionPage = computed(() => isSessionRoute(route))
const railModules = computed(() => modules.filter(m => m.key !== 'Settings'))
const settingsModule = computed(() => modules.find(m => m.key === 'Settings'))

// Keep the browser tab title in step with the current page while preserving
// the locale-aware base title.
const routeLabel = computed(() => {
  const page = pages.value.find(p => p.key === activeKey.value)
  return page?.label || activeModule.value.label
})
watch(
  [routeLabel, locale],
  () => {
    const base = locale.value === 'zh'
      ? 'AlphaForge — 量化工作台'
      : 'AlphaForge — Quant Workbench'
    document.title = baseKey.value === 'Home' ? base : `${t(routeLabel.value)} · AlphaForge`
  },
  { immediate: true },
)

// ── Global Search (Cmd+K) ──
const showGlobalSearch = ref(false)
const globalSearchQuery = ref('')
const entityGroups = ref<SearchGroup[]>([])
const searching = ref(false)
const searchError = ref(false)
let searchTimer: ReturnType<typeof setTimeout> | null = null
// Every keystroke gets a sequence number; a response may only land if it
// belongs to the newest request, so a slow earlier query cannot overwrite a
// newer result set.
let searchSeq = 0
const searchFailed = computed(
  () => searchError.value && globalSearchQuery.value.trim().length >= 2,
)

const pageResults = computed(() => {
  const q = globalSearchQuery.value.toLowerCase().trim()
  if (!q) return pages.value
  return pages.value.filter(i => {
    const haystack = `${i.label} ${t(i.label)} ${i.path}`.toLowerCase()
    return haystack.includes(q)
  })
})

const flatResults = computed(() => [
  ...pageResults.value.map(page => ({
    path: page.path,
    label: page.label,
    detail: '',
    type: 'Page',
  })),
  ...entityGroups.value.flatMap(group =>
    group.items.map(item => ({
      path: item.path,
      label: item.label,
      detail: item.detail || '',
      type: group.type,
    }))
  ),
])
const activePath = ref('')

watch(flatResults, results => {
  if (!results.some(item => item.path === activePath.value)) {
    activePath.value = results[0]?.path || ''
  }
})

watch(globalSearchQuery, value => {
  if (searchTimer) clearTimeout(searchTimer)
  const term = value.trim()
  const seq = ++searchSeq
  searchError.value = false
  if (term.length < 2) {
    entityGroups.value = []
    searching.value = false
    return
  }
  searching.value = true
  searchTimer = setTimeout(async () => {
    try {
      const res = await searchApi.query(term, 6)
      if (seq !== searchSeq) return
      entityGroups.value = res.groups || []
    } catch {
      if (seq !== searchSeq) return
      entityGroups.value = []
      searchError.value = true
    } finally {
      if (seq === searchSeq) searching.value = false
    }
  }, 200)
})

function openGlobalSearch() {
  showGlobalSearch.value = true
  globalSearchQuery.value = ''
  entityGroups.value = []
  searchError.value = false
  searchSeq += 1
}
function closeGlobalSearch() {
  showGlobalSearch.value = false
}
function selectResult(path: string) {
  router.push(path)
  closeGlobalSearch()
}

function moveSearchSelection(delta: number) {
  const results = flatResults.value
  if (!results.length) return
  const current = results.findIndex(item => item.path === activePath.value)
  const next = (current + delta + results.length) % results.length
  activePath.value = results[next].path
  void nextTick(() => {
    document.querySelector('.gs-result.active')?.scrollIntoView({ block: 'nearest' })
  })
}

function onSearchKey(e: KeyboardEvent) {
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    moveSearchSelection(1)
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    moveSearchSelection(-1)
  } else if (e.key === 'Enter') {
    const picked = flatResults.value.find(item => item.path === activePath.value) || flatResults.value[0]
    if (picked) {
      e.preventDefault()
      selectResult(picked.path)
    }
  }
}

function openModule(module: Module) {
  if (module.key === 'Strategies') {
    // The module menu is the traditional page: the drawer is the list again.
    // A strategy already on the canvas stays there, so only the column changes
    // — except a creation session, which is its own page: the menu leaves it
    // for the list.
    strategyPanel.set('list')
    if (route.path === '/strategies' && route.query.id) {
      if (harness.value) router.push({ path: '/strategies', query: { id: BROWSE_TAB_ID } })
      return
    }
  }
  router.push(module.pages[0]?.path || module.path)
}

function openSettings() {
  router.push(settingsModule.value?.pages[0]?.path || '/settings?view=general')
}

function notificationTarget(item: any) {
  if (item.account_id) {
    return { path: '/trading', query: { view: 'accounts', account: String(item.account_id) } }
  }
  const text = `${item.title || ''} ${item.body || ''}`
  const runId = text.match(/\bbt-[a-z0-9]+\b/i)?.[0]
  if (runId) return { path: '/strategies/results', query: { run: runId } }
  const jobId = text.match(/\bcj-[a-z0-9-]+\b/i)?.[0]
  if (jobId) return { path: '/settings/jobs', query: { job: jobId } }
  const kind = String(item.kind || '').toLowerCase()
  if (kind.includes('backtest') || kind.includes('run')) return { path: '/strategies/results' }
  if (item.strategy_id) {
    return { path: '/strategies', query: { id: String(item.strategy_id) } }
  }
  return null
}

async function openNotification(item: any) {
  notificationsOpen.value = false
  const target = notificationTarget(item)
  if (target) router.push(target)
  if (!item.is_read) {
    try {
      await strategiesApi.markRead(item.id)
    } catch {
      // Navigation should not depend on the read receipt.
    }
    await loadNotifications()
  }
}

function formatTime(value: string | null) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  try {
    return date.toLocaleString(locale.value === 'zh' ? 'zh-CN' : 'en-US', {
      dateStyle: 'short',
      timeStyle: 'short',
    })
  } catch {
    return String(value)
  }
}

async function retryConnection() {
  const ok = await checkConnection()
  if (!ok) addToast(t('Still offline — the backend did not respond.'), 'error')
}

function handleKeyDown(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
    e.preventDefault()
    openGlobalSearch()
  }
  if (e.key === 'Escape' && showGlobalSearch.value) closeGlobalSearch()
}

onMounted(() => {
  window.addEventListener('keydown', handleKeyDown)
  jobsStore.start()
  startRealtime()
  loadNotifications()
  // A new notification is pushed the moment it is written; the badge no longer
  // waits for a minute-long poll.
  unsubscribeNotification = onRealtime('notification', () => void loadNotifications())
})
onUnmounted(() => {
  window.removeEventListener('keydown', handleKeyDown)
  jobsStore.stop()
  unsubscribeNotification?.()
  unsubscribeNotification = null
  stopRealtime()
})
</script>

<template>
  <div
    class="app-layout"
    :class="{
      'content-hidden': contentHidden,
      'rail-collapsed': layout.railCollapsed,
    }"
  >

    <aside class="rail">
      <div class="rail-head">
        <button class="rail-logo" title="AlphaForge" @click="openModule(modules[0])">AF</button>
        <div class="rail-brand">
          <span class="rail-brand-name">AlphaForge</span>
        </div>
        <button
          class="rail-icon-btn"
          :title="t('Search') + ' (⌘K)'"
          :aria-label="t('Search')"
          @click="openGlobalSearch"
        >
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
            <circle cx="6" cy="6" r="4.5" stroke="currentColor" stroke-width="1.2"/>
            <path d="M9.5 9.5L13 13" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
          </svg>
        </button>
      </div>

      <nav class="rail-nav" :aria-label="t('Modules')">
        <button
          v-for="m in railModules"
          :key="m.key"
          class="rail-module"
          :class="{ active: m.key === activeModule.key }"
          :title="t(m.label)"
          :aria-label="t(m.label)"
          @click="openModule(m)"
        >
          <svg width="15" height="15" viewBox="0 0 14 14" fill="none">
            <path
              v-for="(d, i) in iconPaths(m.icon)"
              :key="i"
              :d="d"
              stroke="currentColor"
              stroke-width="1.2"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
          <span class="rail-label">{{ t(m.label) }}</span>
        </button>
      </nav>

      <SessionList />

      <div class="rail-bottom">
        <button
          class="rail-module rail-settings"
          :class="{ active: activeModule.key === 'Settings' }"
          :title="t('Settings')"
          :aria-label="t('Settings')"
          @click="openSettings"
        >
          <svg width="15" height="15" viewBox="0 0 14 14" fill="none">
            <path
              v-for="(d, i) in iconPaths('config')"
              :key="i"
              :d="d"
              stroke="currentColor"
              stroke-width="1.2"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
          <span class="rail-label">{{ t('Settings') }}</span>
          <span v-if="jobsStore.attentionCount" class="rail-badge">
            {{ jobsStore.attentionCount > 9 ? '9+' : jobsStore.attentionCount }}
          </span>
        </button>
      </div>
    </aside>

    <PageMenuDrawer />

    <div
      v-if="notificationsOpen"
      class="notification-panel card"
    >
      <div class="notification-head">
        <h3>{{ t('Notifications') }}</h3>
        <div class="row-actions">
          <button class="btn btn-xs" @click="markAllRead">{{ t('Mark all read') }}</button>
          <button class="btn btn-xs" @click="notificationsOpen = false">{{ t('Close') }}</button>
        </div>
      </div>
      <div v-if="notificationsLoading" class="notification-empty">
        <span class="spinner"></span> {{ t('Loading…') }}
      </div>
      <template v-else>
        <div v-for="item in notifications" :key="item.id" class="notification-row" @click="openNotification(item)">
          <div>
            <div class="notification-title">{{ item.title }}</div>
            <div v-if="item.body" class="notification-body">{{ item.body }}</div>
            <div class="notification-meta">{{ t(item.kind || 'info') }} · {{ formatTime(item.created_at) }}</div>
          </div>
          <button class="btn btn-xs" @click.stop="markRead(item.id)">{{ t('Read') }}</button>
        </div>
        <div v-if="!notifications.length" class="notification-empty">{{ t('No unread notifications.') }}</div>
      </template>
    </div>

    <div class="top-actions">

        <button
          class="top-action"
          :class="{ active: notificationsOpen }"
          :title="t('Notifications')"
          :aria-label="t('Notifications')"
          @click="toggleNotifications"
        >
          <svg width="15" height="15" viewBox="0 0 14 14" fill="none">
            <path d="M3.5 6a3.5 3.5 0 0 1 7 0v3l1 1.5h-9L3.5 9z" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
            <path d="M5.5 11.5a1.5 1.5 0 0 0 3 0" stroke="currentColor" stroke-width="1.2"/>
          </svg>
          <span v-if="unreadCount" class="rail-badge">{{ unreadCount > 9 ? '9+' : unreadCount }}</span>
        </button>
        <button
          class="top-action"
          :class="{ active: layout.railCollapsed }"
          :title="layout.railCollapsed ? t('Show sidebar') : t('Hide sidebar')"
          :aria-label="layout.railCollapsed ? t('Show sidebar') : t('Hide sidebar')"
          :aria-pressed="layout.railCollapsed"
          @click="layout.toggleRail()"
        >
          <PanelIcon side="left" :size="16" />
        </button>
        <button
          v-if="!harness"
          class="top-action"
          :class="{ active: contentHidden }"
          :title="contentHidden ? t('Show content') : t('Hide content')"
          :aria-label="contentHidden ? t('Show content') : t('Hide content')"
          :aria-pressed="contentHidden"
          @click="toggleContent"
        >
          <PanelIcon side="right" :size="16" />
        </button>
      </div>

      <div class="main-area">
        <!-- A session page supplies the content column's only header. The
             target stays in the DOM on every page: it must exist before the
             artifact mounts, and it is outside the page's own subtree. -->
        <div v-show="sessionPage" class="content-head">
          <div id="af-artifact-head" class="content-head-body"></div>
          <span class="content-head-fallback">{{ t(activeModule.label) }}</span>
          <SessionSwitcher class="content-head-switch" />
        </div>
        <ModuleBar />
        <main
          class="content"
          :class="{ 'content-workbench': workbenchActive, 'content-session': sessionPage }"
        >
        <div v-if="offline" class="app-offline-banner">
          <span>{{ t('Backend unreachable — actions may fail until the connection returns.') }}</span>
          <button class="btn btn-xs" :disabled="checking" @click="retryConnection">
            {{ checking ? t('Checking…') : t('Retry') }}
          </button>
        </div>
        <slot />
      </main>
    </div>

    <div v-if="showGlobalSearch" class="global-search-overlay" @click.self="closeGlobalSearch">
      <div class="global-search">
        <div class="search-input-wrap">
          <svg width="16" height="16" viewBox="0 0 14 14" fill="none" class="gs-search-icon">
            <circle cx="6" cy="6" r="4.5" stroke="currentColor" stroke-width="1.2"/>
            <path d="M9.5 9.5L13 13" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
          </svg>
          <input v-model="globalSearchQuery" class="gs-input" :placeholder="t('Search pages, factors, strategies, accounts, instruments…')" autofocus @keydown="onSearchKey" />
          <span class="gs-hint">{{ t('↑↓ · ↵ · ESC') }}</span>
        </div>
        <div v-if="pageResults.length || entityGroups.length" class="gs-results">
          <div v-for="r in pageResults" :key="r.path" class="gs-result" :class="{ active: r.path === activePath }" @mouseenter="activePath = r.path" @click="selectResult(r.path)">
            <span class="gs-type">{{ t('Page') }}</span>
            <span class="gs-label">{{ t(r.label) }}</span>
            <span class="gs-path">{{ r.path }}</span>
          </div>
          <template v-for="group in entityGroups" :key="group.type">
            <div class="gs-group">{{ t(group.label) }}</div>
            <div v-for="item in group.items" :key="item.path" class="gs-result" :class="{ active: item.path === activePath }" @mouseenter="activePath = item.path" @click="selectResult(item.path)">
              <span class="gs-type">{{ t(group.type) }}</span>
              <span class="gs-label">
                {{ item.label }}
                <span v-if="item.detail" class="gs-detail">{{ item.detail }}</span>
              </span>
              <span class="gs-path">{{ item.path }}</span>
            </div>
          </template>
          <div v-if="searchFailed" class="gs-error-row">
            {{ t('Entity search failed — showing page matches only.') }}
          </div>
        </div>
        <div v-else class="gs-empty" :class="{ 'gs-error': searchFailed }">
          {{ searching ? t('Searching…') : searchFailed ? t('Search failed. Check the connection and try again.') : t('No results found.') }}
        </div>
      </div>
    </div>
    <ToastNotification />
  </div>
</template>

<style scoped>
.global-search-overlay {
  position: fixed; inset: 0; background: rgba(0,0,0,0.6);
  display: flex; align-items: flex-start; justify-content: center;
  padding-top: 15vh; z-index: 500;
}
.global-search {
  background: var(--card); border: 1px solid var(--border); border-radius: 12px;
  width: 560px; max-width: 90vw; max-height: 60vh; overflow-y: auto;
  box-shadow: 0 16px 64px rgba(0,0,0,0.5);
}
.search-input-wrap {
  display: flex; align-items: center; gap: 8px; padding: 12px 16px;
  border-bottom: 1px solid var(--border);
}
.gs-search-icon { color: var(--text2); opacity: 0.5; flex-shrink: 0; }
.gs-input {
  flex: 1; border: none; background: transparent; color: var(--text);
  font-size: 14px; outline: none;
}
.gs-input::placeholder { color: var(--text2); opacity: 0.6; }
.gs-hint { font-size: 10px; color: var(--text2); opacity: 0.5; }
.gs-results { padding: 6px 0; }
.gs-result {
  display: flex; align-items: center; gap: 8px; padding: 8px 16px;
  cursor: pointer; font-size: 12px;
}
.gs-result:hover { background: var(--hover); }
.gs-result.active { background: var(--hover); box-shadow: inset 2px 0 var(--primary); }
.gs-type {
  font-size: 9px; padding: 1px 6px; background: rgba(64,158,255,0.15);
  color: var(--primary); border-radius: 3px; text-transform: uppercase;
}
.gs-label { flex: 1; }
.gs-detail { font-size: 10px; color: var(--text2); margin-left: 6px; }
.gs-group {
  padding: 8px 16px 4px;
  font-size: 9px;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text2);
}
.gs-path { font-size: 10px; color: var(--text2); font-family: var(--mono); }
.gs-empty { padding: 24px 16px; text-align: center; color: var(--text2); font-size: 13px; }
.gs-empty.gs-error { color: var(--red); }
.gs-error-row {
  padding: 10px 16px 12px;
  font-size: 11px;
  color: var(--red);
}
.main-area { position: relative; }
/* The content column's single header on a session page. */
.content-head {
  display: flex;
  align-items: stretch;
  flex: 0 0 auto;
  min-height: var(--modulebar-h);
  min-width: 0;
  /* Right side is reserved for the notification/language cluster. */
  padding-right: 104px;
  background: var(--card);
  border-bottom: 1px solid var(--border);
}
.content-head-body {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: stretch;
}
/* An empty teleport target must not push the fallback title to the right. */
.content-head-body:empty { flex: 0 0 auto; }
.content-head-fallback {
  display: flex;
  align-items: center;
  padding: 0 14px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
  white-space: nowrap;
}
.content-head-body:not(:empty) ~ .content-head-fallback { display: none; }
.content-head-switch { display: none; }
.top-actions {
  position: fixed;
  top: 8px;
  right: 10px;
  display: flex;
  align-items: center;
  gap: 2px;
  z-index: 40;
}
.top-action {
  position: relative;
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text2);
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}
.top-action:hover { background: var(--hover); color: var(--text); }
.top-action.active { color: var(--text); }
.rail-badge {
  position: absolute;
  top: 2px;
  right: 2px;
  min-width: 14px;
  height: 14px;
  padding: 0 3px;
  border-radius: 7px;
  background: var(--red);
  color: #fff;
  font-size: 8px;
  line-height: 14px;
  text-align: center;
}
/* In a sidebar row the count sits at the end of the label, not over it. */
.rail-settings .rail-badge {
  position: static;
  margin-left: auto;
  flex: none;
}
.notification-panel {
  position: fixed;
  top: calc(var(--modulebar-h) + 4px);
  right: 10px;
  width: 340px;
  max-width: calc(100vw - 24px);
  max-height: 420px;
  overflow-y: auto;
  padding: 12px;
  z-index: 60;
}
.notification-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.notification-head h3 { font-size: 13px; }
.notification-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 0;
  border-bottom: 1px solid var(--border);
  cursor: pointer;
}
.notification-row:hover { background: var(--hover); }
.notification-body { font-size: 10px; color: var(--text2); margin-top: 2px; }
.notification-title { font-size: 12px; }
.notification-meta { font-size: 10px; color: var(--text2); font-family: var(--mono); }
.notification-empty { padding: 20px 0; text-align: center; color: var(--text2); font-size: 12px; }
.notification-empty .spinner { display: inline-block; vertical-align: middle; margin-right: 6px; }
@media (max-width: 768px) {
  .notification-panel { left: 8px; right: 8px; width: auto; }
}
@media (max-width: 900px) {
  /* The session list is hidden with the icons, so the header switches sessions. */
  .content-head-switch { display: flex; align-self: center; padding-right: 8px; }
  .content-head { padding-right: 100px; }
}

</style>
