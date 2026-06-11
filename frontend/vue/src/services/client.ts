import axios from 'axios'
import router from '../router'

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
      // Token expired or invalid — navigate to login without full page reload
      const currentPath = window.location.hash.slice(1) || '/'
      router.push({ path: '/login', query: { redirect: currentPath } })
    } else if (err.response?.status === 403) {
      // Insufficient permissions
      console.error(`API 403: Admin access required for ${err.config?.method?.toUpperCase()} ${err.config?.url}`)
    } else if (err.response?.status === 500) {
      // Internal server error — log but don't navigate away
      console.error(`API 500: Internal server error at ${err.config?.method?.toUpperCase()} ${err.config?.url}`)
    } else if (!err.response) {
      // Network error (offline, CORS, timeout)
      console.error(`API Network Error: ${err.message}`)
    }
    const msg = err.response?.data?.detail || err.message
    console.error(`API ${err.config?.method?.toUpperCase()} ${err.config?.url}:`, msg)
    return Promise.reject(err)
  },
)

export default api
