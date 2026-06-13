import axios from 'axios'
import router from '../router'

function showApiError(msg: string) {
  if (typeof (window as any).showToast === 'function') {
    (window as any).showToast(msg, 'error')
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
      // Don't redirect if already on login page
      if (window.location.pathname !== '/login') {
        const currentPath = window.location.pathname + window.location.search
        router.push({ path: '/login', query: { redirect: currentPath } })
      }
    } else if (err.response?.status === 403) {
      // Don't toast — permission errors are handled inline by individual pages
    } else if (err.response?.status === 500) {
      showApiError('服务器内部错误，请稍后重试')
    } else if (!err.response) {
      showApiError('网络连接失败，请检查网络')
    } else {
      const msg = err.response?.data?.detail || err.message
      showApiError(msg)
    }
    return Promise.reject(err)
  },
)

export default api
