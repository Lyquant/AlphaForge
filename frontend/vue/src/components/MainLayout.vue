<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSidebarStore } from '../stores/sidebar'
import ToastNotification from './ToastNotification.vue'

const route = useRoute()
const router = useRouter()
const collapsed = ref(false)
const mobileOpen = ref(false)
const sidebar = useSidebarStore()

interface Page {
  key: string
  label: string
  path: string
  icon: string
}

interface Module {
  key: string
  label: string
  path: string
  icon: string
  pages: Page[]
}

const modules: Module[] = [
  {
    key: 'Factors',
    label: 'Factors',
    path: '/factors',
    icon: 'factors',
    pages: [
      { key: 'Factors', label: 'Factors', path: '/factors', icon: 'factors' },
      { key: 'Health', label: 'Factor Health', path: '/health', icon: 'pulse' },
    ],
  },
  {
    key: 'Data',
    label: 'Data',
    path: '/data',
    icon: 'data',
    pages: [{ key: 'Data', label: 'Data', path: '/data', icon: 'data' }],
  },
  {
    key: 'Indicators',
    label: 'Indicators',
    path: '/indicators',
    icon: 'indicators',
    pages: [{ key: 'Indicators', label: 'Indicators', path: '/indicators', icon: 'indicators' }],
  },
  {
    key: 'Strategies',
    label: 'Strategies',
    path: '/strategies',
    icon: 'strategies',
    pages: [{ key: 'Strategies', label: 'Strategies', path: '/strategies', icon: 'strategies' }],
  },
  {
    key: 'Backtest',
    label: 'Backtest',
    path: '/backtest',
    icon: 'backtest',
    pages: [{ key: 'Backtest', label: 'Backtest', path: '/backtest', icon: 'backtest' }],
  },
  {
    key: 'Trading',
    label: 'Trading',
    path: '/trading',
    icon: 'trading',
    pages: [{ key: 'Trading', label: 'Trading', path: '/trading', icon: 'trading' }],
  },
  {
    key: 'Settings',
    label: 'Settings',
    path: '/settings',
    icon: 'config',
    pages: [
      { key: 'Settings', label: 'Settings', path: '/settings', icon: 'config' },
      { key: 'Accounts', label: 'Accounts', path: '/accounts', icon: 'accounts' },
    ],
  },
]

/** Icon geometry: each entry is a list of SVG path definitions. */
const ICONS: Record<string, string[]> = {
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
const activeKey = computed(() => (route.name as string) || 'Factors')
const activeModule = computed(
  () => modules.find(m => m.pages.some(p => p.key === activeKey.value)) || modules[0],
)
const activePages = computed(() => activeModule.value.pages)
// Pages that put their entities in the sidebar, keyed by route name. The
// sidebar only renders a store list that belongs to the current page, so a
// late publish (or a stale owner) can never show another module's list.
const PUBLISHERS: Record<string, string> = {
  Indicators: 'indicators',
  Strategies: 'strategies',
  Backtest: 'backtest',
  Trading: 'trading',
}
const hasEntityList = computed(() => PUBLISHERS[activeKey.value] !== undefined)
const entityItems = computed(() =>
  hasEntityList.value && sidebar.owner === PUBLISHERS[activeKey.value] ? sidebar.items : [],
)
// The sidebar shows the module's content when a page publishes it (strategy
// list, indicator library, accounts). A module that publishes keeps the column
// even while empty, so "nothing yet" is visible instead of the column vanishing.
// Otherwise it falls back to the module's page links, and a single-page module
// with nothing to list gets no sidebar at all.
const showSidebar = computed(
  () => hasEntityList.value || entityItems.value.length > 0 || activePages.value.length > 1,
)
const sidebarTitle = computed(() =>
  entityItems.value.length ? sidebar.title || activeModule.value.label : activeModule.value.label,
)
const sidebarEmptyHint = computed(
  () =>
    ({
      Indicators: 'Loading the indicator library…',
      Strategies: 'No strategies yet — create one from the Strategies page.',
      Backtest: 'No strategies yet — create one in the Strategies module.',
      Trading: 'No paper accounts yet.',
    })[activeModule.value.label] || 'Nothing here yet.',
)
const groupedItems = computed(() => {
  const groups: { name: string; items: typeof entityItems.value }[] = []
  for (const item of entityItems.value) {
    const name = item.group || ''
    let bucket = groups.find(g => g.name === name)
    if (!bucket) {
      bucket = { name, items: [] }
      groups.push(bucket)
    }
    bucket.items.push(item)
  }
  return groups
})

// ── Global Search (Cmd+K) ──
const showGlobalSearch = ref(false)
const globalSearchQuery = ref('')

const results = computed(() => {
  const q = globalSearchQuery.value.toLowerCase().trim()
  if (!q) return pages.value
  return pages.value.filter(i => i.label.toLowerCase().includes(q) || i.path.includes(q))
})

function openGlobalSearch() {
  showGlobalSearch.value = true
  globalSearchQuery.value = ''
}
function closeGlobalSearch() {
  showGlobalSearch.value = false
}
function selectResult(path: string) {
  router.push(path)
  mobileOpen.value = false
  closeGlobalSearch()
}

function openModule(module: Module) {
  const current = module.pages.find(p => p.key === activeKey.value)
  router.push(current ? current.path : module.path)
  mobileOpen.value = false
}

function handleKeyDown(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
    e.preventDefault()
    openGlobalSearch()
  }
  if (e.key === 'Escape' && showGlobalSearch.value) closeGlobalSearch()
}

onMounted(() => window.addEventListener('keydown', handleKeyDown))
onUnmounted(() => window.removeEventListener('keydown', handleKeyDown))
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
          :title="m.label"
          :aria-label="m.label"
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
        </button>
      </nav>
      <button class="rail-action" title="Search (⌘K)" aria-label="Search" @click="openGlobalSearch">
        <svg width="15" height="15" viewBox="0 0 14 14" fill="none">
          <circle cx="6" cy="6" r="4.5" stroke="currentColor" stroke-width="1.2"/>
          <path d="M9.5 9.5L13 13" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
        </svg>
      </button>
      <div class="rail-spacer"></div>
      <div class="rail-current" :title="activeModule.label">
        <span class="rail-dot"></span>
        <span class="rail-current-label">{{ activeModule.label }}</span>
      </div>
    </aside>

    <aside v-if="showSidebar" class="sidebar" :class="{ collapsed, 'mobile-open': mobileOpen }">
      <div class="sidebar-header">
        <span class="logo">{{ sidebarTitle }}</span>
        <button class="sidebar-toggle" @click="collapsed = !collapsed" :title="collapsed ? 'Expand' : 'Collapse'">
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
            <path d="M2 4h10M2 7h10M2 10h10" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
          </svg>
        </button>
      </div>

      <nav v-if="entityItems.length" class="sidebar-nav">
        <div v-for="group in groupedItems" :key="group.name">
          <div v-if="group.name" class="nav-section-title">{{ group.name }}</div>
          <div
            v-for="item in group.items"
            :key="item.key"
            class="nav-item nav-entity"
            :class="{ active: item.key === sidebar.active }"
            :title="item.hint || item.label"
            @click="sidebar.select(item.key); mobileOpen = false"
          >
            <span class="nav-entity-label">{{ item.label }}</span>
            <span v-if="item.hint" class="nav-entity-hint" :class="item.tone">{{ item.hint }}</span>
          </div>
        </div>
      </nav>

      <nav v-else-if="hasEntityList" class="sidebar-nav">
        <div class="nav-empty">{{ sidebarEmptyHint }}</div>
      </nav>

      <nav v-else class="sidebar-nav">
        <div
          v-for="item in activePages"
          :key="item.key"
          class="nav-item"
          :class="{ active: item.key === activeKey }"
          @click="router.push(item.path)"
        >
          <span class="nav-icon">
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
              <path
                v-for="(d, i) in iconPaths(item.icon)"
                :key="i"
                :d="d"
                stroke="currentColor"
                stroke-width="1.2"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
            </svg>
          </span>
          <span class="nav-label">{{ item.label }}</span>
        </div>
      </nav>

      <div class="sidebar-footer">AlphaForge</div>
    </aside>

    <div class="main-area">
      <main class="content">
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
          <input v-model="globalSearchQuery" class="gs-input" placeholder="Search pages…" autofocus />
          <span class="gs-hint">ESC to close</span>
        </div>
        <div v-if="results.length > 0" class="gs-results">
          <div v-for="r in results" :key="r.path" class="gs-result" @click="selectResult(r.path)">
            <span class="gs-type">Page</span>
            <span class="gs-label">{{ r.label }}</span>
            <span class="gs-path">{{ r.path }}</span>
          </div>
        </div>
        <div v-else class="gs-empty">No results found.</div>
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
.gs-type {
  font-size: 9px; padding: 1px 6px; background: rgba(64,158,255,0.15);
  color: var(--primary); border-radius: 3px; text-transform: uppercase;
}
.gs-label { flex: 1; }
.gs-path { font-size: 10px; color: var(--text2); font-family: var(--mono); }
.gs-empty { padding: 24px 16px; text-align: center; color: var(--text2); font-size: 13px; }
</style>
