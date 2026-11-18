import api from './client'

export interface MarketCoverage {
  market: string
  interval: string
  source: string
  rows: number
  symbols: number
  first_date: string | null
  last_date: string | null
}

export interface UniverseRef {
  market: string
  universe: string
  display_name: string
  kind: string
}

export interface MarketSpec {
  market: string
  label: string
  asset_class: string
  currency: string
  timezone: string
  status: 'live' | 'ingestible' | 'planned'
  data_source: string
  exchanges: { exchange_id: string; name: string }[]
  market_types: string[]
  intervals: string[]
  available_intervals: string[]
  fields: string[]
  symbol_example: string
  instrument_id_format: string
  lot_size: number
  fractional: boolean
  price_limits: boolean
  t_plus_one: boolean
  bars_per_year: number
  universes: string[]
  default_universe: string
  default_cost_model: Record<string, number>
  providers: string[]
  note: string
  instruments: number
  coverage: MarketCoverage[]
  universes_detail: UniverseRef[]
}

export interface MarketCatalog {
  markets: MarketSpec[]
  intervals: string[]
  market_types: string[]
  default_market: string
}

export interface MarketInstrument {
  market: string
  symbol: string
  name: string
  industry?: string
  exchange_id?: string
  currency?: string
}

export const marketsApi = {
  catalog: () => api.get('/markets/catalog', { timeout: 60000 }),
  instruments: (market: string, q = '', limit = 30) =>
    api.get(`/markets/${encodeURIComponent(market)}/instruments`, { params: { q, limit } }),
  coverage: (market: string, interval = '1d') =>
    api.get(`/markets/${encodeURIComponent(market)}/coverage`, { params: { interval } }),
}
