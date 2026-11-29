import { ref, type Ref } from 'vue'

export type LastScope = 'factor' | 'strategy' | 'account' | 'instance' | 'symbol' | 'pool'

/** The last entity a module opened, so a workbench can land on content
 *  instead of an empty canvas. URL state always wins over this value. */
export function useLastEntity(scope: LastScope) {
  const storageKey = `af.last.${scope}`
  const last = ref('')
  try {
    last.value = localStorage.getItem(storageKey) || ''
  } catch {
    // Storage unavailable; the workbench still works for this session.
  }

  function remember(id: string) {
    if (!id) return
    last.value = id
    try {
      localStorage.setItem(storageKey, id)
    } catch {
      // Keep the in-memory value.
    }
  }

  function clear() {
    last.value = ''
    try {
      localStorage.removeItem(storageKey)
    } catch {
      // Keep the in-memory value.
    }
  }

  return { last: last as Ref<string>, remember, clear }
}

export default useLastEntity
