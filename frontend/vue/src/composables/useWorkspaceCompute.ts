import { ref } from 'vue'
import { factorsApi } from '../services/factors'

// Module-level state — survives component unmount/remount during navigation
export const computingId = ref<string | null>(null)
export const progressState = ref<Record<string, { status: string; progress: number; computed: number; total: number; status_msg: string; error?: string }>>({})
let pollTimer: ReturnType<typeof setInterval> | null = null

/**
 * Start polling for a specific library's compute progress.
 * Stops any existing poll first.
 * onComplete callback fires when compute finishes.
 */
export function startPolling(libId: string, onComplete?: () => void) {
  if (pollTimer) clearInterval(pollTimer)
  computingId.value = libId
  pollTimer = setInterval(async () => {
    try {
      const status = await factorsApi.computeLibraryProgress(libId) as any
      progressState.value[libId] = {
        status: status.status || 'running',
        progress: status.progress || 0,
        computed: status.computed || 0,
        total: status.total || 0,
        status_msg: status.status_msg || '',
        error: status.error,
      }
      if (status.status === 'completed') {
        clearInterval(pollTimer!); pollTimer = null; computingId.value = null
        delete progressState.value[libId]
        onComplete?.()
      } else if (status.status === 'failed') {
        clearInterval(pollTimer!); pollTimer = null; computingId.value = null
        delete progressState.value[libId]
        onComplete?.()
      }
    } catch (e: any) { console.error('Polling failed:', e) }
  }, 1000)
}

/**
 * Stop polling and clear all state.
 */
export function stopPolling() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
  computingId.value = null
  progressState.value = {}
}

/**
 * Check all libraries for running compute status and resume polling if found.
 * Call this on component mount to recover progress after navigation.
 */
export async function resumePolling(libraries: Array<{ id: string }>, onComplete?: () => void) {
  for (const lib of libraries) {
    try {
      const status = await factorsApi.computeLibraryProgress(lib.id) as any
      if (status.status === 'running') {
        startPolling(lib.id, onComplete)
        return true
      }
    } catch { /* ignore */ }
  }
  return false
}

export function onUnmount() {
  if (pollTimer) clearInterval(pollTimer)
}
