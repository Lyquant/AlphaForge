<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { factorsApi } from '../services/factors'
import { poolsApi } from '../services/data'

const router = useRouter()

interface Library {
  id: string; name: string; description: string
  stock_pool: string; created_at: string | null; computed_at: string | null
  stock_count: number; factor_count: number
}

interface StockPool { id: string; name: string }

const libraries = ref<Library[]>([])
const stockPools = ref<StockPool[]>([])
const loading = ref(false)
const showCreate = ref(false)
const editingId = ref<string | null>(null)
const formName = ref('')
const formDesc = ref('')
const formStockPool = ref('')

onMounted(async () => {
  await loadLibraries()
  try {
    const sp = await poolsApi.list()
    stockPools.value = (sp as any).pools || []
  } catch { stockPools.value = [] }
})

async function loadLibraries() {
  loading.value = true
  try {
    const resp = await factorsApi.listLibraries()
    libraries.value = ((resp as any).libraries || []).filter((l: any) => l.name !== 'System: All Stocks')
  } catch (e) { console.error('Failed to load:', e) }
  finally { loading.value = false }
}

function openCreate() {
  showCreate.value = true; editingId.value = null
  formName.value = ''; formDesc.value = ''; formStockPool.value = ''
}

async function saveLibrary() {
  if (!formName.value.trim()) return
  try {
    await factorsApi.createLibrary({
      name: formName.value, description: formDesc.value,
      stock_pool: formStockPool.value,
    })
    showCreate.value = false; await loadLibraries()
  } catch (e: any) { alert('Failed: ' + (e?.response?.data?.detail || e.message)) }
}

async function deleteLibrary(lib: Library) {
  if (!confirm(`Delete "${lib.name}"?`)) return
  try { await factorsApi.deleteLibrary(lib.id); await loadLibraries() }
  catch (e: any) { alert('Delete failed: ' + (e?.response?.data?.detail || e.message)) }
}

function openWorkspace(lib: Library) { router.push(`/factor-workspaces/${lib.id}`) }
function fmtDate(d: string | null) {
  if (!d) return '—'; return d.slice(5, 16).replace('T', ' ')
}
function getStockPoolName(id: string) {
  const p = stockPools.value.find(x => x.id === id || x.name === id)
  return p ? p.name : id || 'All'
}
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Factor Research</h2>
        <span class="hint">Analyze factors by stock pool — IC ranking, portfolio, backtest</span>
      </div>
      <button class="btn btn-primary btn-sm" @click="openCreate">+ New Research</button>
    </div>

    <div class="layout">
      <div class="left-panel">
        <div v-if="loading" class="loading">Loading...</div>
        <div v-else-if="!libraries.length" class="empty">
          <p>No research workspaces yet. Create one to start analyzing.</p>
        </div>
        <div v-for="lib in libraries" :key="lib.id" class="card workspace-card" @click="openWorkspace(lib)">
          <div class="card-row">
            <span class="card-name">{{ lib.name }}</span>
            <span class="card-date">{{ fmtDate(lib.computed_at) }}</span>
          </div>
          <div class="card-row c2">
            <span>Pool: {{ getStockPoolName(lib.stock_pool) }}</span>
            <span>{{ lib.factor_count || '—' }} factors</span>
          </div>
          <div class="card-actions" @click.stop>
            <button class="btn btn-xs" @click="deleteLibrary(lib)">Delete</button>
          </div>
        </div>
      </div>

      <div class="right-panel">
        <div class="welcome">
          <h3>Select a workspace</h3>
          <p class="text2">Choose a workspace from the left to view factor IC rankings, filter by factor pool, or combine multiple factors into a portfolio backtest.</p>
          <div class="quick-links">
            <span class="link" @click="openCreate">+ New Research</span>
          </div>
        </div>
      </div>
    </div>

    <!-- Create modal -->
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate = false">
      <div class="modal">
        <h3>{{ editingId ? 'Edit' : 'New Research' }}</h3>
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
.hint { font-size: 11px; color: var(--text2); margin-left: 12px; }
.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; }

.layout { display: flex; gap: 16px; }
.left-panel { width: 360px; flex-shrink: 0; display: flex; flex-direction: column; gap: 8px; }
.right-panel { flex: 1; }

.workspace-card {
  cursor: pointer; padding: 12px 14px; border: 1px solid var(--border); border-radius: var(--radius);
  background: var(--card); transition: border-color 0.15s;
}
.workspace-card:hover { border-color: var(--primary); }
.card-row { display: flex; justify-content: space-between; align-items: center; }
.card-name { font-size: 13px; font-weight: 600; }
.card-date { font-size: 10px; color: var(--text2); }
.card-row.c2 { margin-top: 4px; font-size: 11px; color: var(--text2); }
.card-actions { margin-top: 6px; display: flex; gap: 4px; }

.welcome { padding: 40px; text-align: center; color: var(--text2); }
.welcome h3 { margin: 0 0 8px; font-size: 16px; color: var(--text); }
.text2 { font-size: 12px; }
.quick-links { margin-top: 16px; }
.link { color: var(--primary); cursor: pointer; font-size: 12px; }
.link:hover { text-decoration: underline; }

.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; min-width: 400px; }
.modal h3 { margin: 0 0 16px; font-size: 15px; }
.form-group { margin-bottom: 12px; }
.form-group label { display: block; font-size: 11px; color: var(--text2); margin-bottom: 4px; }
.af-input, .af-select { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.af-select.full { width: 100%; }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 16px; }

.loading { text-align: center; color: var(--text2); padding: 30px; }
.empty { text-align: center; color: var(--text2); padding: 30px; }
</style>
