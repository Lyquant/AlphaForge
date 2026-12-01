import api from './client'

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
  batch_id?: string
  source_version?: number
  origin?: string
  actor?: string
  spec: Record<string, unknown>
  error: string | null
  created_at: string | null
  finished_at: string | null
}

export const backtestApi = {
  runs: (
    limit = 50,
    strategy_id = '',
    offset = 0,
    q = '',
    from_date = '',
    to_date = '',
    batch_id = '',
    status = '',
    source_version: number | null = null,
  ) =>
    api.get('/backtest/runs', {
      params: {
        limit,
        offset,
        strategy_id,
        q,
        from_date,
        to_date,
        batch_id,
        source_version,
        status,
      },
    }),
  run: (body: { strategy_id?: string; instance_id?: string; start_date?: string; end_date?: string; initial_cash?: number; name?: string }) =>
    api.post('/backtest/run', body, { timeout: 60000 }),
  batch: (body: {
    strategy_id?: string
    instance_id?: string
    start_date?: string
    end_date?: string
    initial_cash?: number
    name?: string
    grid: Record<string, unknown[]>
    max_runs?: number
  }) => api.post('/backtest/batch', body, { timeout: 60000 }),
  batches: (limit = 50, offset = 0) =>
    api.get('/backtest/batches', { params: { limit, offset } }),
  batchDetail: (id: string) => api.get(`/backtest/batches/${encodeURIComponent(id)}`),
  cancelBatch: (id: string) => api.post(`/backtest/batches/${encodeURIComponent(id)}/cancel`),
  jobs: (limit = 20, strategy_id = '') =>
    api.get('/backtest/jobs', { params: { limit, strategy_id } }),
  cancel: (jobId = '') => api.post('/backtest/cancel', jobId ? { job_id: jobId } : null),
  get: (
    runId: string,
    points = 0,
    tradeLimit = 5000,
    tradeOffset = 0,
    includeEquity = true,
  ) =>
    api.get(`/backtest/runs/${encodeURIComponent(runId)}`, {
      params: {
        points,
        trade_limit: tradeLimit,
        trade_offset: tradeOffset,
        include_equity: includeEquity,
      },
      timeout: 60000,
    }),
  overlay: (runId: string, symbol: string, points = 800) =>
    api.get(`/backtest/runs/${encodeURIComponent(runId)}/overlay`, {
      params: { symbol, points },
      timeout: 30000,
    }),
  deploy: async (
    runId: string,
    body: { name?: string; account_id?: string; status?: string } = {},
  ) => {
    const detail: any = await api.get(`/backtest/runs/${encodeURIComponent(runId)}`, {
      params: { include_equity: false, include_trades: false },
    })
    const run = detail?.run || detail || {}
    const strategyId = String(run.strategy_id || '')
    if (!strategyId) throw new Error('this run has no strategy to deploy')
    return api.post(`/strategy/${encodeURIComponent(strategyId)}/instances`, {
      name: body.name || run.name || runId,
      market: run.market || 'cn_a',
      universe: run.universe || 'stocks',
      interval: run.interval || '1d',
      execution_mode: 'paper',
      account_id: body.account_id || '',
      source_version: run.source_version ?? null,
      status: body.status || 'stopped',
    })
  },
}
