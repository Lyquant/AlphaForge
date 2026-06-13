/**
 * Composable for common list data patterns: loading state, search filtering,
 * and item refresh.
 *
 * Replaces the repeated pattern in 8+ views:
 *   const items = ref<T[]>([])
 *   const loading = ref(false)
 *   const searchQuery = ref('')
 *   const filtered = computed(() => { ... search filter logic ... })
 *   async function load() { loading.value = true; try { ... } finally { ... } }
 *
 * Usage:
 *   const { items, loading, searchQuery, filtered, load } = useListData(
 *     () => factorsApi.list(),
 *     (resp) => resp.factors,
 *     { filterBy: (item, query) => item.name.includes(query) },
 *   )
 *   onMounted(load)
 */
import { ref, computed } from 'vue'

export interface UseListDataOptions<T> {
  /** Custom filter function. Default: case-insensitive search across all string values. */
  filterBy?: (item: T, query: string) => boolean
  /** Additional computed properties derived from items. */
  computeStats?: (items: T[]) => Record<string, unknown>
}

function useListData<T>(
  loadFn: () => Promise<unknown>,
  extractItems: (response: unknown) => T[],
  options: UseListDataOptions<T> = {},
) {
  const items = ref<T[]>([])
  const loading = ref(false)
  const searchQuery = ref('')
  const error = ref<string | null>(null)

  const filterBy = options.filterBy ?? ((item: T, query: string) => {
    const obj = item as Record<string, unknown>
    return Object.values(obj).some(v =>
      typeof v === 'string' && v.toLowerCase().includes(query),
    )
  })

  const filtered = computed(() => {
    if (!searchQuery.value) return items.value
    const q = searchQuery.value.toLowerCase()
    return items.value.filter(item => filterBy(item as T, q))
  })

  const stats = computed(() => options.computeStats ? options.computeStats(items.value as T[]) : {})

  async function load() {
    loading.value = true
    error.value = null
    try {
      const resp = await loadFn()
      items.value = extractItems(resp)
    } catch (e: unknown) {
      error.value = e instanceof Error ? e.message : String(e)
      items.value = []
    } finally {
      loading.value = false
    }
  }

  function reset() {
    items.value = []
    searchQuery.value = ''
    error.value = null
  }

  return { items, loading, searchQuery, error, filtered, stats, load, reset }
}
export { useListData }
