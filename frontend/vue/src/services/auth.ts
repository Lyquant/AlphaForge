// ── Auth API calls via Axios (unified with rest of app) ──

import api from './client'

export async function login(username: string, password: string): Promise<{ ok: boolean; role: string }> {
  const data = await api.post('/auth/login', { username, password }, { withCredentials: true })
  return { ok: true, role: (data as any).role }
}

export async function logout(): Promise<void> {
  try {
    await api.post('/auth/logout', null, { withCredentials: true })
  } catch(e) {
    // ignore network errors
  }
}

export async function fetchCurrentUser(): Promise<{ username: string; role: string } | null> {
  try {
    return await api.get('/auth/me', { withCredentials: true }) as any
  } catch(e) {
    return null
  }
}

export async function fetchMyPermissions(): Promise<any> {
  return await api.get('/auth/permissions/me', { withCredentials: true })
}

// ── Role-based Permission Management (admin only) ──

export interface UserInfo { username: string; role: string; created_at: string; last_login: string; permissions?: Record<string, boolean> }
export interface RolePerms { role: string; permissions: Record<string, boolean> }

export async function listUsers(): Promise<UserInfo[]> {
  const data = await api.get('/auth/users', { withCredentials: true })
  return (data as any).users
}

export async function createUser(username: string, password: string, role: string): Promise<void> {
  await api.post('/auth/users', { username, password, role }, { withCredentials: true })
}

export async function deleteUser(username: string): Promise<void> {
  await api.delete(`/auth/users/${username}`, { withCredentials: true })
}

export async function resetPassword(username: string, password: string): Promise<void> {
  await api.post(`/auth/users/${username}/password`, { password }, { withCredentials: true })
}

export async function listRolePermissions(): Promise<RolePerms[]> {
  const data = await api.get('/auth/permissions', { withCredentials: true })
  return (data as any).roles
}

export async function setRolePermission(role: string, module: string, canAccess: boolean): Promise<void> {
  await api.put(`/auth/permissions/${role}/${module}`, { can_access: canAccess }, { withCredentials: true })
}

export interface RoleInfo { role: string; user_count: number; built_in: boolean }

export async function listRoles(): Promise<RoleInfo[]> {
  const data = await api.get('/auth/roles', { withCredentials: true })
  return (data as any).roles
}

export async function createRole(role: string, description = ''): Promise<void> {
  await api.post('/auth/roles', { role, description }, { withCredentials: true })
}

export async function deleteRole(role: string): Promise<void> {
  await api.delete(`/auth/roles/${role}`, { withCredentials: true })
}

export async function listModules(): Promise<string[]> {
  const data = await api.get('/auth/modules')
  return (data as any).modules
}
