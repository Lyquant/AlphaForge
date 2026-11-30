import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { marketsApi } from '../services/markets'
import type { MarketCatalog, MarketSpec } from '../services/markets'

/**
 * The market catalog: asset classes, their universes and intervals.
 *
 * Pages never hardcode market names. They ask this store, which reads
 * `/api/markets/catalog`, so adding a market is a backend change only and a
 * planned market shows up disabled rather than missing.
 */
export const useMarketsStore = defineStore('markets', () => {
  const catalog = ref<MarketCatalog | null>(null)
  const loading = ref(false)
  const error = ref('')

  async function load(force = false) {
    if (catalog.value && !force) return catalog.value
    loading.value = true
    try {
      catalog.value = (await marketsApi.catalog()) as unknown as MarketCatalog
      error.value = ''
    } catch (e: any) {
      error.value = e?.response?.data?.detail || 'could not load the market catalog'
    } finally {
      loading.value = false
    }
    return catalog.value
  }

  const markets = computed<MarketSpec[]>(() => catalog.value?.markets || [])
  const defaultMarket = computed(() => catalog.value?.default_market || 'cn_a')

  function market(key: string): MarketSpec | undefined {
    return markets.value.find((m) => m.market === key)
  }

  function universesFor(key: string): { value: string; label: string; kind: string }[] {
    const spec = market(key)
    if (!spec) return [{ value: 'all', label: 'all', kind: 'all' }]
    const rows = spec.universes_detail?.length
      ? spec.universes_detail
      : spec.universes.map((u) => ({ market: key, universe: u, display_name: u, kind: 'all' }))
    return rows.map((u) => ({
      value: u.universe,
      label: u.display_name && u.display_name !== u.universe ? `${u.universe} — ${u.display_name}` : u.universe,
      kind: u.kind,
    }))
  }

  function intervalsFor(key: string): string[] {
    const spec = market(key)
    return spec?.available_intervals?.length ? spec.available_intervals : ['1d']
  }

  function defaultUniverse(key: string): string {
    return market(key)?.default_universe || 'all'
  }

  function costDefaults(key: string): Record<string, number | boolean> {
    return market(key)?.default_cost_model || {}
  }

  function isPlanned(key: string): boolean {
    return market(key)?.status === 'planned'
  }

  return {
    catalog,
    loading,
    error,
    load,
    markets,
    defaultMarket,
    market,
    universesFor,
    intervalsFor,
    defaultUniverse,
    costDefaults,
    isPlanned,
  }
})
