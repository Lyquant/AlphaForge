import api from './client'

export const systemApi = {
  info: () => api.get('/system/info'),
  resources: () => api.get('/system/resources'),
  gpus: () => api.get('/system/gpus'),
  health: () => api.get('/system/health'),
  refresh: () => api.post('/system/health/refresh'),
}

export const runningTasksApi = {
  list: () => api.get('/system/running-tasks'),
}

export const queuedTasksApi = {
  list: () => api.get('/system/queued-tasks'),
}
