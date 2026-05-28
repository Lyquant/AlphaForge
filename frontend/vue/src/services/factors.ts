import api from './client'

export const factorsApi = {
  list: (topN?: number) => api.get('/factor/', { params: { top_n: topN } }),
  detail: (factorName: string) => api.get(`/factor/${encodeURIComponent(factorName)}`),
  analysis: (factorName: string, stockPool?: string, libraryId?: string) =>
    api.get('/factor/analysis', { params: { factor_name: factorName, stock_pool: stockPool, library_id: libraryId } }),
  computeAll: () => api.post('/factor/compute'),
  computeMetrics: () => api.post('/factor/compute-metrics'),
  computeMetricsProgress: () => api.get('/factor/compute-metrics/progress'),
  updateStatus: (factorName: string, status: string) =>
    api.patch(`/factor/status/${encodeURIComponent(factorName)}`, null, { params: { status } }),

  // Factor Libraries
  listLibraries: () => api.get('/factor/libraries'),
  createLibrary: (data: { name: string; description?: string; stock_pool?: string; factor_pool?: string }) =>
    api.post('/factor/libraries', data),
  updateLibrary: (id: string, data: { name?: string; description?: string; stock_pool?: string; factor_pool?: string }) =>
    api.put(`/factor/libraries/${id}`, data),
  deleteLibrary: (id: string) => api.delete(`/factor/libraries/${id}`),
  computeLibrary: (id: string) => api.post(`/factor/libraries/${id}/compute`),
  computeLibraryProgress: (id: string) => api.get(`/factor/libraries/${id}/compute/progress`),
  listAllComputeProgress: () => api.get('/factor/compute/progress'),
  listLibraryFactors: (id: string) => api.get(`/factor/libraries/${id}/factors`),

  // Portfolio
  buildPortfolio: (data: { factors: string[]; stock_pool?: string; method?: string; top_n?: number; initial_capital?: number; start_date?: string; end_date?: string }) =>
    api.post('/factor/portfolio', data),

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
  createJob: (data: object) => api.post('/factor/mining/jobs', data),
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
