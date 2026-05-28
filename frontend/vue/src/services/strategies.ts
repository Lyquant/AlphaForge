import api from './client'
import type { StrategiesListResponse } from '../types'

export const strategiesApi = {
  list: (status?: string) => api.get('/strategies', { params: { status } }),
  get: (name: string) => api.get(`/strategies/${name}`),
  create: (data: object) => api.post('/strategies', data),
  update: (name: string, data: object) => api.put(`/strategies/${name}`, data),
  delete: (name: string) => api.delete(`/strategies/${name}`),
  run: (name: string, data?: object) => api.post(`/strategies/${name}/run`, data),
  deploy: (data: object) => api.post('/strategies/deploy', data),
}

export const studioApi = {
  models: () => api.get('/strategy-studio/models'),
  factors: () => api.get('/strategy-studio/factors'),
  backtest: (data: object) => api.post('/strategy-studio/backtest', data),
  create: (data: object) => api.post('/strategy-studio/create', data),
  deploy: (data: object) => api.post('/strategy-studio/deploy', data),
}
