<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import {
  listUsers, createUser, deleteUser, resetPassword,
  listRolePermissions, setRolePermission, listModules,
  listRoles, createRole, deleteRole,
  type UserInfo, type RolePerms, type RoleInfo,
} from '../services/auth'

const MODULE_LABELS: Record<string, string> = {
  factor: 'Factor Research',
  data: 'Data Management',
  ml: 'ML Experiments',
  live: 'Live Trading',
  paper: 'Paper Trading',
  system: 'System & Auth',
}

const users = ref<UserInfo[]>([])
const roles = ref<RoleInfo[]>([])
const rolePerms = ref<RolePerms[]>([])
const modules = ref<string[]>([])
const loading = ref(false)
const error = ref('')
const successMsg = ref('')

const showCreateForm = ref(false)
const newUser = ref({ username: '', password: '', role: 'viewer' })
const createError = ref('')

const showResetModal = ref(false)
const resetTarget = ref('')
const resetPasswordVal = ref('')
const resetError = ref('')

const showRoleForm = ref(false)
const newRole = ref({ role: '', description: '' })
const roleCreateError = ref('')

const activeTab = ref<'users' | 'roles'>('users')

function isAdmin(u: UserInfo) { return u.role === 'admin' }

function getRoleInfo(role: string) {
  return roles.value.find(r => r.role === role)
}

async function refresh() {
  loading.value = true
  error.value = ''
  try {
    const [u, rl, rp, m] = await Promise.all([listUsers(), listRoles(), listRolePermissions(), listModules()])
    users.value = u
    roles.value = rl
    rolePerms.value = rp
    modules.value = m
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Failed to load'
  } finally {
    loading.value = false
  }
}

async function handleCreateUser() {
  createError.value = ''
  const { username, password, role } = newUser.value
  if (!username || !password) {
    createError.value = 'Username and password required'
    return
  }
  try {
    await createUser(username, password, role)
    showCreateForm.value = false
    newUser.value = { username: '', password: '', role: 'viewer' }
    successMsg.value = `User '${username}' created as ${role}`
    await refresh()
  } catch (e: unknown) {
    createError.value = e instanceof Error ? e.message : 'Failed to create user'
  }
}

async function handleDeleteUser(username: string) {
  if (!confirm(`Delete user '${username}'?`)) return
  try {
    await deleteUser(username)
    successMsg.value = `User '${username}' deleted`
    await refresh()
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Failed to delete'
  }
}

function openReset(username: string) {
  resetTarget.value = username
  resetPasswordVal.value = ''
  resetError.value = ''
  showResetModal.value = true
}

async function handleResetPassword() {
  resetError.value = ''
  if (!resetPasswordVal.value) {
    resetError.value = 'Password required'
    return
  }
  try {
    await resetPassword(resetTarget.value, resetPasswordVal.value)
    showResetModal.value = false
    successMsg.value = `Password reset for '${resetTarget.value}'`
  } catch (e: unknown) {
    resetError.value = e instanceof Error ? e.message : 'Failed to reset password'
  }
}

async function handleCreateRole() {
  roleCreateError.value = ''
  if (!newRole.value.role) {
    roleCreateError.value = 'Role name required'
    return
  }
  try {
    await createRole(newRole.value.role, newRole.value.description)
    showRoleForm.value = false
    newRole.value = { role: '', description: '' }
    successMsg.value = `Role '${newRole.value.role}' created`
    await refresh()
  } catch (e: unknown) {
    roleCreateError.value = e instanceof Error ? e.message : 'Failed to create role'
  }
}

async function handleDeleteRole(role: string) {
  if (!confirm(`Delete role '${role}'?`)) return
  try {
    await deleteRole(role)
    successMsg.value = `Role '${role}' deleted`
    await refresh()
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Failed to delete role'
  }
}

function getRolePerm(role: string, module: string) {
  const rp = rolePerms.value.find(r => r.role === role)
  return rp?.permissions?.[module]
}

async function togglePerm(role: string, module: string) {
  const current = getRolePerm(role, module)
  if (current === undefined) return
  try {
    await setRolePermission(role, module, !current)
    await refresh()
    successMsg.value = `${role}/${module} permission updated`
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Failed to update permission'
  }
}

onMounted(refresh)
</script>

<template>
  <div class="page-header">
    <h2>Users & Roles</h2>
  </div>

  <div v-if="successMsg" class="alert alert-success">{{ successMsg }}</div>
  <div v-if="error" class="alert alert-error">{{ error }}</div>

  <!-- Tabs -->
  <div class="tabs-bar">
    <button :class="['tab-btn', { active: activeTab === 'users' }]" @click="activeTab = 'users'">Users</button>
    <button :class="['tab-btn', { active: activeTab === 'roles' }]" @click="activeTab = 'roles'">Roles & Permissions</button>
  </div>

  <!-- Users Tab -->
  <div v-if="activeTab === 'users'">
    <div class="card">
      <div class="card-header">
        <h3>Users</h3>
        <button v-if="!showCreateForm" class="btn btn-sm btn-primary" @click="showCreateForm = true">New User</button>
      </div>

      <div v-if="showCreateForm" class="form-row mb-2">
        <input v-model="newUser.username" placeholder="Username" class="input" />
        <input v-model="newUser.password" type="password" placeholder="Password" class="input" />
        <select v-model="newUser.role" class="input select">
          <option value="viewer">Viewer</option>
          <option value="admin">Admin</option>
        </select>
        <button class="btn btn-sm btn-primary" @click="handleCreateUser">Create</button>
        <button class="btn btn-sm btn-ghost" @click="showCreateForm = false">Cancel</button>
      </div>
      <p v-if="createError" class="text-error mb-2">{{ createError }}</p>

      <div v-if="loading">Loading...</div>
      <table v-else class="af">
        <thead>
          <tr>
            <th>Username</th>
            <th>Role</th>
            <th>Created</th>
            <th>Last Login</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="u in users" :key="u.username">
            <td><span class="font-semibold">{{ u.username }}</span></td>
            <td>{{ u.role }}</td>
            <td>{{ u.created_at?.slice(0, 10) }}</td>
            <td>{{ u.last_login ? u.last_login.slice(0, 16).replace('T', ' ') : '—' }}</td>
            <td>
              <button class="btn btn-sm" @click="openReset(u.username)">Reset</button>
              <button class="btn btn-sm btn-danger" @click="handleDeleteUser(u.username)" :disabled="isAdmin(u)">Delete</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>

  <!-- Roles Tab -->
  <div v-if="activeTab === 'roles'">
    <div class="card">
      <div class="card-header">
        <h3>Roles & Permissions</h3>
        <button v-if="!showRoleForm" class="btn btn-sm btn-primary" @click="showRoleForm = true">New Role</button>
      </div>

      <div v-if="showRoleForm" class="form-row mb-2">
        <input v-model="newRole.role" placeholder="Role name (e.g. editor)" class="input" />
        <input v-model="newRole.description" placeholder="Description" class="input" />
        <button class="btn btn-sm btn-primary" @click="handleCreateRole">Create</button>
        <button class="btn btn-sm btn-ghost" @click="showRoleForm = false">Cancel</button>
      </div>
      <p v-if="roleCreateError" class="text-error mb-2">{{ roleCreateError }}</p>

      <div v-if="loading">Loading...</div>
      <table v-else class="af">
        <thead>
          <tr>
            <th>Role</th>
            <th>Users</th>
            <th v-for="mod in modules" :key="mod">{{ MODULE_LABELS[mod] || mod }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="rp in rolePerms" :key="rp.role">
            <td>
              <span class="font-semibold">{{ rp.role }}</span>
              <span v-if="getRoleInfo(rp.role)?.built_in" class="badge badge-purple">Built-in</span>
            </td>
            <td>{{ getRoleInfo(rp.role)?.user_count ?? 0 }}</td>
            <td v-for="mod in modules" :key="mod">
              <button
                :class="['perm-btn', getRolePerm(rp.role, mod) ? 'perm-on' : 'perm-off']"
                @click="togglePerm(rp.role, mod)"
              >{{ getRolePerm(rp.role, mod) ? '✓' : '✕' }}</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p class="text-muted text-xs mt-2">Permissions are set per role. Users inherit permissions from their role.</p>
    </div>
  </div>

  <!-- Password Reset Modal -->
  <div v-if="showResetModal" class="modal-overlay" @click.self="showResetModal = false">
    <div class="modal">
      <h3>Reset Password — {{ resetTarget }}</h3>
      <div class="modal-field">
        <label>New Password</label>
        <input v-model="resetPasswordVal" type="password" placeholder="Enter new password" autofocus class="input input-full" />
      </div>
      <p v-if="resetError" class="text-error">{{ resetError }}</p>
      <div class="modal-actions">
        <button class="btn btn-primary" @click="handleResetPassword">Reset</button>
        <button class="btn btn-ghost" @click="showResetModal = false">Cancel</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tabs-bar { display: flex; gap: 0; margin-bottom: 0; }
.tab-btn {
  padding: 8px 16px; background: transparent; border: 1px solid var(--border);
  border-bottom: none; color: var(--text2); font-size: 12px; cursor: pointer;
  border-radius: 6px 6px 0 0;
}
.tab-btn.active { color: var(--primary); border-color: var(--primary); background: var(--card); }

.card-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.card-header h3 { font-size: 14px; margin: 0; }
.mb-2 { margin-bottom: 8px; }
.mt-2 { margin-top: 8px; }

.form-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.form-row .input { min-width: 140px; }

.font-semibold { font-weight: 600; }
.badge { font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 600; margin-left: 6px; }
.badge-purple { background: rgba(139,92,246,0.15); color: #8b5cf6; }

.perm-btn {
  padding: 2px 8px; border: 1px solid var(--border); border-radius: 4px;
  font-size: 10px; cursor: pointer; background: transparent; color: var(--text2);
}
.perm-on { color: var(--green); border-color: var(--green); background: rgba(5,150,105,0.08); }

.text-muted { color: var(--text2); }
.text-xs { font-size: 10px; }
.text-error { color: var(--red); font-size: 11px; }

.alert { padding: 8px 12px; border-radius: 6px; margin-bottom: 12px; font-size: 12px; }
.alert-success { background: #dcfce7; color: #15803d; border: 1px solid #bbf7d0; }
.alert-error { background: #fef2f2; color: #991b1b; border: 1px solid #fecaca; }

.btn-sm.btn-primary { background: var(--primary); color: #fff; border-color: var(--primary); }

.modal-overlay {
  position: fixed; inset: 0; background: rgba(0,0,0,0.5);
  display: flex; align-items: center; justify-content: center; z-index: 100;
}
.modal {
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 24px; width: 360px; max-width: 90vw;
}
.modal h3 { margin: 0 0 16px; font-size: 14px; }
.modal-field { margin-bottom: 12px; }
.modal-field label { display: block; font-size: 11px; color: var(--text2); margin-bottom: 4px; }
.modal-actions { display: flex; gap: 8px; }
</style>
