<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { factorsApi } from '../services/factors'
import { poolsApi } from '../services/data'
import { computingId, progressState, startPolling, resumePolling, onUnmount as onComputeUnmount } from '../composables/useWorkspaceCompute'

const router = useRouter()

interface Library {
  id: string
  name: string
  description: string
  stock_pool: string
  factor_pool: string
  created_at: string | null
  computed_at: string | null
  stock_count: number
  factor_count: number
}

interface StockPool { id: string; name: string }
interface FactorPool { id: string; name: string; factor_names: string[] }

const libraries = ref<Library[]>([])
const stockPools = ref<StockPool[]>([])
const factorPools = ref<FactorPool[]>([])
const showCreate = ref(false)
const editingId = ref<string | null>(null)

// Form
const formName = ref('')
const formDesc = ref('')
const formStockPool = ref('')
const formFactorPool = ref('')

onMounted(async () => {
  await loadLibraries()
  // Recover running compute tasks from previous navigation
  await resumePolling(libraries.value, loadLibraries)
  try {
    const sp = await poolsApi.list()
    stockPools.value = (sp as any).pools || []
  } catch { stockPools.value = [] }
  try {
    const fp = await factorsApi.listFactorPools()
    factorPools.value = (fp as any).pools || []
  } catch { factorPools.value = [] }
})

async function loadLibraries() {
  try {
    const resp = await factorsApi.listLibraries()
    libraries.value = (resp as any).libraries || []
  } catch (e) { console.error('Failed to load libraries:', e) }
}

function openCreate() {
  showCreate.value = true
  editingId.value = null
  formName.value = ''
  formDesc.value = ''
  formStockPool.value = ''
  formFactorPool.value = ''
}

function openEdit(lib: Library) {
  showCreate.value = true
  editingId.value = lib.id
  formName.value = lib.name
  formDesc.value = lib.description
  formStockPool.value = lib.stock_pool
  formFactorPool.value = lib.factor_pool
}

async function saveLibrary() {
  if (!formName.value.trim()) return
  try {
    if (editingId.value) {
      await factorsApi.updateLibrary(editingId.value, {
        name: formName.value, description: formDesc.value,
        stock_pool: formStockPool.value, factor_pool: formFactorPool.value,
      })
    } else {
      await factorsApi.createLibrary({
        name: formName.value, description: formDesc.value,
        stock_pool: formStockPool.value, factor_pool: formFactorPool.value,
      })
    }
    showCreate.value = false
    await loadLibraries()
  } catch (e: any) {
    alert('Failed to save: ' + (e?.response?.data?.detail || e.message))
  }
}

async function deleteLibrary(lib: Library) {
  if (!confirm(`Delete library "${lib.name}"?`)) return
  try {
    await factorsApi.deleteLibrary(lib.id)
    await loadLibraries()
  } catch (e: any) {
    alert('Failed to delete: ' + (e?.response?.data?.detail || e.message))
  }
}

async function computeLibrary(lib: Library) {
  if (computingId.value) return
  try {
    const resp = await factorsApi.computeLibrary(lib.id)
    const result = resp as any
    const done = () => { loadLibraries(); alert('Compute completed for: ' + lib.name) }
    if (result.status === 'already_running') { startPolling(lib.id, done); return }
    if (result.status !== 'started') return
    startPolling(lib.id, done)
  } catch (e: any) {
    alert('Failed to start compute: ' + (e?.response?.data?.detail || e.message))
  }
}

function openWorkspace(lib: Library) { router.push(`/factor-workspaces/${lib.id}`) }

function fmtDate(d: string | null) {
  if (!d) return '—'
  return d.slice(5, 16).replace('T', ' ')
}

function getStockPoolName(id: string) { const p = stockPools.value.find(x => x.id === id || x.name === id); return p ? p.name : id || 'All' }
function getFactorPoolName(id: string) { const p = factorPools.value.find(x => x.id === id || x.name === id); return p ? p.name : id || 'All' }
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Factor Workspaces</h2>
      <button class="btn btn-primary btn-sm" @click="openCreate">+ New Workspace</button>
    </div>

    <div class="card table-card">
      <table class="af lib-table">
        <thead>
          <tr>
            <th style="width:80px">ID</th>
            <th>Name</th>
            <th>Description</th>
            <th>Stock Pool</th>
            <th>Stocks</th>
            <th>Factor Pool</th>
            <th>Factors</th>
            <th>Created</th>
            <th>Computed</th>
            <th style="width:120px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(lib, idx) in libraries" :key="lib.id" @click="openWorkspace(lib)" class="clickable-row">
            <td class="id-cell mono">{{ lib.id }}</td>
            <td class="name-cell">{{ lib.name }}</td>
            <td class="desc-cell" :title="lib.description">{{ lib.description || '—' }}</td>
            <td>{{ getStockPoolName(lib.stock_pool) }}</td>
            <td>{{ lib.stock_count || (lib.stock_count === 0 ? 0 : '—') }}</td>
            <td>{{ getFactorPoolName(lib.factor_pool) }}</td>
            <td>{{ lib.factor_count || (lib.factor_count === 0 ? 0 : '—') }}</td>
            <td class="date-cell">{{ fmtDate(lib.created_at) }}</td>
            <td class="date-cell" @click="openWorkspace(lib)">
              <template v-if="computingId === lib.id && progressState[lib.id]">
                <div class="progress-cell">
                  <div class="progress-bar-track">
                    <div class="progress-bar-fill" :style="{ width: (progressState[lib.id]?.progress || 0) + '%' }"></div>
                  </div>
                  <span class="progress-text">{{ progressState[lib.id]?.progress?.toFixed(0) || 0 }}%</span>
                  <span class="progress-count">{{ progressState[lib.id]?.computed || 0 }}/{{ progressState[lib.id]?.total || '?' }}</span>
                  <span class="progress-status">{{ progressState[lib.id]?.status_msg || '' }}</span>
                </div>
              </template>
              <template v-else>{{ fmtDate(lib.computed_at) }}</template>
            </td>
            <td class="actions-cell" @click.stop>
              <button class="btn btn-xs" :disabled="computingId !== null && computingId !== lib.id"
                      :class="computingId === lib.id ? 'btn-disabled' : ''"
                      @click="computeLibrary(lib)">
                <template v-if="computingId === lib.id">...</template>
                <template v-else>Compute</template>
              </button>
              <button class="btn btn-xs" @click="openEdit(lib)" title="Edit">Edit</button>
              <button class="btn btn-xs btn-danger" @click="deleteLibrary(lib)" title="Delete">Del</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Create/Edit modal -->
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate = false">
      <div class="modal">
        <h3>{{ editingId ? 'Edit Workspace' : 'New Workspace' }}</h3>
        <div class="form-group">
          <label>Name</label>
          <input v-model="formName" class="af-input" placeholder="e.g. CSI 300 Core" />
        </div>
        <div class="form-group">
          <label>Description</label>
          <input v-model="formDesc" class="af-input" placeholder="Optional" />
        </div>
        <div class="form-group">
          <label>Stock Pool</label>
          <select v-model="formStockPool" class="af-select full">
            <option value="">All stocks (universe)</option>
            <option v-for="p in stockPools" :key="p.id" :value="p.name">{{ p.name }}</option>
          </select>
        </div>
        <div class="form-group">
          <label>Factor Pool</label>
          <select v-model="formFactorPool" class="af-select full">
            <option value="">All factors</option>
            <option v-for="p in factorPools" :key="p.id" :value="p.name">{{ p.name }} ({{ p.factor_names.length }} factors)</option>
          </select>
        </div>
        <div class="modal-actions">
          <button class="btn" @click="showCreate = false">Cancel</button>
          <button class="btn btn-primary" @click="saveLibrary" :disabled="!formName.trim()">Save</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }

.table-card { overflow-x: auto; }
.lib-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.lib-table th {
  text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600;
  font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border);
  position: sticky; top: 0; background: var(--card); z-index: 1;
}
.clickable-row { cursor: pointer; }
.clickable-row:hover { background: var(--hover); }
.name-cell { font-family: var(--mono); font-weight: 500; }
.desc-cell { max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 10px; color: var(--text2); }
.idx-cell { text-align: center; color: var(--text2); font-size: 10px; }
.date-cell { font-size: 10px; color: var(--text2); }
.actions-cell { white-space: nowrap; }
.count { font-size: 10px; color: var(--text2); }

/* Progress bar in table cell */
.progress-cell { display: flex; align-items: center; gap: 6px; padding: 2px 0; }
.progress-bar-track { flex: 1; height: 6px; background: var(--hover); border-radius: 3px; overflow: hidden; min-width: 40px; }
.progress-bar-fill { height: 100%; background: var(--primary); border-radius: 3px; transition: width 0.5s ease; }
.progress-text { font-size: 10px; font-weight: 600; color: var(--primary); min-width: 28px; }
.progress-count { font-size: 9px; color: var(--text2); }
.progress-status { font-size: 9px; color: var(--text2); font-style: italic; }

/* Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; width: 480px; }
.modal h3 { margin: 0 0 16px; font-size: 16px; }
.form-group { margin-bottom: 14px; }
.form-group label { display: block; font-size: 12px; color: var(--text2); margin-bottom: 4px; }
.af-input { width: 100%; padding: 8px 12px; font-size: 13px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); }
.af-select.full { width: 100%; padding: 8px 12px; font-size: 13px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); }

.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 16px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: var(--primary); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
.btn-danger { background: #dc2626; }
.btn-disabled { opacity: 0.5; cursor: not-allowed; }
</style>
