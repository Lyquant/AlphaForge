<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { poolsApi } from '@/services/data'

interface Pool {
  id: string
  name: string
  description: string
  pool_type: string
  symbol_count: number
  symbols: string[]
  created_at: string
  updated_at: string
}

const pools = ref<Pool[]>([])
const searchQuery = ref('')
const typeFilter = ref('')
const showCreate = ref(false)

const router = useRouter()
const form = ref({ name: '', description: '', pool_type: 'manual', symbols: '' })

const filteredPools = computed(() => {
  let result = [...pools.value]
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    result = result.filter(p => p.name.toLowerCase().includes(q) || p.description.toLowerCase().includes(q) || p.id.toLowerCase().includes(q))
  }
  if (typeFilter.value) {
    result = result.filter(p => p.pool_type === typeFilter.value)
  }
  return result
})

const typeLabel = (t: string) => ({ manual: 'Manual', index: 'Index', sector: 'Sector' }[t] || t)
const typeBadge = (t: string) => ({ manual: 'blue', index: 'purple', sector: 'green' }[t] || 'blue')

async function loadPools() {
  try {
    const res = await poolsApi.list()
    pools.value = res.pools || []
  } catch {
    pools.value = []
  }
}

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
    loadPools()
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Failed to create pool')
  }
}

async function doDelete(pool: Pool) {
  if (!confirm(`Delete pool "${pool.name}"?`)) return
  try {
    await poolsApi.delete(pool.id)
    loadPools()
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Failed to delete pool')
  }
}

function fmtDate(d: string) {
  if (!d) return '-'
  return d.slice(0, 10)
}

onMounted(() => { loadPools() })
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Stock Pools</h2>
      <div class="header-actions">
        <button class="btn btn-primary btn-sm" @click="openCreate">+ New Pool</button>
      </div>
    </div>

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
      <span class="count-label">Total: {{ filteredPools.length }} pools</span>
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
          <tr v-for="pool in filteredPools" :key="pool.id">
            <td class="name-cell">
              <span class="name-link" @click="openDetail(pool)">{{ pool.name }}</span>
            </td>
            <td><span class="badge" :class="typeBadge(pool.pool_type)">{{ typeLabel(pool.pool_type) }}</span></td>
            <td class="mono">{{ pool.symbol_count }}</td>
            <td class="desc-cell">{{ pool.description || '—' }}</td>
            <td class="mono">{{ fmtDate(pool.created_at) }}</td>
            <td class="actions-cell" @click.stop>
              <button class="btn btn-xs btn-info" @click="openDetail(pool)">View</button>
              <button class="btn btn-xs btn-danger" @click="doDelete(pool)">Del</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="filteredPools.length === 0 && pools.length > 0" class="empty">No matching pools.</p>
      <p v-else class="empty">No stock pools yet. Click "+ New Pool" to create one.</p>
    </div>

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
