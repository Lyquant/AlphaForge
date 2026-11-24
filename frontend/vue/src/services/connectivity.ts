import { ref } from 'vue'

/**
 * Backend reachability, shared by the layout banner and the API client.
 *
 * Only transport failures (no HTTP response) flip this offline. A 4xx/5xx is
 * a working backend reporting a problem, and pages render those themselves.
 */
export const offline = ref(false)
export const checking = ref(false)

export function markOnline() {
  offline.value = false
}

export function markOffline() {
  offline.value = true
}

export async function checkConnection() {
  checking.value = true
  try {
    const res = await fetch('/health/live', { cache: 'no-store' })
    if (res.ok) {
      markOnline()
      return true
    }
    return false
  } catch {
    return false
  } finally {
    checking.value = false
  }
}
