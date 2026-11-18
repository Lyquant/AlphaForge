import { defineStore } from 'pinia'
import { ref } from 'vue'

/**
 * The sidebar's entity list.
 *
 * A module's sidebar should show the module's actual content — the strategies
 * that exist, the indicator library, the runs, the accounts — instead of
 * repeating the module name as a nav item. Pages publish their list here and
 * the layout renders it; a page that publishes nothing leaves the sidebar to
 * the module's page links (or hides it when there is only one page).
 */

export interface SidebarItem {
  key: string
  label: string
  hint?: string
  group?: string
  tone?: string
}

export const useSidebarStore = defineStore('moduleSidebar', () => {
  const owner = ref('')
  const title = ref('')
  const items = ref<SidebarItem[]>([])
  const active = ref('')
  const selectHandler = ref<((key: string) => void) | null>(null)

  function publish(config: {
    owner: string
    title: string
    items: SidebarItem[]
    active: string
    onSelect: (key: string) => void
  }) {
    owner.value = config.owner
    title.value = config.title
    items.value = config.items
    active.value = config.active
    selectHandler.value = config.onSelect
  }

  function select(key: string) {
    active.value = key
    selectHandler.value?.(key)
  }

  function clear(id: string) {
    if (owner.value !== id) return
    owner.value = ''
    title.value = ''
    items.value = []
    active.value = ''
    selectHandler.value = null
  }

  return { owner, title, items, active, publish, select, clear }
})
