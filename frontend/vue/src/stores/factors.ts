import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { factorsApi } from '../services/factors'

interface Factor {
  id: string
  factor: string
  category: string
  description: string
  status: string
  source: string
  created_at: string | null
}

interface FactorIC {
  factor_id: string
  factor_name: string
  category: string
  description: string
  status: string
  source: string
  ic_mean: number | null
  ic_std: number | null
  ic_ir: number | null
  ic_positive_ratio: number | null
  symbol_count: number | null
  date_count: number | null
  computed_at: string | null
}

interface ComputeState {
  status: string
  progress: number
  computed: number
  total: number
  error: string | null
  logs: Array<{ ts: string; msg: string }>
  phases?: Record<string, { current: number; done: boolean }>
}

export const useFactorStore = defineStore('factors', () => {
  const factors = ref<Factor[]>([])
  const factorsWithIC = ref<FactorIC[]>([])
  const loading = ref(false)
  const selectedStockPool = ref('')

  // Compute state
  const computeState = ref<ComputeState>({
    status: 'idle', progress: 0, computed: 0, total: 0, error: null, logs: [],
  })

  // Computed
  const activeFactors = computed(() => factors.value.filter(f => f.status === 'active'))
  const factorCategories = computed(() => [...new Set(factors.value.map(f => f.category))])
  const isComputing = computed(() => computeState.value.status === 'running')

  // Factor actions
  async function refresh() {
    loading.value = true
    try {
      const resp: any = await factorsApi.list(200)
      factors.value = resp.factors || []
    } catch(e) {
      factors.value = []
    } finally {
      loading.value = false
    }
  }

  async function refreshWithIC(pool?: string) {
    loading.value = true
    try {
      const resp: any = await factorsApi.listFactorsWithIC(pool)
      factorsWithIC.value = resp.factors || []
    } catch(e) {
      factorsWithIC.value = []
    } finally {
      loading.value = false
    }
  }

  async function toggleStatus(factorName: string) {
    const f = factors.value.find(x => x.factor === factorName)
    if (!f) return
    const next = f.status === 'active' ? 'inactive' : 'active'
    try {
      await factorsApi.updateStatus(factorName, next)
      f.status = next
    } catch(e) { /* ignored */ }
  }

  // Compute actions
  async function startCompute(stockPool?: string, factorPool?: string) {
    const resp: any = await factorsApi.computeAll(stockPool, factorPool)
    if (resp.status === 'started') {
      await refreshComputeProgress()
    }
    return resp
  }

  async function refreshComputeProgress() {
    try {
      const resp: any = await factorsApi.computeProgress()
      computeState.value = resp as ComputeState
    } catch(e) { /* ignored */ }
  }

  // Stock pools
  async function listStockPools() {
    const resp: any = await factorsApi.listStockPools()
    return resp.pools || []
  }

  // ── Workbench selection state ──────────────────────────────────
  const workbenchSelectedFactors = ref<Set<string>>(new Set())

  function toggleWorkbenchSelection(name: string) {
    if (workbenchSelectedFactors.value.has(name)) {
      workbenchSelectedFactors.value.delete(name)
    } else {
      workbenchSelectedFactors.value.add(name)
    }
    workbenchSelectedFactors.value = new Set(workbenchSelectedFactors.value)
  }

  function clearWorkbenchSelection() {
    workbenchSelectedFactors.value = new Set()
  }

  return {
    factors, factorsWithIC, loading, selectedStockPool,
    computeState,
    activeFactors, factorCategories, isComputing,
    refresh, refreshWithIC, toggleStatus,
    startCompute, refreshComputeProgress,
    listStockPools,
    workbenchSelectedFactors, toggleWorkbenchSelection, clearWorkbenchSelection,
  }
})
