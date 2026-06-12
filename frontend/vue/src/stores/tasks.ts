import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { tasksApi } from '../services/tasks'
import type { Task, TaskType, TaskStatus, TasksListResponse } from '../types'

export const useTaskStore = defineStore('tasks', () => {
  const tasks = ref<Task[]>([])
  const loading = ref(false)

  const taskCount = computed(() => tasks.value.length)
  const runningTasks = computed(() => tasks.value.filter((t) => t.status === 'running'))
  const queuedTasks = computed(() => tasks.value.filter((t) => t.status === 'queued'))
  const failedTasks = computed(() => tasks.value.filter((t) => t.status === 'failed'))

  function byType(type: TaskType) {
    return tasks.value.filter((t) => t.type === type)
  }

  function byStatus(status: TaskStatus) {
    return tasks.value.filter((t) => t.status === status)
  }

  function getById(id: string) {
    return tasks.value.find((t) => t.id === id) ?? null
  }

  async function refresh() {
    loading.value = true
    try {
      const resp: TasksListResponse = await tasksApi.list()
      tasks.value = resp.tasks || []
    } catch(_e) {
      tasks.value = []
    } finally {
      loading.value = false
    }
  }

  async function cancel(id: string) {
    try {
      await tasksApi.cancel(id)
      await refresh()
    } catch(_e) {
      /* ignored */
    }
  }

  async function retry(id: string) {
    try {
      return await tasksApi.retry(id)
    } finally {
      await refresh()
    }
  }

  return { tasks, loading, taskCount, runningTasks, queuedTasks, failedTasks, byType, byStatus, getById, refresh, cancel, retry }
})
