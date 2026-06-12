import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import api from '../services/client'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<{ username: string; role: string } | null>(null)
  const loading = ref(false)
  const initialized = ref(false)

  const isAdmin = computed(() => user.value?.role === 'admin')
  const isLoggedIn = computed(() => user.value !== null)

  async function fetchUser() {
    try {
      const data = await api.get('/auth/me', { withCredentials: true })
      user.value = data as any
    } catch(_e) {
      user.value = null
    } finally {
      initialized.value = true
    }
  }

  async function login(username: string, password: string, remember = false) {
    loading.value = true
    try {
      const data = await api.post('/auth/login', { username, password }, { withCredentials: true })
      user.value = { username: (data as any).username, role: (data as any).role }
      return data
    } finally {
      loading.value = false
    }
  }

  async function logout() {
    try {
      await api.post('/auth/logout', null, { withCredentials: true })
    } catch(_e) { /* ignore */ }
    user.value = null
  }

  return { user, loading, initialized, isAdmin, isLoggedIn, fetchUser, login, logout }
})
