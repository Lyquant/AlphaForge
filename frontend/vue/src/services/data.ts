import api from './client'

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
}
