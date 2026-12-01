import axios from 'axios'
import { markOffline, markOnline, offline } from './connectivity'

declare module 'axios' {
  export interface AxiosRequestConfig {
    /** The caller renders the failure itself (inline banner or its own toast). */
    skipGlobalErrorToast?: boolean
  }
}

// Lazy import of toast store — avoids circular dependency
function toast(message: string, type: 'error' | 'warning' | 'info' | 'success' = 'error') {
  try {
    // Use dynamic import to avoid circular deps
    import('../stores/toast').then(mod => {
      const { useToast } = mod
      useToast().addToast(message, type)
    })
  } catch {
    // Fallback to console
    console.error(`[${type}] ${message}`)
  }
}

function formatLocation(loc: unknown): string {
  if (Array.isArray(loc)) {
    return loc
      .filter(part => part !== 'body' && part !== 'query' && part !== 'path')
      .map(String)
      .join('.')
  }
  return typeof loc === 'string' ? loc : ''
}

function formatValidationItem(item: unknown): string {
  if (!item || typeof item !== 'object') return formatApiDetail(item)
  const record = item as Record<string, unknown>
  const message = record.msg ?? record.message ?? record.detail
  const location = formatLocation(record.loc)
  if (message && location) return `${location}: ${String(message)}`
  if (message) return String(message)
  return formatApiDetail(item)
}

/**
 * Turn a FastAPI error payload into one readable line.
 *
 * `detail` is a string for most errors but an array of
 * `{ loc, msg, type }` records for 422 validation failures. Without this the
 * UI would stringify the array and show object soup.
 */
export function formatApiDetail(detail: unknown): string {
  if (detail === null || detail === undefined || detail === '') return ''
  if (typeof detail === 'string') return detail
  if (typeof detail === 'number' || typeof detail === 'boolean') return String(detail)
  if (Array.isArray(detail)) {
    return detail.map(formatValidationItem).filter(Boolean).join('; ')
  }
  if (typeof detail === 'object') {
    const record = detail as Record<string, unknown>
    if (record.msg || record.message) return formatValidationItem(record)
    try {
      return JSON.stringify(detail)
    } catch {
      return String(detail)
    }
  }
  return String(detail)
}

/** Best-effort human message for an Axios error. */
export function formatApiError(error: unknown): string {
  const err = error as any
  const detail = formatApiDetail(err?.response?.data?.detail)
  if (detail) return detail
  return err?.message || 'Unknown error'
}

// A packaged desktop shell loads the built app from its own origin, so the API
// has to be absolute there; the browser keeps the same-origin relative path.
const apiOrigin = ((import.meta.env.VITE_API_ORIGIN as string | undefined) || '').replace(/\/$/, '')

const api = axios.create({
  baseURL: `${apiOrigin}/api`,
  timeout: 30000,
  headers: { 'Content-Type': 'application/json' },
  withCredentials: true,
})

// The SSE helper already sends the token; REST has to as well when the server
// requires one (a desktop client points at a shared, authenticated backend).
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('alphaforge.apiToken') || ''
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

api.interceptors.response.use(
  (res) => {
    markOnline()
    return res.data
  },
  (err) => {
    if (err.response) markOnline()
    const skipToast = err.config?.skipGlobalErrorToast === true
    if (!err.response) {
      // One banner for an outage beats a toast per request. The page still
      // gets the rejection so it can render its own inline state.
      if (!skipToast && !offline.value) toast('Network connection failed. Check your connection.', 'error')
      markOffline()
      return Promise.reject(err)
    }
    if (skipToast) return Promise.reject(err)

    const status = err.response.status
    if (status === 401) {
      toast('Unauthorized request', 'error')
    } else if (status === 403) {
      // Permission errors — silent, pages handle inline
    } else if ([500, 502, 503, 504].includes(status)) {
      // Reads render their own inline error state; only actions need a toast.
      const isRead = (err.config?.method || 'get').toLowerCase() === 'get'
      if (!isRead) toast(`Server error (${status}), please try again later`, 'error')
    } else if (status === 422) {
      const msg = formatApiDetail(err.response?.data?.detail) || 'Some fields are invalid'
      toast(msg, 'warning')
    } else if (status === 409) {
      const msg = formatApiDetail(err.response?.data?.detail) || 'Conflict — the operation may already be in progress'
      toast(msg, 'warning')
    } else if (status === 400) {
      const msg = formatApiDetail(err.response?.data?.detail) || 'Invalid request'
      toast(msg, 'warning')
    } else if (status === 404) {
      const detail = err.response?.data?.detail
      const url = err.config?.url || ''
      // FastAPI answers an unknown path with the bare string "Not Found"; a
      // real 404 from a route carries a message. A bare one almost always
      // means this backend predates the build asking for the endpoint.
      if (!detail || detail === 'Not Found') {
        toast(`This backend does not serve ${url} — it may be running older code. Restart it.`, 'error')
      } else {
        toast(formatApiDetail(detail), 'warning')
      }
    } else {
      const msg = formatApiDetail(err.response?.data?.detail) || err.message || 'Unknown error'
      toast(msg, 'error')
    }
    return Promise.reject(err)
  },
)

export default api
