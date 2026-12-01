import api from './client'

export type PoolWeighting = 'equal' | 'manual' | 'ic' | 'icir'
export type PoolNormalization = 'cs_zscore' | 'cs_rank' | 'minmax'
export type PoolTransform = 'none' | 'orthogonalize_sequential' | 'orthogonalize_symmetric'
export type PoolDirection = 'higher_is_long' | 'lower_is_long'

export interface PoolMember {
  factor_name: string
  weight: number
  direction: PoolDirection
  expression?: string
  processors?: string[]
}

export interface FactorPool {
  pool_id: string
  name: string
  description: string
  market: string
  universe: string
  interval: string
  weighting: PoolWeighting
  normalization: PoolNormalization
  transform?: PoolTransform
  current_version: number
  member_count?: number
  enabled_count?: number
  member_ic_mean?: number | null
  member_ic_ir?: number | null
  member_ic_positive_ratio?: number | null
  member_ic_days?: number | null
  members?: PoolMember[]
  versions?: { version: number; note: string; created_at: string }[]
  created_at?: string
  updated_at?: string
}

export interface PoolEvaluation {
  metrics: Record<string, number>
  components: Array<{
    factor_name: string
    weight: number
    direction: string
    ic_mean: number | null
    ic_ir: number | null
    ic_positive_ratio: number | null
    n_dates: number | null
  }>
  coverage: number
  series: Array<{ date: string; ic: number | null; rank_ic: number | null }>
  forward_period: number
}

export interface PoolOptimization {
  pool_id: string
  version: number | null
  method: 'max_icir' | 'risk_parity'
  sample_dates: number
  applied: boolean
  members: Array<{
    factor_name: string
    direction: string
    weight: number
  }>
  pool?: FactorPool
}

export const factorPoolsApi = {
  list: () => api.get('/factor/pools'),
  get: (id: string, version = 0) =>
    api.get(`/factor/pools/${encodeURIComponent(id)}`, {
      params: version ? { version } : {},
    }),
  create: (body: Record<string, unknown>) => api.post('/factor/pools', body),
  update: (id: string, body: Record<string, unknown>) =>
    api.put(`/factor/pools/${encodeURIComponent(id)}`, body),
  remove: (id: string) => api.delete(`/factor/pools/${encodeURIComponent(id)}`),
  versions: (id: string) =>
    api.get(`/factor/pools/${encodeURIComponent(id)}/versions`),
  restore: (id: string, version: number) =>
    api.post(`/factor/pools/${encodeURIComponent(id)}/restore/${version}`),
  evaluate: (id: string, body: Record<string, unknown> = {}) =>
    api.post(`/factor/pools/${encodeURIComponent(id)}/evaluate`, body, {
      timeout: 60000,
    }),
  optimize: (id: string, body: Record<string, unknown> = {}) =>
    api.post(`/factor/pools/${encodeURIComponent(id)}/optimize`, body, {
      timeout: 120000,
    }),
}
