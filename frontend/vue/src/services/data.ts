import api from './client'
import type { DataJob } from '../types'

export interface DataJobRow extends DataJob {
  job_type?: string
}

export interface SyncPayload {
  datasets?: string[]
  source?: string
  mode?: 'incremental' | 'full'
  start_date?: string
  end_date?: string
}

export const dataApi = {
  datasets: () => api.get('/data/datasets', { timeout: 60000 }),
  sources: () => api.get('/data/sources'),
  runs: (limit = 50, dataset = '') => api.get('/data/runs', { params: { limit, dataset } }),
  jobs: (limit = 50) => api.get('/data/jobs', { params: { limit } }),
  health: () => api.get('/data/health', { timeout: 60000 }),
  sync: (payload: SyncPayload) => api.post('/data/sync', payload, { timeout: 120000 }),
  backfill: (name: string, payload: { start_date: string; end_date: string; source?: string }) =>
    api.post(`/data/datasets/${encodeURIComponent(name)}/backfill`, payload, { timeout: 120000 }),
  runNow: () => api.post('/data/scheduler/run', null, { timeout: 120000 }),
  bootstrap: () => api.post('/data/schema/bootstrap', null, { timeout: 120000 }),
  historyFeeds: (market = '') => api.get('/data/history-feeds', { params: { market } }),
  createHistoryFeed: (body: {
    name: string
    market: string
    provider: string
    interval?: string
    symbols?: string
    symbol_limit?: number
    lookback_days?: number
    enabled?: boolean
  }) => api.post('/data/history-feeds', body),
  updateHistoryFeed: (id: string, body: Record<string, unknown>) =>
    api.patch(`/data/history-feeds/${encodeURIComponent(id)}`, body),
  deleteHistoryFeed: (id: string) => api.delete(`/data/history-feeds/${encodeURIComponent(id)}`),
  syncHistoryFeed: (id: string, body: { start_date?: string; end_date?: string } = {}) =>
    api.post(`/data/history-feeds/${encodeURIComponent(id)}/sync`, body, { timeout: 60000 }),
  historyJob: (id: string) => api.get(`/data/history-jobs/${encodeURIComponent(id)}`),
}
