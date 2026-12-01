import api from './client'

export interface StrategySelection {
  mode: 'top_n' | 'quantile'
  top_n: number
  quantile: number
}

export interface StrategyConstraints {
  max_weight: number
  max_holdings: number
  min_amount: number
  max_sector_weight: number
  skip_limit_moved: boolean
  allow_short?: boolean
  max_gross_exposure?: number
  max_short_exposure?: number
}

export interface StrategyCostModel {
  commission_bps: number
  min_commission: number
  stamp_duty_bps: number
  slippage_bps: number
  borrow_bps?: number
  financing_bps?: number
  stamp_duty_both_sides?: boolean
}

export interface StrategyBody {
  name: string
  expression: string
  description?: string
  market: string
  universe: string
  interval: string
  benchmark?: string
  factor_name?: string
  direction?: string
  rebalance?: string
  selection?: StrategySelection
  weighting?: string
  constraints?: StrategyConstraints
  cost_model?: StrategyCostModel
  engine: 'expression' | 'code' | 'pool'
  code: string
  params: Record<string, unknown>
  factor_pool_id?: string
  factor_pool_version?: number
}

export interface StrategyManifest {
  apiVersion: number
  engine: string
  universe: string[]
  benchmark: string
  frequency: string
  fields: string[]
  warmup: number
  metadata: Record<string, unknown>
  schedules: Array<Record<string, unknown>>
  entrypoints: { initialize?: boolean; handle_data?: boolean }
  indicators?: Array<{ key: string; params?: Record<string, number> }>
  factors?: string[]
  pools?: Array<{ id: string; version?: number }>
  codeHash: string
  warnings?: string[]
}

export interface StrategyRow {
  factor_pool_id?: string
  factor_pool_version?: number
  strategy_id: string
  strategy_name: string
  description: string
  market: string
  universe: string
  interval: string
  benchmark: string
  expression: string
  factor_name: string
  direction: string
  rebalance: string
  selection: StrategySelection
  weighting: string
  constraints: StrategyConstraints
  cost_model: StrategyCostModel
  engine: 'expression' | 'code' | 'pool'
  code?: string
  code_hash: string
  manifest: StrategyManifest | Record<string, never>
  params: Record<string, unknown>
  status: string
  origin?: string
  actor?: string
  created_at: string | null
  updated_at: string | null
}

export interface AgentActivityRow {
  kind: 'job' | 'run' | 'strategy'
  ts: string
  strategy_id: string
  strategy_name: string | null
  run_id: string
  version: number
  status: string
  progress: number
  total_return: number | null
}

export interface ValidateResult {
  valid: boolean
  manifest: StrategyManifest | null
  errors: Array<{ line: number; column: number; message: string; kind: string }>
  warnings: string[]
  code_hash: string
}

export interface StrategyInstance {
  instance_id: string
  source_id: string
  source_version: number
  name: string
  market: string
  universe: string
  interval: string
  execution_mode: string
  status: 'running' | 'paused' | 'stopped'
  account_id: string
  params: Record<string, unknown>
  config: Record<string, unknown>
  last_run_at: string | null
  next_run_at: string | null
  created_at: string | null
  updated_at: string | null
}

export const strategiesApi = {
  schema: () => api.get('/strategy/schema'),
  list: (params: Record<string, any> = {}) =>
    api.get('/strategy/', { params: { limit: 500, ...params } }),
  agentActivity: (params: { strategy_id?: string; limit?: number } = {}) =>
    api.get('/strategy/agent-activity', { params }),
  get: (id: string) => api.get(`/strategy/${encodeURIComponent(id)}`),
  create: (body: StrategyBody) => api.post('/strategy/', body),
  blank: (
    body: {
      name?: string
      market?: string
      universe?: string
      interval?: string
      benchmark?: string
    } = {},
  ) => api.post('/strategy/blank', body),
  update: (id: string, body: StrategyBody) => api.put(`/strategy/${encodeURIComponent(id)}`, body),
  remove: (id: string) => api.delete(`/strategy/${encodeURIComponent(id)}`),
  validateExpression: (expression: string) =>
    api.post('/strategy/validate-expression', { expression }),
  validate: (body: { code: string; market?: string; interval?: string; params?: Record<string, unknown> }) =>
    api.post('/strategy/validate', body, { timeout: 60000 }),
  templates: () => api.get('/strategy/templates'),
  contract: () => api.get('/strategy/contract'),
  versions: (id: string, limit = 50) =>
    api.get(`/strategy/${encodeURIComponent(id)}/versions`, { params: { limit } }),
  version: (id: string, version: number) =>
    api.get(`/strategy/${encodeURIComponent(id)}/versions/${version}`),
  restoreVersion: (id: string, version: number) =>
    api.post(`/strategy/${encodeURIComponent(id)}/versions/${version}/restore`),
  logs: (id: string, scope = '', limit = 100) =>
    api.get(`/strategy/${encodeURIComponent(id)}/logs`, { params: { scope, limit } }),
  notifications: (unreadOnly = false, limit = 100) =>
    api.get('/strategy/notifications', { params: { unread_only: unreadOnly, limit } }),
  markRead: (id: number) => api.post(`/strategy/notifications/${id}/read`),
  markAllRead: (account_id = '') =>
    api.post('/strategy/notifications/read-all', null, { params: { account_id } }),
  instances: (sourceId = '', params: Record<string, unknown> = {}) =>
    api.get('/strategy/instances', { params: { source_id: sourceId, ...params } }),
  createInstance: (sourceId: string, body: Record<string, unknown>) =>
    api.post(`/strategy/${encodeURIComponent(sourceId)}/instances`, body),
  updateInstance: (id: string, body: Record<string, unknown>) =>
    api.patch(`/strategy/instances/${encodeURIComponent(id)}`, body),
  deleteInstance: (id: string) =>
    api.delete(`/strategy/instances/${encodeURIComponent(id)}`),
  startInstance: (id: string) =>
    api.post(`/strategy/instances/${encodeURIComponent(id)}/start`),
  pauseInstance: (id: string) =>
    api.post(`/strategy/instances/${encodeURIComponent(id)}/pause`),
  stopInstance: (id: string) =>
    api.post(`/strategy/instances/${encodeURIComponent(id)}/stop`),
  preview: (id: string, body: { start_date?: string; end_date?: string; top?: number }) =>
    api.post(`/strategy/${encodeURIComponent(id)}/preview`, body, { timeout: 120000 }),
}
export const strategyScriptsApi = {
  list: () => api.get('/strategy/scripts', { timeout: 30000 }),
  get: (key: string) => api.get(`/strategy/scripts/${encodeURIComponent(key)}`, { timeout: 30000 }),
  create: (body: { key: string; source: string; name?: string; author?: string; note?: string }) =>
    api.post('/strategy/scripts', body, { timeout: 60000 }),
  update: (key: string, body: { source: string; note?: string; author?: string }) =>
    api.put(`/strategy/scripts/${encodeURIComponent(key)}`, body, { timeout: 60000 }),
  remove: (key: string) =>
    api.delete(`/strategy/scripts/${encodeURIComponent(key)}`, { timeout: 30000 }),
  validate: (key: string) =>
    api.post(`/strategy/scripts/${encodeURIComponent(key)}/validate`, {}, { timeout: 60000 }),
  activate: (key: string) =>
    api.post(`/strategy/scripts/${encodeURIComponent(key)}/activate`, {}, { timeout: 30000 }),
  disable: (key: string) =>
    api.post(`/strategy/scripts/${encodeURIComponent(key)}/disable`, {}, { timeout: 30000 }),
  versions: (key: string) =>
    api.get(`/strategy/scripts/${encodeURIComponent(key)}/versions`, { timeout: 30000 }),
  rollback: (key: string, version: number) =>
    api.post(
      `/strategy/scripts/${encodeURIComponent(key)}/rollback/${version}`,
      {},
      { timeout: 30000 },
    ),
  backtest: (
    key: string,
    body: { start?: string; end?: string; initial_cash?: number; params?: Record<string, unknown> },
  ) =>
    api.post(`/strategy/scripts/${encodeURIComponent(key)}/backtest`, body, { timeout: 240000 }),
}
