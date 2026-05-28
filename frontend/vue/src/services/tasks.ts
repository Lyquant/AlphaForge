import api from './client'
import type { Task, TasksListResponse } from '../types'

export const tasksApi = {
  list: (): Promise<TasksListResponse> => api.get('/tasks'),
  stats: () => api.get('/tasks/stats'),
  get: (taskId: string): Promise<Task> => api.get(`/tasks/${taskId}`),
  cancel: (taskId: string) => api.post(`/tasks/${taskId}/cancel`),
  retry: (taskId: string): Promise<Task> => api.post(`/tasks/${taskId}/retry`),
  create: (data: object) => api.post('/tasks', data),
}
