<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { factorsApi } from '../services/factors'

const router = useRouter()

interface FactorPool {
  id: string
  name: string
  description: string
  factor_names: string[]
  factor_ids: string[]
  created_at: string | null
}

const pools = ref<FactorPool[]>([])
const showCreate = ref(false)
const editingId = ref<string | null>(null)
const formName = ref('')
const formDesc = ref('')
const formFactors = ref<string[]>([])
const allFactorNames = ref<string[]>([])
const loading = ref(false)

onMounted(async () => { await loadPools(); await loadAllFactors() })

async function loadPools() {
  loading.value = true
  try {
    const resp = await factorsApi.listFactorPools()
    pools.value = (resp as any).pools || []
  } catch (e) { console.error('Failed to load factor pools:', e) }
  finally { loading.value = false }
}

async function loadAllFactors() {
  try {
    const resp = await factorsApi.list(200)
    allFactorNames.value = ((resp as any).factors || []).map((f: any) => f.factor)
  } catch { allFactorNames.value = [] }
}

function openCreate() {
  showCreate.value = true
  editingId.value = null
  formName.value = ''
  formDesc.value = ''
  formFactors.value = []
}

function openEdit(pool: FactorPool) {
  showCreate.value = true
  editingId.value = pool.id
  formName.value = pool.name
  formDesc.value = pool.description
  formFactors.value = pool.factor_names || []
}

function toggleFactor(name: string) {
  const idx = formFactors.value.indexOf(name)
  if (idx >= 0) formFactors.value.splice(idx, 1)
  else formFactors.value.push(name)
}

async function savePool() {
  if (!formName.value.trim()) return
  try {
    if (editingId.value) {
      await factorsApi.updateFactorPool(editingId.value, {
        name: formName.value, description: formDesc.value, factor_names: formFactors.value,
      })
    } else {
      await factorsApi.createFactorPool({
        name: formName.value, description: formDesc.value, factor_names: formFactors.value,
      })
    }
    showCreate.value = false
    await loadPools()
  } catch (e: any) {
    alert('Failed to save: ' + (e?.response?.data?.detail || e.message))
  }
}

async function deletePool(pool: FactorPool) {
  if (!confirm(`Delete factor pool "${pool.name}"?`)) return
  try {
    await factorsApi.deleteFactorPool(pool.id)
    await loadPools()
  } catch (e: any) {
    alert('Failed to delete: ' + (e?.response?.data?.detail || e.message))
  }
}

function fmtDate(d: string | null) {
  if (!d) return '—'
  return d.slice(5, 16).replace('T', ' ')
}

function goToFactor(name: string) { router.push(`/factor/${encodeURIComponent(name)}`) }
function testPool(pool: FactorPool) {
  router.push({ path: '/factor-backtest', query: { factor_pool: pool.name } })
}

const stats = computed(() => ({
  total: pools.value.length,
  factors: pools.value.reduce((sum, p) => sum + (p.factor_names?.length || 0), 0),
}))
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Factor Pools</h2>
        <span class="stats">{{ stats.total }} pools ({{ stats.factors }} total factors)</span>
      </div>
      <button class="btn btn-primary btn-sm" @click="openCreate">+ New Pool</button>
    </div>

    <div v-if="loading" class="loading">Loading pools...</div>
    <div v-else-if="!pools.length" class="placeholder">
      <p>No factor pools yet.</p>
      <p>Create a pool to group factors for use in Workspaces.</p>
    </div>

    <div class="card table-card" v-else>
      <table class="af pool-table">
        <thead>
          <tr>
            <th style="width:80px">ID</th>
            <th>Name</th>
            <th>Description</th>
            <th>Factors ({{ pools.reduce((s,p) => s + (p.factor_names?.length||0), 0) }})</th>
            <th>Created</th>
            <th style="width:120px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(p, idx) in pools" :key="p.id">
            <td class="id-cell mono">{{ p.id }}</td>
            <td class="name-cell">{{ p.name }}</td>
            <td class="desc-cell">{{ p.description || '—' }}</td>
            <td>
              <div class="factor-tags">
                <span v-for="fname in p.factor_names.slice(0, 6)" :key="fname" class="factor-tag" @click="goToFactor(fname)">{{ fname }}</span>
                <span v-if="p.factor_names.length > 6" class="factor-tag more">+{{ p.factor_names.length - 6 }}</span>
                <span v-if="!p.factor_names.length" class="tag-empty">All factors</span>
              </div>
            </td>
            <td class="date-cell">{{ fmtDate(p.created_at) }}</td>
            <td class="actions-cell">
              <button class="btn btn-xs" @click="testPool(p)">Test</button>
              <button class="btn btn-xs" @click="openEdit(p)">Edit</button>
              <button class="btn btn-xs btn-danger" @click="deletePool(p)">Del</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Create/Edit modal -->
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate = false">
      <div class="modal">
        <h3>{{ editingId ? 'Edit Pool' : 'New Factor Pool' }}</h3>
        <div class="form-group">
          <label>Name</label>
          <input v-model="formName" class="af-input" placeholder="e.g. Momentum Factors, Core 10" />
        </div>
        <div class="form-group">
          <label>Description</label>
          <input v-model="formDesc" class="af-input" placeholder="Optional" />
        </div>
        <div class="form-group">
          <label>Factors (empty = all factors)</label>
          <div class="factor-picker">
            <span class="factor-picker-hint">Selected: {{ formFactors.length || 'All' }}</span>
            <div class="factor-chips">
              <span v-for="fn in allFactorNames" :key="fn"
                    class="chip" :class="{ active: formFactors.includes(fn) }"
                    @click="toggleFactor(fn)">{{ fn }}</span>
            </div>
          </div>
        </div>
        <div class="modal-actions">
          <button class="btn" @click="showCreate = false">Cancel</button>
          <button class="btn btn-primary" @click="savePool" :disabled="!formName.trim()">Save</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }
.header-actions { display: flex; align-items: center; gap: 8px; }

.table-card { overflow-x: auto; }
.pool-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.pool-table th {
  text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600;
  font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border);
}
.pool-table td { padding: 8px; border-bottom: 1px solid var(--border); }
.name-cell { font-weight: 500; }
.desc-cell { color: var(--text2); max-width: 200px; }
.idx-cell { text-align: center; color: var(--text2); font-size: 10px; }
.date-cell { font-size: 10px; color: var(--text2); }
.actions-cell { white-space: nowrap; }

.factor-tags { display: flex; flex-wrap: wrap; gap: 3px; }
.factor-tag { font-size: 9px; padding: 1px 5px; border-radius: 3px; background: var(--hover); color: var(--text2); font-family: var(--mono); cursor: pointer; }
.factor-tag:hover { background: var(--primary); color: white; }
.factor-tag.more { background: var(--primary); color: white; }
.tag-empty { font-size: 10px; color: var(--text2); }

.placeholder { text-align: center; color: var(--text2); padding: 60px; }
.placeholder p { margin: 4px 0; }

/* Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; width: 560px; max-height: 80vh; overflow-y: auto; }
.modal h3 { margin: 0 0 16px; font-size: 16px; }
.form-group { margin-bottom: 14px; }
.form-group label { display: block; font-size: 12px; color: var(--text2); margin-bottom: 4px; }
.af-input { width: 100%; padding: 8px 12px; font-size: 13px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); }

.factor-picker { border: 1px solid var(--border); border-radius: 6px; padding: 10px; background: var(--bg); }
.factor-picker-hint { font-size: 11px; color: var(--text2); margin-bottom: 6px; display: block; }
.factor-chips { display: flex; flex-wrap: wrap; gap: 4px; max-height: 200px; overflow-y: auto; }
.chip { font-size: 10px; padding: 2px 7px; border-radius: 4px; background: var(--card); border: 1px solid var(--border); cursor: pointer; color: var(--text2); font-family: var(--mono); }
.chip.active { background: var(--primary); color: white; border-color: var(--primary); }
.chip:hover { border-color: var(--primary); }

.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 16px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
.btn-danger { background: #dc2626; }

.loading { text-align: center; color: var(--text2); padding: 24px; }
</style>
