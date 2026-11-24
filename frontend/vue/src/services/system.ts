import api from './client'

export const systemApi = {
  info: () => api.get('/system/info'),
  resources: () => api.get('/system/resources'),
  health: () => api.get('/system/health'),
  healthComponent: (name: string) => api.get(`/system/health/components/${encodeURIComponent(name)}`),
  refresh: () => api.post('/system/health/refresh'),

  settings: () => api.get('/system/settings'),
  getSection: (section: string) => api.get(`/system/settings/${section}`),
  updateSection: (section: string, data: unknown) => api.put(`/system/settings/${section}`, data),

  sandbox: () => api.get('/indicator/sandbox', { timeout: 30000 }),
  sandboxTest: (workers: number, bars: number) =>
    api.post('/indicator/sandbox/test', { workers, bars }, { timeout: 120000 }),
}
