import api from './client'

export const trainingApi = {
  listEnvs: (type?: string, enabledOnly?: boolean) =>
    api.get('/training/envs', { params: { type, enabled_only: enabledOnly } }),
  getEnv: (name: string) => api.get(`/training/envs/${name}`),
  createEnv: (data: object) => api.post('/training/envs', data),
  updateEnv: (name: string, data: object) => api.put(`/training/envs/${name}`, data),
  deleteEnv: (name: string) => api.delete(`/training/envs/${name}`),
  enableEnv: (name: string) => api.post(`/training/envs/${name}/enable`),
  disableEnv: (name: string) => api.post(`/training/envs/${name}/disable`),
  testEnv: (name: string) => api.post(`/training/envs/${name}/test`),
}
