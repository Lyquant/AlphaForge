import axios from 'axios'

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

const api = axios.create({
  baseURL: '/api',
  timeout: 30000,
  headers: { 'Content-Type': 'application/json' },
  withCredentials: true,
})

api.interceptors.response.use(
  (res) => res.data,
  (err) => {
    if (err.response?.status === 401) {
      toast('Unauthorized request', 'error')
    } else if (err.response?.status === 403) {
      // Permission errors — silent, pages handle inline
    } else if (err.response?.status === 500) {
      toast('Server error, please try again later', 'error')
    } else if (err.response?.status === 409) {
      const msg = err.response?.data?.detail || 'Conflict — the operation may already be in progress'
      toast(msg, 'warning')
    } else if (err.response?.status === 400) {
      const msg = err.response?.data?.detail || 'Invalid request'
      toast(msg, 'warning')
    } else if (!err.response) {
      toast('Network connection failed. Check your connection.', 'error')
    } else {
      const msg = err.response?.data?.detail || err.message || 'Unknown error'
      toast(msg, 'error')
    }
    return Promise.reject(err)
  },
)

export default api
