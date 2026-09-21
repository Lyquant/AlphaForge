import api from './client'
import type { ModelsListResponse, RunsListResponse } from '../types'
export { tasksApi } from './tasks'

export const experimentsApi = {
  list: () => api.get('/ml/experiments'),
  create: (data: object) => api.post('/ml/experiments', data),
}

export const runsApi = {
  list: (params?: { experiment_id?: string; model_type?: string; status?: string }): Promise<RunsListResponse> =>
    api.get('/ml/runs', { params }),
  search: (data: object) => api.post('/ml/runs/search', data),
  get: (runId: string) => api.get(`/ml/runs/${runId}`),
  curves: (runId: string) => api.get(`/ml/runs/${runId}/curves`),
  tag: (runId: string, data: object) => api.post(`/ml/runs/${runId}/tag`, data),
  notes: (runId: string) => api.post(`/ml/runs/${runId}/notes`, {}),
}

export const modelsApi = {
  list: (): Promise<ModelsListResponse> => api.get('/ml/models'),
  get: (modelId: string) => api.get(`/ml/models/${modelId}`),
  active: () => api.get('/ml/models/active'),
  activate: (modelId: string) => api.post(`/ml/models/${modelId}/activate`),
  delete: (modelId: string) => api.delete(`/ml/models/${modelId}`),
}

export const pipelineApi = {
  run: (data?: object) => api.post('/ml/pipeline/run', data),
  listRuns: () => api.get('/ml/pipeline/runs'),
  getRun: (runId: string) => api.get(`/ml/pipeline/runs/${runId}`),
}
