import api from './client'

export interface JobRow {
  id: string
  job_type: string
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
  progress: number
  total: number
  computed: number
  skipped: number
  current: string
  market: string
  target: string
  name: string
  run_id: string
  project: string
  parent_id: string
  priority: number
  attempts: number
  max_attempts: number
  worker_id: string
  error?: string | null
  created_at?: string | null
  started_at?: string | null
  completed_at?: string | null
  duration_seconds?: number | null
  params?: Record<string, any>
  result?: Record<string, any>
  logs?: { id?: number; ts: string; level: string; message: string }[]
}

export interface JobSummary {
  counts: { queued: number; running: number; failed_today: number }
  by_type: Record<string, { queued: number; running: number; failed_today: number }>
  oldest_queued_seconds: number
  workers: {
    worker_id: string
    role: string
    types: string
    concurrency: number
    age_seconds: number
  }[]
}

export interface BatchRow {
  batch_id: string
  job_type: string
  label: string
  total: number
  completed: number
  failed: number
  cancelled: number
  running: number
  queued: number
  done: number
  created_at?: string | null
  params?: Record<string, any>
}

export const jobsApi = {
  summary: () => api.get<JobSummary>('/jobs/summary'),
  list: (params: Record<string, any> = {}) => api.get<{ jobs: JobRow[]; total: number }>('/jobs/', { params }),
  get: (id: string) => api.get<JobRow>(`/jobs/${id}`),
  logs: (id: string, afterId = 0, limit = 200) =>
    api.get<{ logs: { id: number; ts: string; level: string; message: string }[] }>(
      `/jobs/${id}/logs`,
      { params: { after_id: afterId, limit } }
    ),
  cancel: (id: string) => api.post(`/jobs/${id}/cancel`),
  retry: (id: string) => api.post(`/jobs/${id}/retry`),
  batches: (limit = 50, offset = 0) =>
    api.get<{ batches: BatchRow[]; total: number }>('/jobs/batches', { params: { limit, offset } }),
  batch: (id: string) => api.get<BatchRow>(`/jobs/batches/${id}`),
  cancelBatch: (id: string) => api.post(`/jobs/batches/${id}/cancel`),
}
