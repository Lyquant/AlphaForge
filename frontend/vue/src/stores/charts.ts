import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { defaultSymbol } from '../services/marketDefaults'

/** One chart tab: an independent market/symbol/interval view. */
export interface ChartTab {
  id: string
  market: string
  symbol: string
  interval: string
}

const STORAGE_KEY = '{{SECRET_3ptlj4wz}}'
const MAX_TABS = 12

let seq = 0

function newId() {
  seq += 1
  return `ch-${Date.now().toString(36)}-${seq}`
}

function text(value: unknown, fallback = '') {
  return typeof value === 'string' ? value : fallback
}

function normalize(raw: any): { tabs: ChartTab[]; activeId: string } {
  const rows = Array.isArray(raw?.tabs) ? raw.tabs : []
  const tabs = rows
    .filter((row: any) => row && typeof row.id === 'string' && row.id)
    .map((row: any) => ({
      id: row.id,
      market: text(row.market, 'cn_a'),
      symbol: text(row.symbol),
      interval: text(row.interval, '1d'),
    }))
    .slice(0, MAX_TABS)
  return { tabs, activeId: text(raw?.activeId) }
}

function read(): { tabs: ChartTab[]; activeId: string } {
  try {
    return normalize(JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null'))
  } catch {
    return { tabs: [], activeId: '' }
  }
}

/**
 * Chart tabs for the Indicators workbench.
 *
 * Each tab is a market/symbol/interval triple; the URL carries `?chart=<id>`
 * plus the tab's current values, so a tab is deep-linkable and refresh-safe.
 * The route stays the source of truth for the visible chart — these records
 * only remember what each tab was showing.
 */
export const useChartsStore = defineStore('charts', () => {
  const tabs = ref<ChartTab[]>([])
  const activeId = ref('')
  let loaded = false

  function persist() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ tabs: tabs.value, activeId: activeId.value }))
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
      : (stored.tabs[0]?.id || '')
  }

  const activeTab = computed(() => tabs.value.find(tab => tab.id === activeId.value) || null)

  function snapshot() {
    return { tabs: tabs.value, activeId: activeId.value }
  }

  function hydrate(value: any) {
    if (!value || typeof value !== 'object') return
    const stored = normalize(value)
    loaded = true
    tabs.value = stored.tabs
    activeId.value = stored.tabs.some(tab => tab.id === stored.activeId)
      ? stored.activeId
      : (stored.tabs[0]?.id || '')
    persist()
  }

  function create(seed: Partial<ChartTab> = {}): ChartTab {
    const market = seed.market || activeTab.value?.market || 'cn_a'
    const tab: ChartTab = {
      id: newId(),
      market,
      symbol: seed.symbol !== undefined ? seed.symbol : defaultSymbol(market),
      interval: seed.interval || activeTab.value?.interval || '1d',
    }
    tabs.value = [...tabs.value, tab].slice(-MAX_TABS)
    activeId.value = tab.id
    persist()
    return tab
  }

  function createDefault(): ChartTab {
    return create()
  }

  function findChart(market: string, symbol: string): ChartTab | null {
    if (!symbol) return null
    return tabs.value.find(tab => tab.symbol === symbol && tab.market === market) || null
  }

  function activate(id: string) {
    if (!tabs.value.some(tab => tab.id === id) || activeId.value === id) return
    activeId.value = id
    persist()
  }

  function update(id: string, patch: Partial<Omit<ChartTab, 'id'>>) {
    const tab = tabs.value.find(item => item.id === id)
    if (!tab) return
    const next = { ...tab, ...patch }
    if (next.market === tab.market && next.symbol === tab.symbol && next.interval === tab.interval) return
    Object.assign(tab, next)
    persist()
  }

  /** Remove a tab and return the id that should be active next (null when none are left). */
  function remove(id: string): string | null {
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

  return {
    tabs,
    activeId,
    activeTab,
    init,
    snapshot,
    hydrate,
    create,
    createDefault,
    findChart,
    activate,
    update,
    remove,
  }
})
