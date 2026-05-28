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
    }
    const msg = err.response?.data?.detail || err.message
    console.error(`API ${err.config?.method?.toUpperCase()} ${err.config?.url}:`, msg)
    return Promise.reject(err)
  },
)

export default api
