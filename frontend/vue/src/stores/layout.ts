import { defineStore } from 'pinia'
import { ref, watch } from 'vue'

/**
 * Shell layout preference: whether the content column is hidden so the session
 * panel takes the window. The chat is the primary surface, so this is a normal
 * state and it persists across reloads. The menu rail can also be collapsed
 * to its icon column; both choices survive a reload.
 */

const STORAGE_KEY = 'af.layout'

type Stored = { contentHidden: boolean; railCollapsed: boolean }

function read(): Stored {
  const fallback: Stored = { contentHidden: false, railCollapsed: false }
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null')
    if (!raw || typeof raw !== 'object') return fallback
    return {
      contentHidden: raw.contentHidden === true,
      railCollapsed: raw.railCollapsed === true,
    }
  } catch {
    return fallback
  }
}

export const useLayoutStore = defineStore('layout', () => {
  const stored = read()
  const contentHidden = ref(stored.contentHidden)
  const railCollapsed = ref(stored.railCollapsed)

  watch([contentHidden, railCollapsed], () => {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          contentHidden: contentHidden.value,
          railCollapsed: railCollapsed.value,
        }),
      )
    } catch {
      // Storage unavailable; the choice lasts for this session.
    }
  })

  function toggleContent() {
    contentHidden.value = !contentHidden.value
  }

  function toggleRail() {
    railCollapsed.value = !railCollapsed.value
  }

  return { contentHidden, railCollapsed, toggleContent, toggleRail }
})
