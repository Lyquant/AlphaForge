import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import api from '../services/client'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<{ username: string; role: string } | null>(null)
  const permissions = ref<Record<string, boolean>>({})  // module -> access
  const loading = ref(false)
  const initialized = ref(false)

  const isAdmin = computed(() => user.value?.role === 'admin')
  const isLoggedIn = computed(() => user.value !== null)

  function hasModuleAccess(module: string): boolean {
    if (isAdmin.value) return true
    const perm = permissions.value[module]
    return perm?.access ?? false
  }

  async function fetchUser() {
    if (initialized.value) return
    try {
      const data = await api.get('/auth/me', { withCredentials: true })
      user.value = data as any
      try {
        const permData = await api.get('/auth/permissions/me', { withCredentials: true })
        permissions.value = (permData as any).permissions || {}
      } catch(_) { /* ignore */ }
    } catch(e) {
      user.value = null
      permissions.value = {}
    } finally {
      initialized.value = true
    }
  }

  async function login(username: string, password: string, remember = false) {
    loading.value = true
    try {
      const data = await api.post('/auth/login', { username, password }, { withCredentials: true })
      user.value = { username: (data as any).username, role: (data as any).role }
      try {
        const permData = await api.get('/auth/permissions/me', { withCredentials: true })
        permissions.value = (permData as any).permissions || {}
      } catch(_) { /* ignore */ }
      initialized.value = true
      return data
    } finally {
      loading.value = false
    }
  }

  async function logout() {
    try {
      await api.post('/auth/logout', null, { withCredentials: true })
    } catch(e) { /* ignore */ }
    user.value = null
    permissions.value = {}
    initialized.value = false
  }

  return { user, permissions, loading, initialized, isAdmin, isLoggedIn, hasModuleAccess, fetchUser, login, logout }
})
