import { defineStore } from 'pinia'
import { ref, watch } from 'vue'

/**
 * Shell layout preference: whether the content column is hidden so the session
 * panel takes the window. The chat is the primary surface, so this is a normal
 * state and it persists across reloads. The menu rail is always visible.
 */

const STORAGE_KEY = 'af.layout'

type Stored = { contentHidden: boolean }

function read(): Stored {
  const fallback: Stored = { contentHidden: false }
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null')
    if (!raw || typeof raw !== 'object') return fallback
    return { contentHidden: raw.contentHidden === true }
  } catch {
    return fallback
  }
}

export const useLayoutStore = defineStore('layout', () => {
  const stored = read()
  const contentHidden = ref(stored.contentHidden)

  watch(contentHidden, () => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ contentHidden: contentHidden.value }))
    } catch {
      // Storage unavailable; the choice lasts for this session.
    }
  })

  function toggleContent() {
    contentHidden.value = !contentHidden.value
  }

  return { contentHidden, toggleContent }
})
