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
  skip_limit_moved: boolean
}

export interface StrategyCostModel {
  commission_bps: number
  min_commission: number
  stamp_duty_bps: number
  slippage_bps: number
}

export interface StrategyBody {
  name: string
  expression: string
  description?: string
  market?: string
  universe?: string
  interval?: string
  factor_name?: string
  direction?: string
  rebalance?: string
  selection?: StrategySelection
  weighting?: string
  constraints?: StrategyConstraints
  cost_model?: StrategyCostModel
}

export interface StrategyRow {
  strategy_id: string
  strategy_name: string
  description: string
  market: string
  universe: string
  interval: string
  expression: string
  factor_name: string
  direction: string
  rebalance: string
  selection: StrategySelection
  weighting: string
  constraints: StrategyConstraints
  cost_model: StrategyCostModel
  status: string
  created_at: string | null
  updated_at: string | null
}

export const strategiesApi = {
  schema: () => api.get('/strategy/schema'),
  list: (status = '') => api.get('/strategy/', { params: { status } }),
  get: (id: string) => api.get(`/strategy/${encodeURIComponent(id)}`),
  create: (body: StrategyBody) => api.post('/strategy/', body),
  update: (id: string, body: StrategyBody) => api.put(`/strategy/${encodeURIComponent(id)}`, body),
  remove: (id: string) => api.delete(`/strategy/${encodeURIComponent(id)}`),
  preview: (id: string, body: { start_date?: string; end_date?: string; top?: number }) =>
    api.post(`/strategy/${encodeURIComponent(id)}/preview`, body, { timeout: 120000 }),
}

export interface BacktestRun {
  run_id: string
  strategy_id: string
  name: string
  market: string
  universe: string
  interval: string
  start_date: string | null
  end_date: string | null
  status: string
  metrics: Record<string, number>
  spec: Record<string, unknown>
  error: string | null
  created_at: string | null
  finished_at: string | null
}

export const backtestApi = {
  runs: (limit = 50, strategy_id = '') =>
    api.get('/backtest/runs', { params: { limit, strategy_id } }),
  run: (body: { strategy_id: string; start_date?: string; end_date?: string; initial_cash?: number }) =>
    api.post('/backtest/run', body, { timeout: 60000 }),
  jobs: (limit = 20) => api.get('/backtest/jobs', { params: { limit } }),
  cancel: () => api.post('/backtest/cancel'),
  get: (runId: string) => api.get(`/backtest/runs/${encodeURIComponent(runId)}`, { timeout: 60000 }),
}

export interface TradeAccount {
  account_id: string
  name: string
  mode: string
  broker: string
  initial_cash: number
  cash: number
  status: string
  strategy_id: string
  max_order_value: number
  max_positions: number
  created_at: string | null
}

export const tradingApi = {
  accounts: () => api.get('/trading/accounts'),
  account: (id: string) => api.get(`/trading/accounts/${encodeURIComponent(id)}`),
  createAccount: (body: {
    name: string
    initial_cash?: number
    strategy_id?: string
    max_order_value?: number
    max_positions?: number
  }) => api.post('/trading/accounts', body),
  updateAccount: (id: string, body: Record<string, unknown>) =>
    api.patch(`/trading/accounts/${encodeURIComponent(id)}`, body),
  removeAccount: (id: string) => api.delete(`/trading/accounts/${encodeURIComponent(id)}`),
  run: (id: string) => api.post(`/trading/accounts/${encodeURIComponent(id)}/run`, null, { timeout: 180000 }),
  orders: (account_id = '', limit = 200) => api.get('/trading/orders', { params: { account_id, limit } }),
  audit: (account_id = '', limit = 100) => api.get('/trading/audit', { params: { account_id, limit } }),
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
