import api from './client'

export const sourcesApi = {
  list: () => api.get('/data/sources').then(r => (r as any) as any[]),
  create: (data: object) => api.post('/data/sources', data),
  delete: (sourceId: string) => api.delete(`/data/sources/${sourceId}`),
  testConnection: (sourceId: string) => api.post(`/data/sources/${sourceId}/test-connection`),
  sync: (sourceId: string, data: object) => api.post(`/data/sources/${sourceId}/sync`, data),
}

export const paperApi = {
  createAccount: (data: object) => api.post('/paper/accounts', data),
  listAccounts: () => api.get('/paper/accounts').then(r => (r as any) as any[]),
  getAccount: (id: string) => api.get(`/paper/accounts/${id}`),
  assignStrategies: (id: string, strategyIds: string[]) => api.post(`/paper/accounts/${id}/strategies`, { strategy_ids: strategyIds }),
  setUniverse: (id: string, symbols: string[]) => api.post(`/paper/accounts/${id}/universe`, { symbols }),
  setStockPool: (id: string, stockPoolId: string) => api.post(`/paper/accounts/${id}/stock_pool`, { stock_pool_id: stockPoolId }),
  stop: (id: string) => api.post(`/paper/accounts/${id}/stop`),
  start: (id: string) => api.post(`/paper/accounts/${id}/start`),
  delete: (id: string) => api.delete(`/paper/accounts/${id}`),
  getEquity: (id: string) => api.get(`/paper/accounts/${id}/equity`),
  getOrders: (id: string, limit?: number) => api.get(`/paper/accounts/${id}/orders`, { params: { limit } }),
  getPositions: (id: string) => api.get(`/paper/accounts/${id}/positions`),
}

export const syncJobsApi = {
  list: (sourceId?: string) => api.get('/data/sync-jobs', { params: { source_id: sourceId } }),
  cancel: (jobId: string) => api.post(`/data/sync-jobs/${jobId}/cancel`),
}

export const qualityApi = {
  healthScore: () => api.get('/data/quality/health-score'),
  issues: (status?: string) => api.get('/data/quality/issues', { params: { status } }),
  getIssue: (issueId: string) => api.get(`/data/quality/issues/${issueId}`),
  fixIssue: (issueId: string) => api.post(`/data/quality/issues/${issueId}/fix`),
  ignoreIssue: (issueId: string) => api.post(`/data/quality/issues/${issueId}/ignore`),
  runCheck: () => api.post('/data/quality/run-check'),
  checks: () => api.get('/data/quality/checks'),
}

export const storageApi = {
  stats: () => api.get('/data/storage/stats'),
  volumes: () => api.get('/data/storage/volumes'),
  getByType: () => api.get('/data/storage/by-type'),
  getVolume: (volumeId: string) => api.get(`/data/storage/volumes/${volumeId}`),
  refresh: (volumeId: string) => api.post(`/data/storage/volumes/${volumeId}/refresh`),
  clearCache: (volumeId: string) => api.post(`/data/storage/volumes/${volumeId}/clear-cache`),
}

export const catalogApi = {
  list: () => api.get('/data/catalog').then(r => (r as any) as { assets: any[]; total: number }),
  summary: () => api.get('/data/catalog/summary'),
  stats: () => api.get('/data/catalog/stats'),
}

export const poolsApi = {
  list: () => api.get('/data/pools/').then(r => (r as any) as { pools: any[]; total: number }),
  get: (id: string) => api.get(`/data/pools/${id}`),
  create: (data: { name: string; description?: string; pool_type?: string; symbols?: string[] }) => api.post('/data/pools/', data),
  update: (id: string, data: { name?: string; description?: string; symbols?: string[] }) => api.put(`/data/pools/${id}`, data),
  delete: (id: string) => api.delete(`/data/pools/${id}`),
  addSymbols: (id: string, symbols: string[]) => api.post(`/data/pools/${id}/symbols`, symbols),
  removeSymbol: (id: string, symbol: string) => api.delete(`/data/pools/${id}/symbols/${symbol}`),
}
