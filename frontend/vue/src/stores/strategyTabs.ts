import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

/**
 * One strategy tab: a whole research workbench for a single strategy.
 *
 * The id is the strategy_id itself, so `?id=` is both the deep link and the
 * tab key. There is no draft tab: "+" creates the strategy first, so every
 * tab has an id (and its own assistant) from the moment it opens.
 */
export interface StrategyTab {
  id: string
  label: string
  origin: string
  /** The inner detail tab last shown, so switching away does not lose it. */
  tab: string
  /** A "new strategy" session: the conversation creates the strategy. */
  creating?: boolean
}

export const DRAFT_TAB_ID = 'new'
/** The tab that lists every strategy instead of opening one. */
export const BROWSE_TAB_ID = 'browse'

const STORAGE_KEY = 'af.strategyTabs'
const MAX_TABS = 10

function text(value: unknown, fallback = '') {
  return typeof value === 'string' ? value : fallback
}

function normalize(raw: any): { tabs: StrategyTab[]; activeId: string } {
  const rows = Array.isArray(raw?.tabs) ? raw.tabs : []
  const tabs = rows
    .filter(
      (row: any) =>
        row && typeof row.id === 'string' && row.id && row.id !== DRAFT_TAB_ID,
    )
    .map((row: any) => ({
      id: row.id,
      label: text(row.label) || row.id,
      origin: text(row.origin, 'ui'),
      tab: text(row.tab, 'overview'),
      creating: row.creating === true,
    }))
    .slice(-MAX_TABS)
  return { tabs, activeId: text(raw?.activeId) }
}

function read(): { tabs: StrategyTab[]; activeId: string } {
  try {
    return normalize(JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null'))
  } catch {
    return { tabs: [], activeId: '' }
  }
}

/**
 * Strategy tabs for the Strategies workbench.
 *
 * The URL stays the source of truth for what is visible (`?id=<strategy_id>`);
 * these records only remember which strategies are open and what to call them.
 * A tab is never the owner of research state — the workbench component is, and
 * it is keyed by the tab id so switching tabs cannot leak state across them.
 */
export const useStrategyTabsStore = defineStore('strategyTabs', () => {
  const tabs = ref<StrategyTab[]>([])
  const activeId = ref('')
  let loaded = false

  function persist() {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({ tabs: tabs.value, activeId: activeId.value }),
      )
    } catch {
      // Storage can be unavailable; tabs then last for this session.
    }
  }

  function init() {
    if (loaded) return
    loaded = true
    const stored = read()
    tabs.value = stored.tabs
    activeId.value = stored.tabs.some(tab => tab.id === stored.activeId)
      ? stored.activeId
      : stored.tabs[tabs.value.length - 1]?.id || ''
  }

  const activeTab = computed(() => tabs.value.find(tab => tab.id === activeId.value) || null)

  /** The session list as stored on the server (workspace sync). */
  function snapshot() {
    return { tabs: tabs.value, activeId: activeId.value }
  }

  /** Adopt a workspace record fetched from the server. */
  function hydrate(value: any) {
    if (!value || typeof value !== 'object') return
    const stored = normalize(value)
    loaded = true
    tabs.value = stored.tabs
    activeId.value = stored.tabs.some(tab => tab.id === stored.activeId)
      ? stored.activeId
      : stored.tabs[stored.tabs.length - 1]?.id || ''
    persist()
  }

  /** Open a tab (or refresh its label) and make it active. */
  function open(tab: {
    id: string
    label?: string
    origin?: string
    tab?: string
    creating?: boolean
  }): StrategyTab {
    const existing = tabs.value.find(item => item.id === tab.id)
    if (existing) {
      if (tab.label) existing.label = tab.label
      if (tab.origin) existing.origin = tab.origin
      if (tab.tab) existing.tab = tab.tab
      if (tab.creating !== undefined) existing.creating = tab.creating
      activeId.value = tab.id
      persist()
      return existing
    }
    const created: StrategyTab = {
      id: tab.id,
      label: tab.label || tab.id,
      origin: tab.origin || 'ui',
      tab: tab.tab || 'overview',
      creating: tab.creating === true,
    }
    tabs.value = [...tabs.value, created].slice(-MAX_TABS)
    activeId.value = created.id
    persist()
    return created
  }

  function activate(id: string) {
    if (!tabs.value.some(tab => tab.id === id) || activeId.value === id) return
    activeId.value = id
    persist()
  }

  function rename(id: string, label: string, origin?: string) {
    const tab = tabs.value.find(item => item.id === id)
    if (!tab) return
    if (tab.label === label && (origin === undefined || tab.origin === origin)) return
    tab.label = label || tab.id
    if (origin !== undefined) tab.origin = origin
    persist()
  }

  function setTab(id: string, tab: string) {
    const row = tabs.value.find(item => item.id === id)
    if (!row || row.tab === tab) return
    row.tab = tab
    persist()
  }

  /** The inner tab this strategy was last showing. */
  function tabOf(id: string): string {
    return tabs.value.find(item => item.id === id)?.tab || ''
  }

  /** Swap the draft tab for the saved strategy without touching the others. */
  function replaceId(
    oldId: string,
    next: { id: string; label: string; origin?: string },
  ) {
    const index = tabs.value.findIndex(tab => tab.id === oldId)
    if (index < 0) {
      open(next)
      return
    }
    tabs.value[index] = {
      id: next.id,
      label: next.label || next.id,
      origin: next.origin || 'ui',
      tab: 'overview',
    }
    activeId.value = next.id
    persist()
  }

  /** Remove a tab and return the id that should be active next (null when empty). */
  function close(id: string): string | null {
    const index = tabs.value.findIndex(tab => tab.id === id)
    if (index < 0) return activeId.value || null
    tabs.value = tabs.value.filter(tab => tab.id !== id)
    if (activeId.value === id) {
      const next = tabs.value[Math.max(0, index - 1)] || tabs.value[0] || null
      activeId.value = next?.id || ''
    }
    persist()
    return activeId.value || null
  }

  function forget(id: string) {
    if (!tabs.value.some(tab => tab.id === id)) return
    close(id)
  }

  return {
    tabs,
    activeId,
    activeTab,
    init,
    snapshot,
    hydrate,
    open,
    activate,
    rename,
    setTab,
    tabOf,
    replaceId,
    close,
    forget,
  }
})
