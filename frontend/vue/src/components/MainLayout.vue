<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { searchApi } from '../services/search'
import type { SearchGroup } from '../services/search'
import { checkConnection, checking, offline } from '../services/connectivity'
import { strategiesApi } from '../services/strategies'
import { useJobsStore } from '../stores/jobs'
import { useToast } from '../stores/toast'
import { modules, type Module } from '../navigation'
import { t, useI18n } from '../i18n'
import ToastNotification from './ToastNotification.vue'

const route = useRoute()
const router = useRouter()
const collapsed = ref(false)
const mobileOpen = ref(false)
const jobsStore = useJobsStore()
const { locale, setLocale } = useI18n()
const { addToast } = useToast()
const notificationsOpen = ref(false)
const notifications = ref<any[]>([])
const notificationsLoading = ref(false)
const unreadCount = ref(0)
let notificationPoll: ReturnType<typeof setInterval> | null = null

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

/** Icon geometry: each entry is a list of SVG path definitions. */
const ICONS: Record<string, string[]> = {
  home: ['M2 6.5L7 2l5 4.5V13H2z', 'M5.5 13V8.5h3V13'],
  markets: [
    'M7 1.5a5.5 5.5 0 1 0 0 11a5.5 5.5 0 0 0 0-11',
    'M1.5 7h11',
    'M7 1.5c2.2 2 2.2 9 0 11',
    'M7 1.5c-2.2 2-2.2 9 0 11',
  ],
  factors: ['M7 1v5l3 4H4l3-4V1z', 'M3 11h8'],
  data: [
    'M2 3.5a5 2 0 0 0 10 0a5 2 0 0 0-10 0',
    'M2 3.5v7a5 2 0 0 0 10 0v-7',
    'M2 7a5 2 0 0 0 10 0',
  ],
  indicators: ['M1 10l2.5-4 2 6 2.5-9 2 7 3-3'],
  strategies: ['M1 3h12l-4.5 5.5v4L6 14V8.5z'],
  backtest: ['M7 2a5 5 0 1 1-4.7 3.3', 'M2 2v3.6h3.6', 'M7 4.5V7l2 1.4'],
  trading: ['M3 11V6', 'M7 11V3', 'M11 11V8', 'M1 12.5h12'],
  tasks: ['M2 2h12', 'M2 5.5h12', 'M2 9h8', 'M2 12.5h5', 'M11.5 8.5v4', 'M9.5 10.5h4'],
  config: [
    'M7 5a2 2 0 1 0 0 4a2 2 0 0 0 0-4',
    'M7 1v2',
    'M7 11v2',
    'M1 7h2',
    'M11 7h2',
    'M2.8 2.8l1.4 1.4',
    'M9.8 9.8l1.4 1.4',
    'M2.8 11.2l1.4-1.4',
    'M9.8 4.2l1.4-1.4',
  ],
  pulse: ['M1 7h3l1.5-4 2.5 8 1.5-4H13'],
  accounts: ['M7 1.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 0 0 0-5', 'M2 12.5c0-2.2 2.2-3.5 5-3.5s5 1.3 5 3.5'],
}

const iconPaths = (icon: string) => ICONS[icon] || ICONS.config

const pages = computed(() => modules.flatMap(m => m.pages))
const baseKey = computed(() => (route.name as string) || 'Factors')
const STRATEGY_TABS = ['overview', 'code', 'instances', 'backtest', 'logs']
const activeKey = computed(() => {
  let view = String(route.query.view || '')
  if (!view && baseKey.value === 'Trading') view = 'operations'
  if (baseKey.value === 'Strategies' && String(route.query.id || '')) {
    const raw = String(route.query.tab || 'overview')
    const tab = raw === 'versions' ? 'code' : raw
    return `Strategies:${STRATEGY_TABS.includes(tab) ? tab : 'overview'}`
  }
  return view ? `${baseKey.value}:${view}` : baseKey.value
})
const activeModule = computed(
  () =>
    modules.find(m => m.pages.some(p => p.key.split(':')[0] === baseKey.value)) ||
    modules[0],
)
const activePages = computed(() => {
  const base = activeModule.value.pages
  if (activeModule.value.key !== 'Strategies') return base
  const id = String(route.query.id || '')
  if (!id) return base
  const basePath = `/strategies?id=${encodeURIComponent(id)}`
  return [
    { key: 'Strategies', label: 'Strategies', path: '/strategies', icon: 'strategies' },
    { key: 'Strategies:overview', label: 'Overview', path: basePath, icon: 'strategies' },
    { key: 'Strategies:code', label: 'Source & versions', path: `${basePath}&tab=code`, icon: 'strategies' },
    { key: 'Strategies:instances', label: 'Deployments', path: `${basePath}&tab=instances`, icon: 'trading' },
    { key: 'Strategies:backtest', label: 'Strategy backtests', path: `${basePath}&tab=backtest`, icon: 'backtest' },
    { key: 'Strategies:logs', label: 'Activity', path: `${basePath}&tab=logs`, icon: 'pulse' },
  ]
})

// Pages that declare a group are listed under a section heading, so a module
// with many related pages does not read as one flat list.
const sidebarEntries = computed(() => {
  const entries: { kind: 'group' | 'item'; key: string; label: string; item?: any }[] = []
  let currentGroup = ''
  for (const item of activePages.value) {
    const group = item.group || ''
    if (group && group !== currentGroup) {
      entries.push({ kind: 'group', key: `group:${group}`, label: group })
      currentGroup = group
    }
    entries.push({ kind: 'item', key: item.key, label: item.label, item })
  }
  return entries
})

// Keep the browser tab title in step with the current page while preserving
// the locale-aware base title.
const routeLabel = computed(() => {
  const page = [...activePages.value, ...pages.value].find(p => p.key === activeKey.value)
  return page?.label || activeModule.value.label
})
const sidebarTitle = computed(() => activeModule.value.label)
// Anchor the notification panel to the right of whatever column is showing so
// it never covers the sidebar menu.
const notificationLeft = computed(() => {
  if (!showSidebar.value) return 'calc(var(--rail-w) + 8px)'
  return collapsed.value
    ? 'calc(var(--rail-w) + 8px)'
    : 'calc(var(--rail-w) + var(--sidebar-w) + 8px)'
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
// The middle column is the module's function menu. Entity browsing lives in
// the page body (searchable, server-paginated tables), so this column stays a
// fixed, small menu as each module grows.
// A single-page module (Home) needs no middle column; the content area takes the width.
const showSidebar = computed(() => activePages.value.length > 1)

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
  mobileOpen.value = false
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
  router.push(module.pages[0]?.path || module.path)
  mobileOpen.value = false
}

function openPage(path: string) {
  router.push(path)
  mobileOpen.value = false
}

function notificationTarget(item: any) {
  if (item.account_id) {
    return { path: '/trading', query: { view: 'accounts', account: String(item.account_id) } }
  }
  const text = `${item.title || ''} ${item.body || ''}`
  const runId = text.match(/\bbt-[a-z0-9]+\b/i)?.[0]
  if (runId) return { path: '/strategies/results', query: { run: runId } }
  const jobId = text.match(/\bcj-[a-z0-9-]+\b/i)?.[0]
  if (jobId) return { path: '/tasks', query: { job: jobId } }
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
  loadNotifications()
  notificationPoll = setInterval(loadNotifications, 60_000)
})
onUnmounted(() => {
  window.removeEventListener('keydown', handleKeyDown)
  jobsStore.stop()
  if (notificationPoll) clearInterval(notificationPoll)
})
</script>

<template>
  <div class="app-layout">

    <aside class="rail">
      <button class="rail-logo" title="AlphaForge" @click="openModule(modules[0])">AF</button>
      <button
        v-if="showSidebar"
        class="rail-menu"
        title="Menu"
        aria-label="Menu"
        @click="mobileOpen = !mobileOpen"
      >
        <svg width="15" height="15" viewBox="0 0 14 14" fill="none">
          <path d="M2 4h10M2 7h10M2 10h10" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
        </svg>
      </button>
      <nav class="rail-modules">
        <button
          v-for="m in modules"
          :key="m.key"
          class="rail-module"
          :class="{ active: m.key === activeModule.key }"
          :title="t(m.label)"
          :aria-label="t(m.label)"
          @click="openModule(m)"
        >
          <svg width="16" height="16" viewBox="0 0 14 14" fill="none">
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
          <span v-if="m.key === 'Tasks' && jobsStore.attentionCount" class="rail-badge">
            {{ jobsStore.attentionCount > 9 ? '9+' : jobsStore.attentionCount }}
          </span>
        </button>
      </nav>
      <button class="rail-action" :title="t('Notifications')" :aria-label="t('Notifications')" @click="toggleNotifications">
        <svg width="15" height="15" viewBox="0 0 14 14" fill="none">
          <path d="M3.5 6a3.5 3.5 0 0 1 7 0v3l1 1.5h-9L3.5 9z" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
          <path d="M5.5 11.5a1.5 1.5 0 0 0 3 0" stroke="currentColor" stroke-width="1.2"/>
        </svg>
        <span v-if="unreadCount" class="rail-badge">{{ unreadCount > 9 ? '9+' : unreadCount }}</span>
      </button>
      <button class="rail-action" :title="t('Search') + ' (⌘K)'" :aria-label="t('Search')" @click="openGlobalSearch">
        <svg width="15" height="15" viewBox="0 0 14 14" fill="none">
          <circle cx="6" cy="6" r="4.5" stroke="currentColor" stroke-width="1.2"/>
          <path d="M9.5 9.5L13 13" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
        </svg>
      </button>
      <button class="rail-action rail-lang" :title="t('Switch language')" :aria-label="t('Switch language')" @click="setLocale(locale === 'zh' ? 'en' : 'zh')">
        {{ locale === 'zh' ? 'EN' : '中' }}
      </button>
      <button
        v-if="showSidebar"
        class="rail-collapse"
        :title="collapsed ? t('Expand') : t('Collapse')"
        :aria-label="collapsed ? t('Expand') : t('Collapse')"
        @click="collapsed = !collapsed"
      >
        <svg width="15" height="15" viewBox="0 0 14 14" fill="none">
          <rect x="1.5" y="2.5" width="11" height="9" rx="1.5" stroke="currentColor" stroke-width="1.2"/>
          <path d="M5.5 2.5v9" stroke="currentColor" stroke-width="1.2"/>
        </svg>
      </button>
    </aside>

    <div
      v-if="notificationsOpen"
      class="notification-panel card"
      :style="{ left: notificationLeft }"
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

    <aside v-if="showSidebar" class="sidebar" :class="{ collapsed, 'mobile-open': mobileOpen }">
      <div class="sidebar-header">
        <span class="logo">{{ t(sidebarTitle) }}</span>
      </div>

      <nav class="sidebar-nav">
        <template v-for="entry in sidebarEntries" :key="entry.key">
          <div v-if="entry.kind === 'group'" class="nav-group">{{ t(entry.label) }}</div>
          <div
            v-else
            class="nav-item"
            :class="{ active: entry.item.key === activeKey }"
            @click="openPage(entry.item.path)"
          >
            <span class="nav-icon">
              <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
                <path
                  v-for="(d, i) in iconPaths(entry.item.icon)"
                  :key="i"
                  :d="d"
                  stroke="currentColor"
                  stroke-width="1.2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                />
              </svg>
            </span>
            <span class="nav-label">{{ t(entry.item.label) }}</span>
          </div>
        </template>
      </nav>
    </aside>

    <div class="main-area">
      <main class="content">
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
.rail-action { position: relative; }
.rail-lang { font-size: 11px; font-weight: 600; letter-spacing: 0; }
/* CJK glyphs read wrong when rotated; keep Chinese horizontal. */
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
.notification-panel {
  position: fixed;
  left: calc(var(--rail-w) + 8px);
  bottom: 16px;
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
  .notification-panel { left: calc(var(--rail-w) + 8px) !important; }
}

/* ── App chrome: rail top row and the page header bar ───────────────── */
.rail-collapse {
  width: 36px;
  height: 36px;
  margin: 6px 0 2px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--sidebar-text);
  opacity: 0.62;
  cursor: pointer;
  display: grid;
  place-items: center;
  flex-shrink: 0;
  transition: background 0.12s, opacity 0.12s;
}
.rail-collapse:hover { background: rgba(255,255,255,0.08); opacity: 1; }
@media (max-width: 768px) { .rail-collapse { display: none; } }

</style>
