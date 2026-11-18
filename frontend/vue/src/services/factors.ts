import api from './client'

export const MARKETS = ['all', 'stocks', 'csi300'] as const
export type Market = (typeof MARKETS)[number]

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
  detail: (factorName: string) => api.get(`/factor/${encodeURIComponent(factorName)}`),
  register: (params: RegisterFactorParams) => api.post('/factor/', null, { params }),
  updateStatus: (factorName: string, status: string) =>
    api.patch(`/factor/status/${encodeURIComponent(factorName)}`, null, { params: { status } }),
  setTier: (factorName: string, tier: string) =>
    api.patch(`/factor/tier/${encodeURIComponent(factorName)}`, null, { params: { tier } }),
  remove: (factorName: string, hard = false) =>
    api.delete(`/factor/${encodeURIComponent(factorName)}`, { params: { hard: hard ? 'true' : 'false' } }),
  undoDelete: (factorName: string) => api.post(`/factor/${encodeURIComponent(factorName)}/undo-delete`),
  changeLog: (factorName: string, limit = 50) =>
    api.get(`/factor/${encodeURIComponent(factorName)}/change-log`, { params: { limit } }),

  submit: (factorName: string) => api.post(`/factor/${encodeURIComponent(factorName)}/submit`),
  review: (factorName: string, decision: 'approve' | 'reject', notes = '') =>
    api.post(`/factor/${encodeURIComponent(factorName)}/review`, null, { params: { decision, notes } }),

  analysis: (factorName: string, market = 'all', forwardPeriod = 1) =>
    api.get('/factor/analysis', { params: { factor_name: factorName, market, forward_period: forwardPeriod }, timeout: 120000 }),
  decayHistory: (factorName: string, market = 'all') =>
    api.get(`/factor/${encodeURIComponent(factorName)}/decay-history`, { params: { market }, timeout: 120000 }),

  computeAll: (market = 'all') => api.post('/factor/compute', null, { params: { market } }),
  computeSingle: (factorName: string, market = 'all') =>
    api.post('/factor/compute/single', null, { params: { factor_name: factorName, market } }),
  computeProgress: () => api.get('/factor/compute/progress'),
  cancelCompute: () => api.post('/factor/compute/cancel'),

  monitoring: (market = '', limit = 100) => api.get('/factor/monitoring', { params: { stock_pool: market, limit } }),
  monitoringOverview: (market = '', windows = '20,60,120') =>
    api.get('/factor/monitoring/overview', { params: { market, windows } }),
  icSeries: (factorName: string, market = '', limit = 500) =>
    api.get('/factor/monitoring/ic-series', { params: { factor_name: factorName, market, limit } }),
  monitoringHistory: (factorName: string, market = '', limit = 50) =>
    api.get('/factor/monitoring/history', { params: { factor_name: factorName, market, limit } }),
  checkMonitoring: (factorName: string, market = '') =>
    api.post('/factor/monitoring/check', null, { params: { factor_name: factorName, stock_pool: market } }),
  checkAllMonitoring: (market = '') => api.post('/factor/monitoring/check-all', null, { params: { stock_pool: market } }),
  listAlerts: (params?: { stock_pool?: string; status?: string; limit?: number }) =>
    api.get('/factor/monitoring/alerts', { params }),
  acknowledgeAlert: (factorName: string, alertType?: string) =>
    api.post('/factor/monitoring/alerts/acknowledge', null, { params: { factor_name: factorName, alert_type: alertType } }),

  favorites: (userId = 'default') => api.get('/factor/favorites', { params: { user_id: userId } }),
  addFavorite: (factorName: string, userId = 'default') =>
    api.post(`/factor/favorites/${encodeURIComponent(factorName)}`, null, { params: { user_id: userId } }),
  removeFavorite: (factorName: string, userId = 'default') =>
    api.delete(`/factor/favorites/${encodeURIComponent(factorName)}`, { params: { user_id: userId } }),
}
