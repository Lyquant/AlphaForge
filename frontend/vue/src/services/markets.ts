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
  /** Present on catalog rows that name their members (e.g. one-symbol pools). */
  definition?: { symbols?: string[]; [key: string]: unknown }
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
  default_cost_model: Record<string, number | boolean>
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

export interface QuoteFeed {
  feed_id: string
  name: string
  market: string
  provider: string
  interval: string
  endpoint: string
  credential_env: string
  enabled: boolean
  status: string
  last_error: string
  last_quote_at: string | null
  created_at: string
  updated_at: string
}

export interface Quote {
  symbol: string
  name: string
  price: number | null
  open: number | null
  high: number | null
  low: number | null
  prev_close: number | null
  change: number | null
  change_pct: number | null
  volume: number | null
  amount: number | null
  as_of: number | null
  source: string
}

export const marketsApi = {
  catalog: () => api.get('/markets/catalog', { timeout: 60000 }),
  instruments: (market: string, q = '', limit = 30) =>
    api.get(`/markets/${encodeURIComponent(market)}/instruments`, { params: { q, limit } }),
  coverage: (market: string, interval = '1d') =>
    api.get(`/markets/${encodeURIComponent(market)}/coverage`, { params: { interval } }),
  quality: (market: string, universe = 'all', interval = '1d', days = 60) =>
    api.get(`/markets/${encodeURIComponent(market)}/quality`, {
      params: { universe, interval, days },
    }),
  instrumentQuality: (market: string, symbol: string, interval = '1d', days = 120) =>
    api.get(`/markets/${encodeURIComponent(market)}/instruments/${encodeURIComponent(symbol)}/quality`, {
      params: { interval, days },
    }),
  historyStatus: (market: string, symbol: string, interval = '1d') =>
    api.get(`/markets/${encodeURIComponent(market)}/history`, {
      params: { symbol, interval },
    }),
  syncHistory: (
    market: string,
    symbol: string,
    start?: string,
    end?: string,
    interval = '1d',
    force = false,
  ) =>
    api.post(`/markets/${encodeURIComponent(market)}/history`, null, {
      params: { symbol, start, end, interval, force },
      timeout: 15000,
    }),
  watchlist: (market = '') => api.get('/markets/watchlist', { params: { market } }),
  addWatchlist: (body: { market: string; symbol: string; name?: string; note?: string }) =>
    api.post('/markets/watchlist', body),
  removeWatchlist: (id: number) => api.delete(`/markets/watchlist/${id}`),
  feeds: (market = '') => api.get('/markets/feeds', { params: { market } }),
  createFeed: (body: {
    name: string
    market: string
    provider?: string
    interval?: string
    endpoint?: string
    credential_env?: string
    enabled?: boolean
  }) => api.post('/markets/feeds', body),
  updateFeed: (id: string, body: Record<string, unknown>) =>
    api.patch(`/markets/feeds/${encodeURIComponent(id)}`, body),
  deleteFeed: (id: string) => api.delete(`/markets/feeds/${encodeURIComponent(id)}`),
  checkFeed: (id: string) => api.post(`/markets/feeds/${encodeURIComponent(id)}/check`, null, { timeout: 30000 }),
  quote: (market: string, symbols: string[]) =>
    api.get('/markets/quote', { params: { market, symbols: symbols.join(',') }, timeout: 20000 }),
  rules: (market: string, q = '', limit = 200, offset = 0) =>
    api.get(`/markets/${encodeURIComponent(market)}/rules`, { params: { q, limit, offset } }),
  instrumentRules: (market: string, symbol: string) =>
    api.get(`/markets/${encodeURIComponent(market)}/instrument-rules`, { params: { symbol } }),
  saveInstrumentRules: (market: string, symbol: string, body: Record<string, unknown>) =>
    api.put(`/markets/${encodeURIComponent(market)}/instrument-rules`, body, {
      params: { symbol },
    }),
  deleteInstrumentRules: (market: string, symbol: string) =>
    api.delete(`/markets/${encodeURIComponent(market)}/instrument-rules`, {
      params: { symbol },
    }),
  series: (
    market: string,
    symbol: string,
    interval = '1d',
    opts: { range?: string; start?: string; end?: string; points?: number } = {},
  ) =>
    api.get(`/markets/${encodeURIComponent(market)}/series`, {
      params: { symbol, interval, ...opts },
      timeout: 60000,
    }),
}
