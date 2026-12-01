import api from './client'

/** Adoption tiers, in the order they should be shown. Mirrors `TIERS` in core/db.py. */
export const TIERS = [
  { value: 'inventory', label: 'Inventory' },
  { value: 'candidate', label: 'Candidate' },
  { value: 'live', label: 'Live' },
] as const

export const PROCESSORS = [
  'cs_zscore',
  'cs_zscore_robust',
  'cs_rank',
  'zscore',
  'robust_zscore',
  'minmax',
  'fillna',
  'cs_fillna',
  'dropna',
  'process_inf',
  'tanh',
] as const

export interface RegisterFactorParams {
  factor_name: string
  expression: string
  category?: string
  description?: string
  processors?: string
  expected_direction?: string
  forward_period?: number
  theoretical_basis?: string
  reference?: string
  tags?: string
  rebalance_frequency?: string
  computation_cost_hint?: string
  license?: string
}

export const factorsApi = {
  list: (
    params: {
      limit?: number
      offset?: number
      factor_type?: string
      status?: string
      tier?: string
      submission_status?: string
      author?: string
      computation_cost_hint?: string
      license?: string
      q?: string
      batch_id?: string
      source?: string
      market?: string
      universe?: string
      interval?: string
      sort_by?: string
      sort_dir?: string
      include_deleted?: boolean
    } = {},
  ) => {
    const { include_deleted, ...rest } = params
    const cleaned: Record<string, string | number | boolean> = Object.fromEntries(
      Object.entries(rest).filter(([_, v]) => v !== undefined && v !== '' && !(Array.isArray(v) && v.length === 0)),
    )
    if (include_deleted) cleaned.include_deleted = true
    return api.get('/factor/', { params: cleaned })
  },
  detail: (factorName: string, params: { market?: string; universe?: string; interval?: string } = {}) =>
    api.get(`/factor/${encodeURIComponent(factorName)}`, { params }),
  series: (
    factorName: string,
    opts: {
      market: string
      symbol: string
      universe?: string
      interval?: string
      range?: string
      points?: number
    },
  ) =>
    api.get(`/factor/${encodeURIComponent(factorName)}/series`, {
      params: {
        market: opts.market,
        symbol: opts.symbol,
        universe: opts.universe || undefined,
        interval: opts.interval || '1d',
        range: opts.range || undefined,
      },
      timeout: 120000,
    }),
  miningRuns: (params: { market?: string; universe?: string; interval?: string; limit?: number; offset?: number } = {}) =>
    api.get('/factor/mining/runs', { params }),
  screen: (body: {
    market: string
    universe: string
    interval: string
    expression?: string
    factor_name?: string
    direction?: string
    top_n?: number
    min_amount?: number
  }) => api.post('/factor/screen', body, { timeout: 120000 }),
  // One call for the list page's IC columns; the detail endpoint is per factor.
  metricsSummary: (market = '', universe = '', interval = '1d') =>
    api.get('/factor/metrics/summary', { params: { market, universe, interval } }),
  register: (params: RegisterFactorParams) => api.post('/factor/', null, { params }),
  updateStatus: (factorName: string, status: string) =>
    api.patch(`/factor/status/${encodeURIComponent(factorName)}`, null, { params: { status } }),
  updateExpression: (factorName: string, expression: string) =>
    api.patch(`/factor/${encodeURIComponent(factorName)}/expression`, { expression }),
  setTier: (factorName: string, tier: string) =>
    api.patch(`/factor/tier/${encodeURIComponent(factorName)}`, null, { params: { tier } }),
  remove: (factorName: string, hard = false) =>
    api.delete(`/factor/${encodeURIComponent(factorName)}`, { params: { hard: hard ? 'true' : 'false' } }),
  undoDelete: (factorName: string) => api.post(`/factor/${encodeURIComponent(factorName)}/undo-delete`),
  changeLog: (factorName: string, limit = 50) =>
    api.get(`/factor/${encodeURIComponent(factorName)}/change-log`, { params: { limit } }),
  versions: (factorName: string) =>
    api.get(`/factor/${encodeURIComponent(factorName)}/versions`),
  restoreVersion: (factorName: string, version: number) =>
    api.post(`/factor/${encodeURIComponent(factorName)}/versions/${version}/restore`),

  submit: (factorName: string) => api.post(`/factor/${encodeURIComponent(factorName)}/submit`),
  review: (factorName: string, decision: 'approve' | 'reject', notes = '') =>
    api.post(`/factor/${encodeURIComponent(factorName)}/review`, null, { params: { decision, notes } }),

  analysis: (
    factorName: string,
    market: string,
    universe: string,
    interval = '1d',
    forwardPeriod = 1,
    neutralize = 'none',
  ) =>
    api.get('/factor/analysis', {
      params: {
        factor_name: factorName,
        market,
        universe,
        interval,
        forward_period: forwardPeriod,
        neutralize,
      },
      timeout: 120000,
    }),
  decayHistory: (factorName: string, market: string, universe: string, interval = '1d', neutralize = 'none') =>
    api.get(`/factor/${encodeURIComponent(factorName)}/decay-history`, {
      params: { market, universe, interval, neutralize },
      timeout: 120000,
    }),
  compare: (body: {
    factor_names: string[]
    market: string
    universe: string
    interval: string
    start_date?: string
    end_date?: string
  }) => api.post('/factor/compare', body, { timeout: 120000 }),
  orthogonalize: (body: {
    factor_names: string[]
    market: string
    universe: string
    interval: string
    method?: 'sequential' | 'symmetric'
    forward_period?: number
    start_date?: string
    end_date?: string
  }) => api.post('/factor/orthogonalize', body, { timeout: 120000 }),
  correlation: (params: {
    factors: string
    market?: string
    universe?: string
    interval?: string
    method?: 'ic' | 'value'
    start_date?: string
    end_date?: string
  }) => api.get('/factor/correlation', { params, timeout: 120000 }),
  significance: (params: {
    market?: string
    universe?: string
    interval?: string
    batch_id?: string
    alpha?: number
    limit?: number
    offset?: number
  }) => api.get('/factor/significance', { params }),

  computeAll: (market: string, universe: string, interval = '1d') =>
    api.post('/factor/compute', null, { params: { market, universe, interval } }),
  computeSingle: (factorName: string, market: string, universe: string, interval = '1d') =>
    api.post('/factor/compute/single', null, {
      params: { factor_name: factorName, market, universe, interval },
    }),
  computeProgress: () => api.get('/factor/compute/progress'),
  cancelCompute: () => api.post('/factor/compute/cancel'),

  monitoring: (market = '', universe = '', interval = '1d', limit = 100) =>
    api.get('/factor/monitoring', { params: { market, universe, interval, limit } }),
  monitoringOverview: (market = '', universe = '', interval = '1d', windows = '20,60,120') =>
    api.get('/factor/monitoring/overview', { params: { market, universe, interval, windows } }),
  icSeries: (factorName: string, market = '', universe = '', interval = '1d', limit = 500) =>
    api.get('/factor/monitoring/ic-series', {
      params: { factor_name: factorName, market, universe, interval, limit },
    }),
  monitoringHistory: (factorName: string, market = '', universe = '', interval = '1d', limit = 50) =>
    api.get('/factor/monitoring/history', {
      params: { factor_name: factorName, market, universe, interval, limit },
    }),
  checkMonitoring: (factorName: string, market = '', universe = '', interval = '1d') =>
    api.post('/factor/monitoring/check', null, {
      params: { factor_name: factorName, market, universe, interval },
    }),
  checkAllMonitoring: (market = '', universe = '', interval = '1d') =>
    api.post('/factor/monitoring/check-all', null, { params: { market, universe, interval } }),
  listAlerts: (params?: { market?: string; universe?: string; interval?: string; status?: string; limit?: number }) =>
    api.get('/factor/monitoring/alerts', { params }),
  acknowledgeAlert: (factorName: string, alertType?: string, interval?: string) =>
    api.post('/factor/monitoring/alerts/acknowledge', null, {
      params: { factor_name: factorName, alert_type: alertType, interval },
    }),

  favorites: (userId = 'default') => api.get('/factor/favorites', { params: { user_id: userId } }),
  addFavorite: (factorName: string, userId = 'default') =>
    api.post(`/factor/favorites/${encodeURIComponent(factorName)}`, null, { params: { user_id: userId } }),
  removeFavorite: (factorName: string, userId = 'default') =>
    api.delete(`/factor/favorites/${encodeURIComponent(factorName)}`, { params: { user_id: userId } }),
}
