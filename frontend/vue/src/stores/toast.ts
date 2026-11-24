/**
 * Global toast notification store.
 * Used by axios interceptor and any component for user-facing messages.
 */
import { ref } from 'vue'

export interface Toast {
  id: number
  message: string
  type: 'success' | 'error' | 'warning' | 'info'
  duration: number
}

const toasts = ref<Toast[]>([])
let nextId = 0
const recent = new Map<string, number>()

export function useToast() {
  function addToast(message: string, type: Toast['type'] = 'info', duration = 4000) {
    const key = `${type}:${message}`
    const now = Date.now()
    if (now - (recent.get(key) || 0) < 3000) return
    recent.set(key, now)
    const id = nextId++
    toasts.value.push({ id, message, type, duration })
    if (duration > 0) {
      setTimeout(() => removeToast(id), duration)
    }
  }

  function removeToast(id: number) {
    const idx = toasts.value.findIndex(t => t.id === id)
    if (idx >= 0) toasts.value.splice(idx, 1)
  }

  return { toasts, addToast, removeToast }
}
