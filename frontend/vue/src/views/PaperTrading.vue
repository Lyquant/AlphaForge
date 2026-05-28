<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { paperApi, poolsApi } from '@/services/data'
import { strategiesApi } from '../services/strategies'

interface PaperAccount {
  id: string
  name: string
  initial_capital: number
  strategy_ids: string[]
  symbols: string[]
  stock_pool_id: string
  stock_pool_name: string
  status: 'running' | 'stopped'
  created_at: string
  updated_at: string
}

interface Strategy {
  name: string
  filename: string
  description: string
}

interface StockPool {
  id: string
  name: string
  description: string
  symbols: string[]
}

const accounts = ref<PaperAccount[]>([])
const searchQuery = ref('')
const statusFilter = ref('')
const loading = ref(false)
const autoRefresh = ref(true)
const refreshTimer = ref<ReturnType<typeof setInterval> | null>(null)
const router = useRouter()

const filteredAccounts = computed(() => {
  let result = [...accounts.value]
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    result = result.filter(a =>
      a.name.toLowerCase().includes(q) ||
      a.id.toLowerCase().includes(q)
    )
  }
  if (statusFilter.value) {
    result = result.filter(a => a.status === statusFilter.value)
  }
  return result
})

// Create account form
const showCreate = ref(false)
const newAccount = ref({
  name: '',
  initial_capital: 1000000,
  stock_pool_id: '',
  strategy_ids: [] as string[],
})

// Strategies
const strategies = ref<Strategy[]>([])
const pools = ref<StockPool[]>([])

async function loadAccounts() {
  loading.value = true
  try {
    accounts.value = await paperApi.listAccounts()
  } catch {
    accounts.value = []
  } finally {
    loading.value = false
  }
}

async function loadStrategies() {
  try {
    const res = await strategiesApi.list()
    strategies.value = (res as any).strategies || []
  } catch {
    strategies.value = []
  }
}

async function loadPools() {
  try {
    const res = await poolsApi.list()
    pools.value = (res as any).pools || []
  } catch {
    pools.value = []
  }
}

async function createAccount() {
  if (!newAccount.value.name) return
  try {
    const created = (await paperApi.createAccount({
      name: newAccount.value.name,
      initial_capital: newAccount.value.initial_capital,
      strategy_ids: newAccount.value.strategy_ids,
      stock_pool_id: newAccount.value.stock_pool_id,
    })) as any

    if (newAccount.value.strategy_ids.length > 0 && created?.id) {
      await paperApi.assignStrategies(created.id, newAccount.value.strategy_ids)
    }
    if (newAccount.value.stock_pool_id && created?.id) {
      await paperApi.setStockPool(created.id, newAccount.value.stock_pool_id)
    }

    showCreate.value = false
    newAccount.value = { name: '', initial_capital: 1000000, stock_pool_id: '', strategy_ids: [] }
    await loadAccounts()
  } catch (e: any) {
    console.error('Failed to create paper account:', e)
  }
}

async function toggleStatus(acct: PaperAccount) {
  if (acct.status === 'running') {
    await paperApi.stop(acct.id)
  } else {
    await paperApi.start(acct.id)
  }
  await loadAccounts()
}

async function deleteAccount(acct: PaperAccount) {
  if (!confirm(`Delete paper account "${acct.name}"?`)) return
  try {
    await paperApi.delete(acct.id)
    await loadAccounts()
  } catch (e: any) {
    console.error(e)
  }
}

function viewAccount(id: string) {
  router.push(`/paper-trading/${id}`)
}

function fmt(n: number) {
  return n?.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) || '0.00'
}

function getStrategyName(id: string) {
  const s = strategies.value.find(x => x.name === id || x.filename === id)
  return s ? s.name : id
}

function startAutoRefresh() {
  stopAutoRefresh()
  refreshTimer.value = setInterval(loadAccounts, 15000)
}

function stopAutoRefresh() {
  if (refreshTimer.value) {
    clearInterval(refreshTimer.value)
    refreshTimer.value = null
  }
}

function toggleAutoRefresh() {
  if (autoRefresh.value) startAutoRefresh()
  else stopAutoRefresh()
}

onMounted(() => {
  loadAccounts()
  loadStrategies()
  loadPools()
  if (autoRefresh.value) startAutoRefresh()
})

onUnmounted(() => { stopAutoRefresh() })
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Paper Trading Accounts</h2>
      <div class="header-actions">
        <label class="toggle-label">
          <input type="checkbox" v-model="autoRefresh" @change="toggleAutoRefresh" />
          Auto Refresh (15s)
        </label>
        <button class="btn btn-primary btn-sm" @click="showCreate = true">+ New Account</button>
      </div>
    </div>

    <!-- Account list table -->
    <div class="toolbar">
      <div class="toolbar-left">
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search accounts..." />
        <select v-model="statusFilter" class="select-sm">
          <option value="">All Status</option>
          <option value="running">Running</option>
          <option value="stopped">Stopped</option>
        </select>
      </div>
    </div>

    <div class="card table-card">
      <table class="af account-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>ID</th>
            <th>Capital</th>
            <th>Strategies</th>
            <th>Stock Pool</th>
            <th>Status</th>
            <th>Created</th>
            <th style="width:160px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="acct in filteredAccounts" :key="acct.id">
            <td class="name-cell">
              <span class="acct-link" @click="viewAccount(acct.id)">{{ acct.name }}</span>
            </td>
            <td class="mono">{{ acct.id }}</td>
            <td>{{ fmt(acct.initial_capital) }}</td>
            <td class="desc-cell">{{ acct.strategy_ids.length ? acct.strategy_ids.map(getStrategyName).join(', ') : 'None' }}</td>
            <td class="desc-cell">{{ acct.stock_pool_name || 'All' }}</td>
            <td>
              <span class="status-dot" :class="acct.status === 'running' ? 'on' : 'off'"></span>
              {{ acct.status === 'running' ? 'Running' : 'Stopped' }}
            </td>
            <td>{{ acct.created_at?.slice(0, 10) }}</td>
            <td class="actions-cell" @click.stop>
              <button class="btn btn-xs btn-info" @click="viewAccount(acct.id)">View</button>
              <button class="btn btn-xs" :class="acct.status === 'running' ? 'btn-warning' : 'btn-success'" @click="toggleStatus(acct)">
                {{ acct.status === 'running' ? 'Stop' : 'Start' }}
              </button>
              <button class="btn btn-xs btn-danger" @click="deleteAccount(acct)">Del</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="filteredAccounts.length === 0 && accounts.length > 0" class="empty">No matching accounts.</p>
      <p v-else-if="accounts.length === 0" class="empty">No paper trading accounts. Click "+ New Account" to create one.</p>
    </div>

    <!-- Create account modal -->
    <div v-if="showCreate" class="modal-overlay" @click="showCreate = false">
      <div class="modal" @click.stop>
        <h3>New Paper Account</h3>
        <div class="form-group">
          <label>Name</label>
          <input v-model="newAccount.name" placeholder="e.g. Test Paper Account" />
        </div>
        <div class="form-group">
          <label>Initial Capital (CNY)</label>
          <input v-model.number="newAccount.initial_capital" type="number" />
        </div>
        <div class="form-group">
          <label>Strategies / Models</label>
          <div class="strategy-list">
            <label v-for="s in strategies" :key="s.name" class="strategy-item">
              <input type="checkbox" :value="s.name" v-model="newAccount.strategy_ids" />
              <span>{{ s.name }}</span>
              <span v-if="s.description" class="strategy-desc">{{ s.description }}</span>
            </label>
            <p v-if="strategies.length === 0" class="empty-hint">No strategies available.</p>
          </div>
        </div>
        <div class="form-group">
          <label>Stock Pool</label>
          <select v-model="newAccount.stock_pool_id" class="form-select">
            <option value="">— No stock pool (use symbols below) —</option>
            <option v-for="p in pools" :key="p.id" :value="p.id">{{ p.name }} ({{ p.symbols?.length || 0 }} stocks)</option>
          </select>
        </div>
        <div class="modal-actions">
          <button class="btn" @click="showCreate = false">Cancel</button>
          <button class="btn btn-primary" @click="createAccount">Create</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.page-header h2 { margin: 0; font-size: 18px; }
.header-actions { display: flex; align-items: center; gap: 12px; }
.toggle-label { font-size: 12px; color: var(--text2); display: flex; align-items: center; gap: 6px; cursor: pointer; }

.toolbar { display: flex; justify-content: space-between; margin-bottom: 12px; }
.toolbar-left { display: flex; gap: 8px; }
.search-input {
  width: 220px; padding: 6px 12px; font-size: 12px;
  border: 1px solid var(--border); border-radius: 6px; background: var(--card);
}
.search-input:focus { outline: none; border-color: var(--primary); }
.select-sm { padding: 5px 8px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.table-card { overflow-x: auto; }
.account-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.account-table th {
  text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600;
  font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border);
  position: sticky; top: 0; background: var(--card); z-index: 1;
}
.account-table td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.account-table tbody tr:hover td { background: var(--hover); }

.name-cell { font-family: var(--mono); }
.acct-link { color: var(--primary); font-weight: 500; cursor: pointer; }
.acct-link:hover { text-decoration: underline; }
.mono { font-family: var(--mono); }
.desc-cell { max-width: 180px; overflow: hidden; text-overflow: ellipsis; }

.status-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 4px; }
.status-dot.on { background: var(--green); }
.status-dot.off { background: var(--text2); }

.actions-cell { white-space: nowrap; }

.empty { color: var(--text2); text-align: center; padding: 30px; font-size: 13px; }

/* Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; width: 420px; max-height: 80vh; overflow-y: auto; }
.modal h3 { margin: 0 0 16px 0; }
.form-group { margin-bottom: 14px; }
.form-group label { display: block; font-size: 13px; color: var(--text2); margin-bottom: 6px; }
.form-group input[type="text"], .form-group input[type="number"] { width: 100%; padding: 8px 12px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); box-sizing: border-box; }
.form-select { width: 100%; padding: 8px 12px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); box-sizing: border-box; }

.strategy-list { display: flex; flex-direction: column; gap: 6px; max-height: 200px; overflow-y: auto; }
.strategy-item { display: flex; align-items: center; gap: 8px; padding: 6px 10px; background: var(--bg); border-radius: 6px; cursor: pointer; font-size: 13px; }
.strategy-item:hover { background: var(--hover); }
.strategy-item input[type="checkbox"] { accent-color: #409EFF; }
.strategy-desc { margin-left: auto; font-size: 11px; color: var(--text2); max-width: 150px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.empty-hint { color: var(--text2); font-size: 12px; font-style: italic; }

.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 16px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: #409EFF; }
.btn-info { background: #3b82f6; }
.btn-success { background: #16a34a; }
.btn-warning { background: #f59e0b; color: #000; }
.btn-danger { background: #dc2626; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
</style>
