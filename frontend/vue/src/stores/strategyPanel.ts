import { defineStore } from 'pinia'
import { ref } from 'vue'

const STORAGE_KEY = 'af.strategies.panel'

export type StrategyPanelMode = 'list' | 'session'

function read(): StrategyPanelMode {
  try {
    return localStorage.getItem(STORAGE_KEY) === 'session' ? 'session' : 'list'
  } catch {
    return 'list'
  }
}

/**
 * What the middle column shows on the Strategies page.
 *
 * The module menu is the traditional page: the drawer is the strategy list.
 * A session opened from the session list is the harness: the drawer is that
 * session's own assistant. The entry point decides which one it is, and the
 * choice is remembered so a reload does not swap the column.
 *
 * A "new strategy" session is a page of its own and always shows its
 * assistant; whether its workbench exists is the session's own state
 * (`creating` on the tab), not a column mode.
 */
export const useStrategyPanelStore = defineStore('strategyPanel', () => {
  const mode = ref<StrategyPanelMode>(read())

  function set(value: StrategyPanelMode) {
    if (mode.value === value) return
    mode.value = value
    try {
      localStorage.setItem(STORAGE_KEY, value)
    } catch {
      // Storage can be unavailable; the mode then lasts for this session.
    }
  }

  return { mode, set }
})
