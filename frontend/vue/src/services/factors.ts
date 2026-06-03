import api from './client'

export const factorsApi = {
  list: (limit?: number) => api.get('/factor/', { params: { limit: limit ?? 200 } }),
  detail: (factorName: string) => api.get(`/factor/${encodeURIComponent(factorName)}`),
  analysis: (factorName: string, stockPool?: string, libraryId?: string) =>
    api.get('/factor/analysis', { params: { factor_name: factorName, stock_pool: stockPool, library_id: libraryId } }),
  computeAll: (stockPool?: string, factorPool?: string) =>
    api.post('/factor/compute', null, { params: { stock_pool: stockPool, factor_pool: factorPool } }),
  computeProgress: () => api.get('/factor/compute/progress'),
  updateStatus: (factorName: string, status: string) =>
    api.patch(`/factor/status/${encodeURIComponent(factorName)}`, null, { params: { status } }),

  // Stock Pools
  listStockPools: () => api.get('/factor/stock-pools'),

  // Factors with IC (replaces listLibraryFactors)
  listFactorsWithIC: (stockPool?: string, factorPool?: string) =>
    api.get('/factor/factors-with-ic', { params: { stock_pool: stockPool, factor_pool: factorPool } }),

  // Portfolio
  buildPortfolio: (data: { factors: string[]; stock_pool?: string; method?: string; top_n?: number; initial_capital?: number; start_date?: string; end_date?: string }) =>
    api.post('/factor/portfolio', data),

  // Compute History
  listComputeJobs: (status?: string, limit?: number) =>
    api.get('/factor/compute/jobs', { params: { status, limit } }),
  getComputeJob: (id: string, logLimit?: number) =>
    api.get(`/factor/compute/jobs/${id}`, { params: { log_limit: logLimit } }),
  deleteComputeJob: (id: string) =>
    api.delete(`/factor/compute/jobs/${id}`),

  // Factor Pools
  listFactorPools: () => api.get('/factor/factor-pools'),
  createFactorPool: (data: { name: string; description?: string; factor_names?: string[] }) =>
    api.post('/factor/factor-pools', data),
  updateFactorPool: (id: string, data: { name?: string; description?: string; factor_names?: string[] }) =>
    api.put(`/factor/factor-pools/${id}`, data),
  deleteFactorPool: (id: string) => api.delete(`/factor/factor-pools/${id}`),
}

export const miningApi = {
  templates: () => api.get('/factor/mining/templates'),
  listJobs: (status?: string) => api.get('/factor/mining/jobs', { params: { status } }),
  getJob: (jobId: string) => api.get(`/factor/mining/jobs/${jobId}`),
  createJob: (data: { name: string; stock_pool?: string; min_abs_ic?: number; min_ir?: number; min_symbols?: number }) =>
    api.post('/factor/mining/jobs', data),
  cancelJob: (jobId: string) => api.post(`/factor/mining/jobs/${jobId}/cancel`),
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
}
