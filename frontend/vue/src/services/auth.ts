// ── Auth API calls via Axios (unified with rest of app) ──

import api from './client'

export async function login(username: string, password: string): Promise<{ ok: boolean; role: string }> {
  const data = await api.post('/auth/login', { username, password }, { withCredentials: true })
  return { ok: true, role: (data as any).role }
}

export async function logout(): Promise<void> {
  try {
    await api.post('/auth/logout', null, { withCredentials: true })
  } catch(_e) {
    // ignore network errors
  }
}

export async function fetchCurrentUser(): Promise<{ username: string; role: string } | null> {
  try {
    return await api.get('/auth/me', { withCredentials: true }) as any
  } catch(_e) {
    return null
  }
}
