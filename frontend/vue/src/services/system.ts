import api from './client'

export const systemApi = {
  info: () => api.get('/system/info'),
  resources: () => api.get('/system/resources'),
  gpus: () => api.get('/system/gpus'),
  health: () => api.get('/system/health'),
  refresh: () => api.post('/system/health/refresh'),

  // Settings API
  settings: () => api.get('/system/settings'),
  updateSettings: (data: any) => api.put('/system/settings', data),
  getSection: (section: string) => api.get(`/system/settings/${section}`),
  updateSection: (section: string, data: any) => api.put(`/system/settings/${section}`, data),
}

export const runningTasksApi = {
  list: () => api.get('/system/running-tasks'),
}

export const queuedTasksApi = {
  list: () => api.get('/system/queued-tasks'),
}

// Data settings (legacy compatibility — now backed by system_settings)
export const dataSettingsApi = {
  get: () => api.get('/data/settings'),
  update: (data: any) => api.put('/data/settings', data),
}

// Data sources
export const dataSourcesApi = {
  list: () => api.get('/data/sources'),
  set: (dataType: string, source: string) => api.put(`/data/sources/${dataType}`, null, { params: { source } }),
  verify: () => api.get('/data/sources/verify'),
}
