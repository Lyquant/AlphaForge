<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { poolsApi } from '@/services/data'
import { useListData } from '@/composables'
import type { Pool } from '@/types'

const router = useRouter()
const showCreate = ref(false)
const form = ref({ name: '', description: '', pool_type: 'manual', symbols: '' })
const viewMode = ref<'pools' | 'status'>('pools')
const statusFilter = ref<'active' | 'st' | 'suspended' | 'delisted'>('active')

const { items: pools, loading, searchQuery, filtered, load: loadPools } = useListData<Pool>(
  () => poolsApi.list(),
  (resp: any) => resp.pools || [],
  {
    filterBy: (p, q) =>
      p.name.toLowerCase().includes(q) ||
      p.description.toLowerCase().includes(q) ||
      p.id.toLowerCase().includes(q),
  },
)

const typeFilter = ref('')
const filteredByType = computed(() => {
  let result = [...filtered.value]
  if (typeFilter.value) {
    result = result.filter(p => p.pool_type === typeFilter.value)
  }
  return result
})

// Stock status data
const statusStocks = ref<any[]>([])
const statusLoading = ref(false)

async function loadStatus() {
  statusLoading.value = true
  try {
    const params: any = {}
    if (statusFilter.value === 'st') params.st = true
    else if (statusFilter.value === 'suspended') params.suspended = true
    else if (statusFilter.value === 'delisted') params.delisted = true
    const resp = await poolsApi.getStockStatus(params)
    statusStocks.value = resp.stocks || []
  } catch(e: any) {
    statusStocks.value = []
  }
  statusLoading.value = false
}

function fmtDate(d: string) {
  if (!d) return '-'
  return d.slice(0, 10)
}

const typeLabel = (t: string) => ({ manual: 'Manual', index: 'Index', sector: 'Sector' }[t] || t)
const typeBadgeColor = (t: string) => ({ manual: 'blue', index: 'purple', sector: 'green' }[t] || 'blue')
const isQMTPool = (p: Pool) => p.id.startsWith('pool_qmt_') || p.name.startsWith('qmt_')

function openCreate() {
  form.value = { name: '', description: '', pool_type: 'manual', symbols: '' }
  showCreate.value = true
}

function openDetail(pool: Pool) {
  router.push(`/data-pools/${pool.id}`)
}

async function doCreate() {
  if (!form.value.name.trim()) return alert('Pool name required')
  const symbols = form.value.symbols.split(',').map(s => s.trim()).filter(Boolean)
  try {
    await poolsApi.create({ name: form.value.name, description: form.value.description, pool_type: form.value.pool_type, symbols })
    showCreate.value = false
    await loadPools()
  } catch(e: any) {
    alert(e.response?.data?.detail || 'Failed to create pool')
  }
}

async function doDelete(pool: Pool) {
  if (!confirm(`Delete pool "${pool.name}"?`)) return
  try {
    await poolsApi.delete(pool.id)
    await loadPools()
  } catch(e: any) {
    alert(e.response?.data?.detail || 'Failed to delete pool')
  }
}

const syncingQMT = ref(false)
async function doSyncQMTPools() {
  syncingQMT.value = true
  try {
    const resp = await poolsApi.syncQMTPools()
    const count = resp.pools?.length || 0
    alert(`Synced ${count} QMT pools`)
    await loadPools()
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Failed to sync QMT pools. Is QMT server connected?')
  }
  syncingQMT.value = false
}

onMounted(() => { loadPools(); loadStatus() })
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Stock Pools</h2>
      <div class="header-actions">
        <button v-if="viewMode === 'pools'" class="btn btn-xs btn-info" :disabled="syncingQMT" @click="doSyncQMTPools">{{ syncingQMT ? 'Syncing...' : 'Sync QMT Pools' }}</button>
        <button class="btn btn-xs" :class="{ 'btn-primary': viewMode === 'pools' }" @click="viewMode = 'pools'">Pools</button>
        <button class="btn btn-xs" :class="{ 'btn-primary': viewMode === 'status' }" @click="viewMode = 'status'; loadStatus()">Stock Status</button>
        <button v-if="viewMode === 'pools'" class="btn btn-primary btn-sm" @click="openCreate">+ New Pool</button>
      </div>
    </div>

    <!-- Pool List View -->
    <template v-if="viewMode === 'pools'">
      <div class="toolbar">
        <div class="toolbar-left">
          <input v-model="searchQuery" type="text" class="search-input" placeholder="Search pools..." />
          <select v-model="typeFilter" class="select-sm">
            <option value="">All Types</option>
            <option value="manual">Manual</option>
            <option value="index">Index</option>
            <option value="sector">Sector</option>
          </select>
        </div>
        <span class="count-label">Total: {{ filteredByType.length }} pools</span>
      </div>

      <div class="card table-card">
        <table class="af">
          <thead>
            <tr>
              <th>Name</th>
              <th>Type</th>
              <th>Symbols</th>
              <th>Description</th>
              <th>Created</th>
              <th style="width:140px">Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="pool in filteredByType" :key="pool.id">
              <td class="name-cell">
                <span class="name-link" @click="openDetail(pool)">{{ pool.name }}</span>
                <span v-if="isQMTPool(pool)" class="qmt-badge">QMT</span>
              </td>
              <td><span class="badge" :class="typeBadgeColor(pool.pool_type)">{{ typeLabel(pool.pool_type) }}</span></td>
              <td class="mono">{{ pool.symbol_count }}</td>
              <td class="desc-cell">{{ pool.description || '—' }}</td>
              <td class="mono">{{ fmtDate(pool.created_at) }}</td>
              <td class="actions-cell" @click.stop>
                <button class="btn btn-xs btn-info" @click="openDetail(pool)">View</button>
                <button v-if="!isQMTPool(pool)" class="btn btn-xs btn-danger" @click="doDelete(pool)">Del</button>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="filteredByType.length === 0 && pools.length > 0" class="empty">No matching pools.</p>
        <p v-else-if="pools.length === 0 && filteredByType.length === 0" class="empty">No stock pools yet. QMT pools will appear after first data sync. Click "+ New Pool" to create a manual pool.</p>
      </div>
    </template>

    <!-- Stock Status View -->
    <template v-else>
      <div class="toolbar">
        <div class="toolbar-left">
          <select v-model="statusFilter" class="select-sm" @change="loadStatus()">
            <option value="active">Active (non-ST)</option>
            <option value="st">ST Stocks</option>
            <option value="suspended">Suspended</option>
            <option value="delisted">Delisted</option>
          </select>
        </div>
        <span class="count-label">Total: {{ statusStocks.length }} stocks</span>
      </div>

      <div class="card table-card">
        <table class="af">
          <thead>
            <tr>
              <th>Code</th>
              <th>Name</th>
              <th>Market</th>
              <th>Industry</th>
              <th>List Date</th>
              <th>Delist Date</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="s in statusStocks" :key="s.code">
              <td class="mono">{{ s.code }}</td>
              <td>{{ s.name }}</td>
              <td>{{ s.market }}</td>
              <td>{{ s.industry || '—' }}</td>
              <td class="mono">{{ fmtDate(s.list_date) }}</td>
              <td class="mono">{{ fmtDate(s.delist_date) }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="statusStocks.length === 0 && !statusLoading" class="empty">No stocks in this category.</p>
        <p v-if="statusLoading" class="empty">Loading...</p>
      </div>
    </template>

    <!-- Create Pool Modal -->
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate = false">
      <div class="modal" @click.stop>
        <h3>Create Stock Pool</h3>
        <div class="form-group">
          <label>Name</label>
          <input v-model="form.name" placeholder="e.g. CSI300" />
        </div>
        <div class="form-group">
          <label>Description</label>
          <input v-model="form.description" placeholder="Optional" />
        </div>
        <div class="form-group">
          <label>Type</label>
          <select v-model="form.pool_type" class="form-select">
            <option value="manual">Manual</option>
            <option value="index">Index</option>
            <option value="sector">Sector</option>
          </select>
        </div>
        <div class="form-group">
          <label>Symbols (comma-separated)</label>
          <input v-model="form.symbols" placeholder="000001.SZ,600519.SH" />
        </div>
        <div class="modal-actions">
          <button class="btn" @click="showCreate = false">Cancel</button>
          <button class="btn btn-primary" @click="doCreate">Create</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.page-header h2 { margin: 0; font-size: 18px; }
.header-actions { display: flex; gap: 8px; }

.toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.toolbar-left { display: flex; gap: 8px; }
.search-input { width: 220px; padding: 6px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); }
.search-input:focus { outline: none; border-color: var(--primary); }
.select-sm { padding: 5px 8px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); }
.count-label { font-size: 11px; color: var(--text2); }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.table-card { overflow-x: auto; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); position: sticky; top: 0; background: var(--card); z-index: 1; }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.af tbody tr:hover td { background: var(--hover); }

.name-cell { font-family: var(--mono); }
.name-link { color: var(--primary); font-weight: 500; cursor: pointer; }
.name-link:hover { text-decoration: underline; }
.mono { font-family: var(--mono); }
.desc-cell { max-width: 200px; overflow: hidden; text-overflow: ellipsis; }
.actions-cell { white-space: nowrap; }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }
.badge.blue { background: #dbeafe; color: #1e40af; }
.badge.purple { background: #ede9fe; color: #6d28d9; }
.badge.green { background: #d1fae5; color: #065f46; }
.qmt-badge { font-size: 9px; padding: 1px 4px; border-radius: 3px; font-weight: 600; background: #f0fdf4; color: #16a34a; margin-left: 4px; vertical-align: middle; }

.empty { color: var(--text2); text-align: center; padding: 30px; font-size: 13px; }

.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; width: 420px; max-height: 80vh; overflow-y: auto; }
.modal h3 { margin: 0 0 16px 0; }
.form-group { margin-bottom: 14px; }
.form-group label { display: block; font-size: 13px; color: var(--text2); margin-bottom: 6px; }
.form-group input, .form-select { width: 100%; padding: 8px 12px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); box-sizing: border-box; }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 16px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: #409EFF; }
.btn-info { background: #3b82f6; }
.btn-danger { background: #dc2626; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
</style>
