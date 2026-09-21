import api from './client'

export const syncApi = {
  trigger: (frequency: string) => api.post('/data/sync', { frequency }),
  status: () => api.get('/data/sync-status').then(r => (r as any) as any[]),
  history: (frequency?: string) => api.get('/data/sync-history', { params: frequency ? { frequency } : {} }).then(r => (r as any) as any[]),
  deleteHistory: (id: number) => api.delete(`/data/sync-history/${id}`),
}

export const catalogApi = {
  list: (offset = 0, limit = 50, type?: string) => api.get('/data/catalog', { params: { offset, limit, type: type || '' } }).then(r => (r as any) as { assets: any[]; total: number; summary: any }),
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
  getStockStatus: (params?: { st?: boolean; suspended?: boolean; delisted?: boolean }) =>
    api.get('/data/pools/stock-status', { params }).then(r => (r as any) as { stocks: any[]; total: number }),
  syncPools: () => api.post('/data/pools/sync-pools').then(r => (r as any) as { pools: any[] }),
}

export const financialApi = {
  /** 获取日线行情数据 */
  dailyHistory: (symbol: string, limit = 500) =>
    api.get('/data/history/daily', { params: { symbol, limit } }).then(r => (r as any) as any[]),
  /** 资产负债表 */
  balance: (code: string, reportType = 'annual', limit = 10) =>
    api.get('/data/financial/balance', { params: { code, report_type: reportType, limit } }).then(r => (r as any) as any[]),
  /** 利润表 */
  income: (code: string, reportType = 'annual', limit = 10) =>
    api.get('/data/financial/income', { params: { code, report_type: reportType, limit } }).then(r => (r as any) as any[]),
  /** 现金流量表 */
  cashflow: (code: string, reportType = 'annual', limit = 10) =>
    api.get('/data/financial/cashflow', { params: { code, report_type: reportType, limit } }).then(r => (r as any) as any[]),
  /** 财务指标 */
  indicators: (code: string, reportType = 'annual', limit = 10) =>
    api.get('/data/financial/indicators', { params: { code, report_type: reportType, limit } }).then(r => (r as any) as any[]),
  /** 估值数据 */
  valuation: (code: string, startDate?: string, endDate?: string, limit = 500) =>
    api.get('/data/financial/valuation', { params: { code, start_date: startDate, end_date: endDate, limit } }).then(r => (r as any) as any[]),
  /** 股票基本信息 */
  stockInfo: (code: string) =>
    api.get('/data/financial/stock-info', { params: { code } }).then(r => (r as any) as any),
  /** 财务同步状态 */
  syncStatus: () =>
    api.get('/data/sync/financial/status').then(r => (r as any) as any),
  /** 触发财务同步 */
  triggerSync: (reportType = 'annual') =>
    api.post('/data/sync/financial', { report_type: reportType }),
}
