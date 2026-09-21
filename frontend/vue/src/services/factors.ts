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

  // Custom Factor Editor (legacy alias)
  computeCustom: (data: { expression: string; stock_pool?: string; start_date?: string; end_date?: string; factor_name?: string; save?: boolean }) =>
    api.post('/factor/custom/evaluate', data),

  // Workflow Stage
  updateWorkflowStage: (factorName: string, stage: string) =>
    api.patch(`/factor/workflow/${encodeURIComponent(factorName)}`, null, { params: { stage } }),

  // Data Diagnostics
  dataDiagnostics: () =>
    api.get('/factor/data-diagnostics'),
}

// ── Advanced Analysis API ─────────────────────────────────────────────────
export const advancedAnalysisApi = {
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
  significanceTest: (params: { factor_name: string; stock_pool?: string; alpha?: number }) =>
    api.get(`/factor/stats/correction/${encodeURIComponent(params.factor_name)}`, { params: { stock_pool: params.stock_pool, alpha: params.alpha } }),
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

// ── Multiple Testing Correction ──
export const multipleTestingApi = {
  apply: (data: { p_values: number[]; method?: string; alpha?: number }) =>
    api.post('/factor/multiple-testing', data),
}
