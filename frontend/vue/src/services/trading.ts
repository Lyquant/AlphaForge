import api from './client'

export interface TradeAccount {
  account_id: string
  name: string
  mode: string
  environment: string
  broker: string
  broker_id: string
  connection_id: string
  connection_name: string
  connection_status: string
  ledger_source: string
  executable: boolean
  quote_feed_id: string
  market: string
  instance_id: string
  initial_cash: number
  cash: number
  status: string
  strategy_id: string
  max_order_value: number
  max_positions: number
  created_at: string | null
}

export interface OrderWaiting {
  next_bar_date: string | null
  expires_on: string | null
  limit_price: number | null
  stop_price?: number | null
  order_type: string
}

export interface TradeOrder {
  order_id: string
  account_id: string
  symbol: string
  side: string
  shares: number
  filled_quantity: number | null
  avg_fill_price: number | null
  filled_price: number | null
  price: number | null
  limit_price: number | null
  stop_price?: number | null
  order_type: string
  status: string
  trade_date: string
  cost: number | null
  reason: string
  waiting?: OrderWaiting
  created_at: string | null
}

export interface PlanCounts {
  order_count?: number
  done_count?: number
  filled_count?: number
  skipped_count?: number
  submitted_count?: number
  notified_count?: number
}

export interface RebalancePlan extends PlanCounts {
  plan_id: string
  account_id: string
  strategy_id: string
  instance_id: string
  status: string
  execution_mode: string
  trade_date: string
  note: string
  orders: Record<string, unknown>[]
  order_rows?: Record<string, unknown>[]
  created_at: string | null
  updated_at: string | null
}

export const tradingApi = {
  overview: () => api.get('/trading/overview'),
  fleet: (mode = '') => api.get('/trading/fleet', { params: { mode } }),
  accounts: () => api.get('/trading/accounts'),
  account: (id: string) => api.get(`/trading/accounts/${encodeURIComponent(id)}`),
  createAccount: (body: {
    name: string
    market?: string
    initial_cash?: number
    strategy_id?: string
    instance_id?: string
    connection_id?: string
    quote_feed_id?: string
    max_order_value?: number
    max_positions?: number
  }) => api.post('/trading/accounts', body),
  updateAccount: (id: string, body: Record<string, unknown>) =>
    api.patch(`/trading/accounts/${encodeURIComponent(id)}`, body),
  removeAccount: (id: string) => api.delete(`/trading/accounts/${encodeURIComponent(id)}`),
  reconcile: (id: string, apply = true) =>
    api.post(`/trading/accounts/${encodeURIComponent(id)}/reconcile`, null, { params: { apply } }),
  syncFills: (id: string) =>
    api.post(`/trading/accounts/${encodeURIComponent(id)}/sync`, null),
  adjustCash: (id: string, amount: number, note = '') =>
    api.post(`/trading/accounts/${encodeURIComponent(id)}/cash`, { amount, note }),
  statement: (id: string) =>
    api.get(`/trading/accounts/${encodeURIComponent(id)}/statement.csv`, {
      responseType: 'blob',
    }),
  run: (id: string) => api.post(`/trading/accounts/${encodeURIComponent(id)}/run`, null, { timeout: 180000 }),
  equity: (id: string) => api.get(`/trading/accounts/${encodeURIComponent(id)}/equity`),
  plans: (account_id = '', instance_id = '') =>
    api.get('/trading/plans', { params: { account_id, instance_id } }),
  plan: (id: string) => api.get(`/trading/plans/${encodeURIComponent(id)}`),
  createPlan: (body: { account_id: string; execution_mode?: string; note?: string }) =>
    api.post('/trading/plans', body, { timeout: 120000 }),
  approvePlan: (id: string) => api.post(`/trading/plans/${encodeURIComponent(id)}/approve`),
  executePlan: (id: string) => api.post(`/trading/plans/${encodeURIComponent(id)}/execute`, null, { timeout: 180000 }),
  cancelPlan: (id: string) => api.post(`/trading/plans/${encodeURIComponent(id)}/cancel`),
  portfolioPlans: () => api.get('/trading/portfolio-plans'),
  createPortfolioPlan: (body: {
    name: string
    account_ids: string[]
    execution_mode?: string
    note?: string
  }) => api.post('/trading/portfolio-plans', body, { timeout: 180000 }),
  approvePortfolioPlan: (id: string) =>
    api.post(`/trading/portfolio-plans/${encodeURIComponent(id)}/approve`),
  executePortfolioPlan: (id: string) =>
    api.post(`/trading/portfolio-plans/${encodeURIComponent(id)}/execute`, null, { timeout: 180000 }),
  cancelPortfolioPlan: (id: string) =>
    api.post(`/trading/portfolio-plans/${encodeURIComponent(id)}/cancel`),
  reservations: (account_id = '') => api.get('/trading/reservations', { params: { account_id } }),
  upsertReservation: (body: { account_id: string; symbol: string; quantity: number; note?: string }) =>
    api.post('/trading/reservations', body),
  removeReservation: (id: string) => api.delete(`/trading/reservations/${encodeURIComponent(id)}`),
  orders: (account_id = '', limit = 200, instance_id = '') =>
    api.get('/trading/orders', { params: { account_id, limit, instance_id } }),
  cancelOrder: (orderId: string) =>
    api.post(`/trading/orders/${encodeURIComponent(orderId)}/cancel`),
  fills: (orderId: string) =>
    api.get(`/trading/orders/${encodeURIComponent(orderId)}/fills`),
  orderDetail: (orderId: string) =>
    api.get(`/trading/orders/${encodeURIComponent(orderId)}`),
  strategyPositions: (instanceId: string) =>
    api.get(`/trading/instances/${encodeURIComponent(instanceId)}/positions`),
  matchAccount: (id: string) =>
    api.post(`/trading/accounts/${encodeURIComponent(id)}/match`, null, { timeout: 180000 }),
  matchAll: () => api.post('/trading/match', null, { timeout: 180000 }),
  submitOrder: (id: string, body: Record<string, unknown>) =>
    api.post(`/trading/accounts/${encodeURIComponent(id)}/orders`, body),
  planInstance: (id: string, mode = 'paper_pending') =>
    api.post(`/trading/instances/${encodeURIComponent(id)}/plan`, { mode }, { timeout: 180000 }),
  runtimeTick: () => api.post('/trading/tick', null, { timeout: 180000 }),
  audit: (account_id = '', limit = 100, instance_id = '') =>
    api.get('/trading/audit', { params: { account_id, limit, instance_id } }),
}
