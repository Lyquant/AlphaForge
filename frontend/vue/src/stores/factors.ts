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

export interface FactorFilters {
  q?: string
  status?: string[]
  tier?: string[]
  submission_status?: string[]
  author?: string[]
  computation_cost_hint?: string[]
  license?: string[]
  include_deleted?: boolean
  sort_by?: string
  sort_dir?: 'asc' | 'desc'
}

export interface FactorPage {
  limit?: number
  offset?: number
  sort_by?: string
  sort_dir?: 'asc' | 'desc'
  market?: string
  universe?: string
  interval?: string
}

export const useFactorStore = defineStore('factors', () => {
  const factors = ref<FactorRow[]>([])
  const total = ref(0)
  const authors = ref<string[]>([])
  const metrics = ref<Record<string, FactorMetrics>>({})
  const loading = ref(false)
  const error = ref('')
  const hydrated = ref(false)
  const filters = ref<FactorFilters>({})

  const activeFactors = computed(() => factors.value.filter(f => f.status === 'active'))
  const categories = computed(() => [...new Set(factors.value.map(f => f.category).filter(Boolean))].sort())

  /** Load one server page. IC columns are aggregated by the API for the
   *  requested market/universe, so sorting by IC is consistent across pages. */
  async function load(page: FactorPage = {}) {
    loading.value = true
    error.value = ''
    try {
      const f = filters.value
      const resp = (await factorsApi.list({
        limit: page.limit ?? 50,
        offset: page.offset ?? 0,
        sort_by: page.sort_by || f.sort_by || 'factor_name',
        sort_dir: page.sort_dir || f.sort_dir || 'asc',
        market: page.market || undefined,
        universe: page.universe || undefined,
        interval: page.interval || undefined,
        q: f.q || undefined,
        status: f.status?.length ? f.status.join(',') : undefined,
        tier: f.tier?.length ? f.tier.join(',') : undefined,
        submission_status: f.submission_status?.length ? f.submission_status.join(',') : undefined,
        author: f.author?.length ? f.author.join(',') : undefined,
        computation_cost_hint: f.computation_cost_hint?.length ? f.computation_cost_hint.join(',') : undefined,
        license: f.license?.length ? f.license.join(',') : undefined,
        include_deleted: f.include_deleted,
      })) as unknown as { factors?: FactorRow[]; total?: number; authors?: string[] }
      factors.value = resp.factors || []
      total.value = Number(resp.total || 0)
      if (resp.authors) authors.value = resp.authors
      const next: Record<string, FactorMetrics> = {}
      for (const row of factors.value) {
        if (row.ic_mean === undefined && row.ic_ir === undefined) continue
        next[row.factor] = {
          ic_mean: row.ic_mean ?? null,
          ic_ir: row.ic_ir ?? null,
          ic_positive_ratio: row.ic_positive_ratio ?? null,
          best_ic: null,
          n_libraries: 0,
        }
      }
      metrics.value = next
      hydrated.value = true
    } catch (e: any) {
      factors.value = []
      total.value = 0
      metrics.value = {}
      error.value = e?.response?.data?.detail || 'Failed to load factors'
    } finally {
      loading.value = false
    }
  }

  /** Only assigns filters; the page owns reloading so it can keep its
   *  current page size, sort and offset. */
  function setFilters(next: Partial<FactorFilters>) {
    filters.value = { ...filters.value, ...next }
  }

  async function refresh(market = '', universe = '', page: FactorPage = {}) {
    await load({ ...page, market, universe })
  }

  async function toggleStatus(name: string) {
    const f = factors.value.find(x => x.factor === name)
    if (!f) return
    const next = f.status === 'active' ? 'inactive' : 'active'
    await factorsApi.updateStatus(name, next)
    f.status = next
  }

  /** Optimistic: the select shows the new tier immediately, and rolls back if
   *  the request fails so the row never claims a tier the server didn't accept. */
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
    total.value = Math.max(0, total.value - 1)
  }

  async function restore(name: string) {
    await factorsApi.undoDelete(name)
  }

  return {
    factors,
    total,
    authors,
    metrics,
    loading,
    error,
    hydrated,
    filters,
    activeFactors,
    categories,
    load,
    refresh,
    setFilters,
    toggleStatus,
    setTier,
    remove,
    restore,
  }
})
