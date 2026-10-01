import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { factorsApi } from '../services/factors'
import type { FactorRow } from '../types'

export interface FactorMetrics {
  ic_mean: number | null
  ic_ir: number | null
  ic_positive_ratio: number | null
  best_ic: number | null
  n_libraries: number
}

const DETAIL_CONCURRENCY = 8

export interface FactorFilters {
  q?: string
  status?: string[]
  tier?: string[]
  submission_status?: string[]
  author?: string[]
  computation_cost_hint?: string[]
  license?: string[]
  sort_by?: string
  sort_dir?: 'asc' | 'desc'
}

const PAGE_SIZE = 500

export const useFactorStore = defineStore('factors', () => {
  const factors = ref<FactorRow[]>([])
  const total = ref(0)
  const metrics = ref<Record<string, FactorMetrics>>({})
  const loading = ref(false)
  const hydrated = ref(false)
  const filters = ref<FactorFilters>({})

  const activeFactors = computed(() => factors.value.filter(f => f.status === 'active'))
  const categories = computed(() => [...new Set(factors.value.map(f => f.category).filter(Boolean))].sort())

  async function load() {
    loading.value = true
    try {
      const f = filters.value
      const resp = (await factorsApi.list({
        limit: PAGE_SIZE,
        sort_by: f.sort_by || 'factor_name',
        sort_dir: f.sort_dir || 'asc',
        q: f.q || undefined,
        status: f.status?.length ? f.status.join(',') : undefined,
        tier: f.tier?.length ? f.tier.join(',') : undefined,
        submission_status: f.submission_status?.length ? f.submission_status.join(',') : undefined,
        author: f.author?.length ? f.author.join(',') : undefined,
        computation_cost_hint: f.computation_cost_hint?.length ? f.computation_cost_hint.join(',') : undefined,
        license: f.license?.length ? f.license.join(',') : undefined,
      })) as { factors?: FactorRow[]; total?: number }
      factors.value = resp.factors || []
      total.value = resp.total || 0
    } catch {
      factors.value = []
      total.value = 0
    } finally {
      loading.value = false
    }
  }

  async function setFilters(next: Partial<FactorFilters>) {
    filters.value = { ...filters.value, ...next }
    await load()
  }

  /** Per-factor IC metrics live on the detail endpoint, so hydrate them in
   *  bounded batches and let callers re-render as each one lands. */
  async function hydrateMetrics(onEach?: (name: string) => void) {
    hydrated.value = false
    const names = factors.value.map(f => f.factor)
    const queue = [...names]

    async function worker() {
      while (queue.length) {
        const name = queue.shift()
        if (!name || metrics.value[name]) continue
        try {
          const resp = (await factorsApi.detail(name)) as { ic_summary?: any }
          const s = resp.ic_summary
          metrics.value[name] = {
            ic_mean: s?.ic_mean ?? null,
            ic_ir: s?.ic_ir ?? null,
            ic_positive_ratio: s?.hit_rate ?? null,
            best_ic: s?.best_ic ?? null,
            n_libraries: s?.n_libraries ?? 0,
          }
        } catch {
          metrics.value[name] = { ic_mean: null, ic_ir: null, ic_positive_ratio: null, best_ic: null, n_libraries: 0 }
        }
        onEach?.(name)
      }
    }

    await Promise.all(Array.from({ length: Math.min(DETAIL_CONCURRENCY, queue.length || 1) }, worker))
    hydrated.value = true
  }

  async function refresh() {
    metrics.value = {}
    await load()
    await hydrateMetrics()
  }

  async function toggleStatus(name: string) {
    const f = factors.value.find(x => x.factor === name)
    if (!f) return
    const next = f.status === 'active' ? 'inactive' : 'active'
    await factorsApi.updateStatus(name, next)
    f.status = next
  }

  /** Optimistic: the select shows the new tier immediately, and rolls back if the
   *  request fails so the row never claims a tier the server didn't accept. */
  async function setTier(name: string, tier: string) {
    const f = factors.value.find(x => x.factor === name)
    if (!f || f.tier === tier) return
    const prev = f.tier
    f.tier = tier
    try {
      await factorsApi.setTier(name, tier)
    } catch (e) {
      f.tier = prev
      throw e
    }
  }

  async function remove(name: string) {
    await factorsApi.remove(name, false)
    factors.value = factors.value.filter(f => f.factor !== name)
  }

  return { factors, total, metrics, loading, hydrated, filters, activeFactors, categories, load, hydrateMetrics, refresh, setFilters, toggleStatus, setTier, remove }
})
