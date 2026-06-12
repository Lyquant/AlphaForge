<script setup lang="ts">
/**
 * Factor Pools — group factors into named collections for backtesting and combination.
 * Bridges Factor Screening → Factor Combination workflow.
 */
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { factorsApi, factorPoolsApi } from '../services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const router = useRouter()

interface FactorPool {
  id: string
  name: string
  description: string
  factor_names: string[]
  created_at: string | null
}

const pools = ref<FactorPool[]>([])
const showCreate = ref(false)
const editingId = ref<string | null>(null)
const formName = ref('')
const formDesc = ref('')
const formFactors = ref<string[]>([])
const formFactorSearch = ref('')
const allFactorNames = ref<string[]>([])
const loading = ref(false)
const searchQuery = ref('')

const filteredPools = computed(() => {
  if (!searchQuery.value) return pools.value
  const q = searchQuery.value.toLowerCase()
  return pools.value.filter(p =>
    p.name.toLowerCase().includes(q) ||
    p.description?.toLowerCase().includes(q) ||
    (p.factor_names || []).some(f => f.toLowerCase().includes(q))
  )
})

const filteredPickerFactors = computed(() => {
  if (!formFactorSearch.value) return allFactorNames.value
  const q = formFactorSearch.value.toLowerCase()
  return allFactorNames.value.filter(f => f.toLowerCase().includes(q))
})

onMounted(async () => { await loadPools(); await loadAllFactors() })

async function loadPools() {
  loading.value = true
  try {
    const resp = await factorPoolsApi.list()
    pools.value = (resp as any).pools || []
  } catch (e) { console.error('Failed to load factor pools:', e) }
  finally { loading.value = false }
}

async function loadAllFactors() {
  try {
    const resp = await factorsApi.list(200)
    allFactorNames.value = ((resp as any).factors || []).map((f: any) => f.factor)
  } catch(_e) { allFactorNames.value = [] }
}

function openCreate() {
  showCreate.value = true
  editingId.value = null
  formName.value = ''
  formDesc.value = ''
  formFactors.value = []
  formFactorSearch.value = ''
}

function openEdit(pool: FactorPool) {
  showCreate.value = true
  editingId.value = pool.id
  formName.value = pool.name
  formDesc.value = pool.description
  formFactors.value = pool.factor_names || []
  formFactorSearch.value = ''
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
      await factorPoolsApi.update(editingId.value, {
        name: formName.value, description: formDesc.value, factor_names: formFactors.value,
      })
    } else {
      await factorPoolsApi.create({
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
    await factorPoolsApi.delete(pool.id)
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

function backtestPool(pool: FactorPool) {
  // Navigate to factor backtest with this pool pre-selected
  router.push({ path: '/factor-group-backtest', query: { factor_pool: pool.name } })
}

function createStrategyFromPool(pool: FactorPool) {
  // Navigate to strategy creation with pool factors pre-selected
  if (pool.factor_names.length > 0) {
    router.push({ path: '/factor-strategies', query: { factors: pool.factor_names.join(',') } })
  } else {
    router.push('/factor-combination')
  }
}

function runCombinationFromPool(pool: FactorPool) {
  // Navigate to combination with pool factors pre-selected
  if (pool.factor_names.length > 0) {
    router.push({ path: '/factor-combination', query: { factors: pool.factor_names.join(',') } })
  } else {
    router.push('/factor-combination')
  }
}

function runRiskFromPool(pool: FactorPool) {
  // Navigate to risk analysis for batch WF on pool factors
  router.push({ path: '/factor-risk', query: { pool: pool.name } })
}

const stats = computed(() => ({
  total: pools.value.length,
  factors: pools.value.reduce((sum, p) => sum + (p.factor_names?.length || 0), 0),
}))
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Factor Pools</h2>
        <span class="stats">{{ stats.total }} pools ({{ stats.factors }} total factors)</span>
      </div>
      <button class="btn btn-sm" @click="router.push('/factor-screening')" title="Factor Screening">Screening</button>
      <button class="btn btn-primary btn-sm" @click="openCreate">+ New Pool</button>
    </div>

    <div class="desc">
      Factor pools group related factors together for batch backtesting and strategy creation.
      Create pools by strategy theme (e.g. "Momentum Factors") or quality tier ("Core 10").
    </div>

    <div v-if="loading" class="loading">Loading pools...</div>
    <div v-else-if="!pools.length" class="placeholder">
      <p>No factor pools yet.</p>
      <p>Create a pool to group factors for batch backtesting and strategy creation.</p>
      <button class="btn btn-primary btn-sm" style="margin-top: 12px;" @click="openCreate">Create First Pool</button>
    </div>

    <div v-else>
      <div class="toolbar">
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search pools or factors..." />
        <span class="pool-count">{{ filteredPools.length }} pool{{ filteredPools.length !== 1 ? 's' : '' }}</span>
      </div>
      <div class="card table-card">
        <table class="af pool-table">
          <thead>
            <tr>
              <th style="width:80px">ID</th>
              <th>Name</th>
              <th>Description</th>
              <th>Factors</th>
              <th>Created</th>
              <th style="width:180px">Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="p in filteredPools" :key="p.id">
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
              <button class="btn btn-xs btn-combination" @click="runCombinationFromPool(p)" title="Run combination from pool factors">🔗 Combine</button>
              <button class="btn btn-xs btn-risk" @click="runRiskFromPool(p)" title="Run risk analysis / walk-forward">🛡️ WF</button>
              <button class="btn btn-xs btn-outline" @click="backtestPool(p)" title="Batch backtest pool">Backtest</button>
              <button class="btn btn-xs" @click="openEdit(p)">Edit</button>
              <button class="btn btn-xs btn-danger" @click="deletePool(p)">Del</button>
            </td>
          </tr>
          </tbody>
        </table>
      </div>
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
            <input v-model="formFactorSearch" class="picker-search" placeholder="Search factors..." />
            <div class="factor-chips">
              <span v-for="fn in filteredPickerFactors" :key="fn"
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
.desc { font-size: 12px; color: var(--text2); margin-bottom: 16px; max-width: 600px; }

.toolbar { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
.search-input { flex: 1; padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }
.pool-count { font-size: 11px; color: var(--text2); }

.table-card { overflow-x: auto; }
.pool-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.pool-table th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.pool-table td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.id-cell { font-family: var(--mono); font-size: 10px; color: var(--text2); }
.name-cell { font-weight: 500; color: var(--primary); max-width: 150px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.desc-cell { max-width: 200px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.date-cell { font-size: 10px; color: var(--text2); white-space: nowrap; }
.actions-cell { text-align: right; white-space: nowrap; }

.factor-tags { display: flex; flex-wrap: wrap; gap: 3px; }
.factor-tag { font-size: 9px; padding: 1px 5px; border-radius: 3px; background: var(--hover); font-family: var(--mono); cursor: pointer; }
.factor-tag:hover { background: var(--primary); color: white; }
.factor-tag.more { background: var(--selected-bg); }
.tag-empty { font-size: 10px; color: var(--text2); font-style: italic; }

/* Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.5); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; width: 480px; max-width: 90vw; max-height: 80vh; overflow-y: auto; }
.modal h3 { margin: 0 0 16px; font-size: 16px; }
.form-group { margin-bottom: 14px; }
.form-group label { display: block; font-size: 12px; color: var(--text2); margin-bottom: 4px; }
.af-input { width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.af-input:focus { outline: none; border-color: var(--primary); }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 16px; }

/* Factor picker */
.factor-picker { margin-top: 4px; }
.factor-picker-hint { font-size: 11px; color: var(--text2); display: block; margin-bottom: 6px; }
.picker-search { width: 100%; padding: 4px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--card); color: var(--text); font-size: 11px; margin-bottom: 6px; box-sizing: border-box; }
.picker-search:focus { outline: none; border-color: var(--primary); }
.factor-chips { display: flex; flex-wrap: wrap; gap: 4px; max-height: 180px; overflow-y: auto; padding: 6px; background: var(--bg); border-radius: 6px; }
.chip { font-size: 10px; padding: 2px 8px; border-radius: 12px; background: var(--card); cursor: pointer; border: 1px solid var(--border); font-family: var(--mono); }
.chip:hover { border-color: var(--primary); }
.chip.active { background: var(--primary); color: white; border-color: var(--primary); }

/* Buttons */
.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: var(--primary); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; }
.btn-xs.btn-outline { background: transparent; border: 1px solid var(--border); color: var(--text2); }
.btn-xs.btn-outline:hover { border-color: var(--primary); color: var(--primary); }
.btn-xs.btn-combination { background: #7c3aed; color: white; }
.btn-xs.btn-combination:hover { background: #6d28d9; }
.btn-xs.btn-risk { background: #059669; color: white; }
.btn-xs.btn-risk:hover { background: #047857; }
.btn-danger { background: #dc2626; color: white; }

.placeholder { text-align: center; padding: 60px; color: var(--text2); }
.loading { text-align: center; padding: 40px; color: var(--text2); }
</style>
