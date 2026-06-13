import api from './client'

export const factorsApi = {
  list: (limit?: number) => api.get('/factor/', { params: { limit: limit ?? 200 } }),
  detail: (factorName: string) => api.get(`/factor/${encodeURIComponent(factorName)}`),
  changeLog: (factorName: string, limit?: number) => api.get(`/factor/${encodeURIComponent(factorName)}/change-log`, { params: { limit } }),
  listDeleted: () => api.get('/factor/', { params: { limit: 200, include_deleted: true } }),
  undoDelete: (factorName: string) => api.post(`/factor/${encodeURIComponent(factorName)}/undo-delete`),
  analysis: (factorName: string, stockPool?: string, libraryId?: string, startDate?: string, endDate?: string, forwardPeriod?: number, neutralization?: string) =>
    api.get('/factor/analysis', { params: { factor_name: factorName, stock_pool: stockPool, library_id: libraryId, start_date: startDate, end_date: endDate, forward_period: forwardPeriod, neutralization: neutralization } }),
  decayHistory: (factorName: string, stockPool?: string) =>
    api.get(`/factor/${encodeURIComponent(factorName)}/decay-history`, { params: { stock_pool: stockPool } }),
  computeAll: (stockPool?: string, priority?: number) =>
    api.post('/factor/compute', null, { params: { stock_pool: stockPool, priority: priority ?? 0 } }),
  computeProgress: () => api.get('/factor/compute/progress'),
  updateStatus: (factorName: string, status: string) =>
    api.patch(`/factor/status/${encodeURIComponent(factorName)}`, null, { params: { status } }),
  delete: (factorName: string, hard?: boolean) =>
    api.delete(`/factor/${encodeURIComponent(factorName)}`, { params: { hard: hard ? 'true' : 'false' } }),
  cancelCompute: () =>
    api.post('/factor/compute/cancel'),

  // Stock Pools
  listStockPools: () => api.get('/factor/stock-pools'),

  // Factors with IC
  listFactorsWithIC: (stockPool?: string) =>
    api.get('/factor/factors-with-ic', { params: { stock_pool: stockPool } }),

  // Factors by type
  listFactorsByType: (factorType: string, stockPool?: string) =>
    api.get('/factor/factors-with-ic', { params: { stock_pool: stockPool, factor_type: factorType } }),

  // Portfolio
  buildPortfolio: (data: { factors: string[]; stock_pool?: string; method?: string; top_n?: number; initial_capital?: number; start_date?: string; end_date?: string; orthogonalize?: boolean; industry_neutral?: boolean; winsorize?: boolean; winsorize_pct?: number; rebalance_freq?: string }) =>
    api.post('/factor/portfolio', data),

  // Portfolio Walk-Forward
  portfolioWalkForward: (data: { factors: string[]; stock_pool?: string; method?: string; top_n?: number; scheme?: string; train_months?: number; test_months?: number; embargo_days?: number }) =>
    api.post('/factor/portfolio/walk-forward', data),

  // Custom Factor
  evaluateCustomFactor: (data: { expression: string; factor_name: string; symbols?: string[]; start_date?: string; end_date?: string }) =>
    api.post('/factor/custom/evaluate', data),
  saveCustomFactor: (data: { expression: string; factor_name: string; symbols?: string[]; start_date?: string; end_date?: string }) =>
    api.post('/factor/custom/save', data),

  // Compute History
  listComputeJobs: (status?: string, limit?: number) =>
    api.get('/factor/compute/jobs', { params: { status, limit } }),
  getComputeJob: (id: string, logLimit?: number) =>
    api.get(`/factor/compute/jobs/${id}`, { params: { log_limit: logLimit } }),
  deleteComputeJob: (id: string) =>
    api.delete(`/factor/compute/jobs/${id}`),

  // Correlation Matrix
  correlationMatrix: (data: { factors: string[]; stock_pool?: string; start_date?: string; end_date?: string }) =>
    api.post('/factor/correlation-matrix', data),

  // Batch Analysis
  batchAnalyze: (data: { factors: string[]; stock_pool?: string }) =>
    api.post('/factor/analysis/batch', data),
  batchAnalysisProgress: () =>
    api.get('/factor/analysis/batch/progress'),

  // Batch Backtest
  batchBacktest: (params: { stock_pool?: string }) =>
    api.post('/factor/backtest/batch', null, { params }),

  // Custom Factor Editor (legacy alias)
  computeCustom: (data: { expression: string; stock_pool?: string; start_date?: string; end_date?: string; factor_name?: string; save?: boolean }) =>
    api.post('/factor/custom/evaluate', data),

  // Workflow Stage
  updateWorkflowStage: (factorName: string, stage: string) =>
    api.patch(`/factor/workflow-stage/${encodeURIComponent(factorName)}`, null, { params: { stage } }),

  // Save Pool — persist selected stocks from combination/backtest as a stock pool
  savePool: (data: { name: string; description?: string; stock_pool?: string }) =>
    api.post('/factor/save-pool', null, { params: data }),

  // Data Diagnostics
  dataDiagnostics: () =>
    api.get('/factor/data-diagnostics'),
}

export const miningApi = {
  templates: () => api.get('/factor/mining/templates'),
  listJobs: (status?: string) => api.get('/factor/mining/jobs', { params: { status } }),
  getJob: (jobId: string) => api.get(`/factor/mining/jobs/${jobId}`),
  createJob: (data: { name: string; stock_pool?: string; min_abs_ic?: number; min_ir?: number; min_symbols?: number }) =>
    api.post('/factor/mining/jobs', data),
  cancelJob: (jobId: string) => api.post(`/factor/mining/jobs/${jobId}/cancel`),
  // Cross-sectional mining
  mineCrossSectional: (data: { stock_pool?: string; min_abs_ic?: number; min_ir?: number; min_symbols?: number; train_ratio?: number }) =>
    api.post('/factor/mining/cross-section', data),
}

export const factorTestingApi = {
  list: (status?: string) => api.get('/factor/testing', { params: { status } }),
  run: (data: { factors: string[]; stock_pool?: string; start_date?: string; end_date?: string; benchmark?: string }) =>
    api.post('/factor/testing', data),
  get: (jobId: string) => api.get(`/factor/testing/${jobId}`),
  comparison: (stockPool?: string) => api.get('/factor/testing/comparison', { params: { stock_pool: stockPool } }),
}

export const factorBacktestApi = {
  run: (params: { factor_name: string; stock_pool?: string; start_date?: string; end_date?: string }) =>
    api.get('/factor/backtest', { params }),
  batch: (params: { stock_pool?: string; start_date?: string; end_date?: string }) =>
    api.post('/factor/backtest/batch', null, { params }),
  strategy: (data: { factors: string[]; stock_pool?: string; method?: string; top_n?: number; initial_capital?: number; start_date?: string; end_date?: string; rebalance_freq?: string; commission_rate?: number; stamp_duty_rate?: number; slippage_bps?: number }) =>
    api.post('/factor/strategy/backtest', data),
}

// Strategy backtest (dedicated endpoint with full cost/risk modeling)
export const strategyBacktestApi = {
  run: (data: { factors: string[]; stock_pool?: string; method?: string; top_n?: number; initial_capital?: number; start_date?: string; end_date?: string; rebalance_freq?: string }) =>
    api.post('/factor/strategy/backtest', data),
}

// ── Advanced Analysis API ─────────────────────────────────────────────────
export const advancedAnalysisApi = {
  // Fama-MacBeth Regression
  famaMacbeth: (data: { factors: string[]; stock_pool?: string; start_date?: string; end_date?: string; winsorize_pct?: number }) =>
    api.post('/factor/fama-macbeth', data),

  // Factor Attribution
  attribution: (data: { factors: string[]; stock_pool?: string; start_date?: string; end_date?: string }) =>
    api.post('/factor/attribution', data),

  // Rolling IC Analysis
  rollingIC: (factorName: string, params?: { stock_pool?: string; window?: number; step?: number; start_date?: string; end_date?: string }) =>
    api.get('/factor/rolling-ic', { params: { factor_name: factorName, ...params } }),

  // Market Regime Analysis
  regimeAnalysis: (factorName: string, params?: { stock_pool?: string; benchmark?: string; start_date?: string; end_date?: string }) =>
    api.get('/factor/regime-analysis', { params: { factor_name: factorName, ...params } }),

  // Factor Monitoring
  checkMonitoring: (factorName: string, params?: { stock_pool?: string; lookback?: number }) =>
    api.post('/factor/monitoring/check', null, { params: { factor_name: factorName, ...params } }),
  checkAllMonitoring: (stock_pool?: string, lookback?: number) =>
    api.post('/factor/monitoring/check-all', null, { params: { stock_pool, lookback } }),

  listMonitoring: (stock_pool?: string, limit?: number) =>
    api.get('/factor/monitoring', { params: { stock_pool, limit } }),

  // Monitoring Schedule & Alerts
  scheduleMonitoring: (data: { frequency?: string; time_utc?: string; stock_pool?: string; lookback?: number; alert_threshold?: string }) =>
    api.post('/factor/monitoring/schedule', null, { params: data }),
  listSchedules: () =>
    api.get('/factor/monitoring/schedules'),
  deleteSchedule: (id: string) =>
    api.delete(`/factor/monitoring/schedules/${id}`),
  listAlerts: (params?: { stock_pool?: string; status?: string; limit?: number }) =>
    api.get('/factor/monitoring/alerts', { params }),
  acknowledgeAlert: (factorName: string, alertType?: string) =>
    api.post('/factor/monitoring/alerts/acknowledge', null, { params: { factor_name: factorName, alert_type: alertType } }),

  // Stress Test
  stressTest: (data: { factor_name: string; stock_pool?: string; start_date?: string; end_date?: string }) =>
    api.post('/factor/stress-test', data),

  // Portfolio Weight Optimization
  optimizeWeights: (data: { factors: string[]; stock_pool?: string; method?: string; start_date?: string; end_date?: string; risk_aversion?: number; max_weight?: number }) =>
    api.post('/factor/portfolio/optimize', data),

  // Factor Knowledge Graph
  knowledgeGraph: (params?: { stock_pool?: string; min_correlation?: number; top_n?: number }) =>
    api.get('/factor/knowledge-graph', { params }),
}

export const factorStrategyApi = {
  list: () => api.get('/factor-strategies').then(r => (r as any)),
  create: (data: { name: string; factors: string[]; stock_pool?: string; method?: string; top_n?: number; initial_capital?: number; backtest_metrics?: Record<string, any> }) =>
    api.post('/factor-strategies', data),
  get: (id: string) => api.get(`/factor-strategies/${id}`),
  update: (id: string, data: { code: string }) => api.put(`/factor-strategies/${id}`, data),
  delete: (id: string) => api.delete(`/factor-strategies/${id}`),
  deploy: (id: string, data: { account_id: string }) => api.post(`/factor-strategies/${id}/deploy`, data),
}

// ── Create strategy from research session/portfolio result ──
function createStrategyFromResult(
  name: string,
  factors: string[],
  config: { method?: string; top_n?: number; stock_pool?: string; initial_capital?: number },
  metrics?: Record<string, any>,
  sessionId?: string,
) {
  return factorStrategyApi.create({
    name,
    factors,
    method: config.method || 'equal_weight',
    top_n: config.top_n || 30,
    stock_pool: config.stock_pool || '',
    initial_capital: config.initial_capital || 1000000,
    backtest_metrics: metrics || {},
  })
}

export const factorBacktestCacheApi = {
  list: (stockPool?: string) => api.get('/factor/backtest/batch', { params: { stock_pool: stockPool } }),
}

// ── Factor Combinations Persistence ──
export const factorCombinationsApi = {
  list: () => api.get('/factor/combinations'),
  create: (data: { name: string; factors: string[]; method: string; top_n: number; stock_pool?: string; metrics: Record<string, any> }) =>
    api.post('/factor/combinations', data),
  get: (id: string) => api.get(`/factor/combinations/${id}`),
  update: (id: string, data: { name?: string; metrics?: Record<string, any> }) =>
    api.put(`/factor/combinations/${id}`, data),
  delete: (id: string) =>
    api.delete(`/factor/combinations/${id}`),
}

// ── Filter Presets ──
export const filterPresetsApi = {
  list: () => api.get('/factor/filter-presets'),
  create: (data: { name: string; filters: Record<string, any> }) =>
    api.post('/factor/filter-presets', data),
  delete: (id: string) =>
    api.delete(`/factor/filter-presets/${id}`),
}

// ── Factor Favorites (persistent) ──
export const favoritesApi = {
  list: (userId?: string) =>
    api.get('/factor/favorites', { params: { user_id: userId || 'default' } }),
  add: (factorName: string, userId?: string) =>
    api.post(`/factor/favorites/${encodeURIComponent(factorName)}`, null, { params: { user_id: userId || 'default' } }),
  remove: (factorName: string, userId?: string) =>
    api.delete(`/factor/favorites/${encodeURIComponent(factorName)}`, { params: { user_id: userId || 'default' } }),
}

// ── Research Notes ──
export const notesApi = {
  create: (data: { factors: string[]; notes: string; tags?: string[]; title?: string; method?: string; top_n?: number; stock_pool?: string; sharpe?: number; annual_return?: number; max_drawdown?: number; win_rate?: number }) =>
    api.post('/factor/notes', data),
  list: (params?: { limit?: number; tag?: string; search?: string }) =>
    api.get('/factor/notes', { params }),
  update: (noteId: string, data: { title?: string; notes?: string; tags?: string[] }) =>
    api.put(`/factor/notes/${noteId}`, data),
  delete: (noteId: string) =>
    api.delete(`/factor/notes/${noteId}`),
}

// ── Risk & Validation API ──
export const riskApi = {
  transactionCosts: (params: { factor_name: string; stock_pool?: string; commission_rate?: number; stamp_duty_rate?: number; slippage_bps?: number; market_impact_coeff?: number }) =>
    api.post('/factor/risk/transaction-costs', null, { params }),
  walkForward: (params: { factor_name: string; stock_pool?: string; scheme?: string; train_months?: number; test_months?: number; embargo_days?: number }) =>
    api.post('/factor/risk/walk-forward', null, { params }),
  riskAnalysis: (params: { factor_name: string; stock_pool?: string; max_drawdown_pct?: number; max_single_weight?: number; var_confidence?: number }) =>
    api.post('/factor/risk/analysis', null, { params }),
  portfolioRisk: (data: { portfolio_value: { date: string; value: number }[]; commission_rate?: number; stamp_duty_rate?: number; slippage_bps?: number; market_impact_coeff?: number; max_drawdown_pct?: number; max_single_weight?: number; var_confidence?: number }) =>
    api.post('/factor/risk/portfolio', data),
  multipleTesting: (data: { factor_names?: string[]; ic_values?: number[][]; p_values?: number[]; alpha?: number; method?: string }) =>
    api.post('/factor/stats/multiple-testing', data),
  significanceTest: (params: { factor_name: string; stock_pool?: string; alpha?: number }) =>
    api.get(`/factor/stats/correction/${encodeURIComponent(params.factor_name)}`, { params: { stock_pool: params.stock_pool, alpha: params.alpha } }),
  // Batch Walk-Forward
  batchWalkForward: (data: { factors: string[]; stock_pool?: string; scheme?: string; train_months?: number; test_months?: number; embargo_days?: number }) =>
    api.post('/factor/risk/batch-walk-forward', data),
  batchWalkForwardProgress: () =>
    api.get('/factor/risk/batch-walk-forward/progress'),
}

// ── Factor Pools ──
export const factorPoolsApi = {
  list: () => api.get('/factor/pools'),
  get: (id: string) => api.get(`/factor/pools/${id}`),
  create: (data: { name: string; description?: string; factor_names?: string[] }) =>
    api.post('/factor/pools', null, {
      params: {
        name: data.name,
        description: data.description || '',
        factor_names: JSON.stringify(data.factor_names || []),
      },
    }),
  update: (id: string, data: { name?: string; description?: string; factor_names?: string[] }) => {
    const params: Record<string, any> = {}
    if (data.name !== undefined) params.name = data.name
    if (data.description !== undefined) params.description = data.description
    if (data.factor_names !== undefined) params.factor_names = JSON.stringify(data.factor_names)
    return api.put(`/factor/pools/${id}`, null, { params })
  },
  delete: (id: string) => api.delete(`/factor/pools/${id}`),
}

// ── Analysis Jobs (Correlation / Comparison / GroupBacktest history) ──
export const analysisJobsApi = {
  list: (type?: string, status?: string) =>
    api.get('/factor/analysis-jobs', { params: { type: type || '', status: status || '' } }),
  create: (data: { type: string; name: string; params: Record<string, any> }) =>
    api.post('/factor/analysis-jobs', data),
  get: (id: string) => api.get(`/factor/analysis-jobs/${id}`),
  delete: (id: string) => api.delete(`/factor/analysis-jobs/${id}`),
  rerun: (id: string) => api.post(`/factor/analysis-jobs/${id}/rerun`),
  compare: (jobIds: string[]) =>
    api.get('/factor/analysis-jobs/compare', { params: { job_ids: jobIds.join(',') } }),
}

// ── Industry-Neutral IC ──
export const industryIcApi = {
  get: (factorName: string, params?: { stock_pool?: string; start_date?: string; end_date?: string }) =>
    api.get('/factor/industry-ic', { params: { factor_name: factorName, ...params } }),
  breakdown: (factorName: string, params?: { stock_pool?: string; start_date?: string; end_date?: string }) =>
    api.get('/factor/industry-ic-breakdown', { params: { factor_name: factorName, ...params } }),
}

// ── Factor Exposure (Barra-style) ──
export const factorExposureApi = {
  compute: (data: { factors: string[]; stock_pool?: string; start_date?: string; end_date?: string }) =>
    api.post('/factor/factor-exposure', data),
}

// ── Multiple Testing Correction ──
export const multipleTestingApi = {
  apply: (data: { p_values: number[]; method?: string; alpha?: number }) =>
    api.post('/factor/multiple-testing', data),
}
export { createStrategyFromResult }
