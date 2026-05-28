<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import api from '../services/client'
import { factorsApi } from '../services/factors'
import { computingId, progressState } from '../composables/useWorkspaceCompute'

interface Factor {
  id: string; factor: string; category: string; description: string
  status: string; source: string; created_at: string | null
}

const router = useRouter()
const factors = ref<Factor[]>([])
const loading = ref(false)
const searchQuery = ref('')
const computing = ref(false)
const computeLibId = ref('')
const computeProgress = ref(0)
const computeMsg = ref('')

onMounted(async () => { await loadFactors() })

async function loadFactors() {
  loading.value = true
  try {
    const resp = await api.get('/factor/', { params: { limit: 200 } }) as any
    factors.value = (resp.factors || []) as Factor[]
  } catch (e) {
    console.error('Failed to load factors:', e)
    factors.value = []
  } finally { loading.value = false }
}

const filteredFactors = computed(() => {
  let result = [...factors.value]
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    result = result.filter(f =>
      f.factor.toLowerCase().includes(q) ||
      f.category.toLowerCase().includes(q) ||
      f.description.toLowerCase().includes(q)
    )
  }
  return result
})

const stats = computed(() => {
  const all = factors.value
  if (!all.length) return { total: 0, active: 0, categories: 0 }
  return {
    total: all.length,
    active: all.filter(f => f.status === 'active').length,
    categories: new Set(all.map(f => f.category)).size,
  }
})

async function startComputeAll() {
  computing.value = true
  computeProgress.value = 0
  computeMsg.value = 'Starting...'
  try {
    const resp = await factorsApi.computeAll() as any
    if (resp.status === 'already_running') {
      computeMsg.value = 'Already running'
      return
    }
    computeLibId.value = resp.library_id
    // Poll for progress
    const poll = setInterval(async () => {
      try {
        const p = await factorsApi.computeLibraryProgress(computeLibId.value) as any
        computeProgress.value = p.progress || 0
        computeMsg.value = p.status_msg || ''
        if (p.status === 'completed' || p.status === 'failed') {
          clearInterval(poll)
          computing.value = false
          if (p.status === 'completed') {
            await loadFactors()
          }
        }
      } catch { clearInterval(poll); computing.value = false }
    }, 2000)
  } catch (e: any) {
    computing.value = false
    computeMsg.value = e?.response?.data?.detail || 'Failed'
  }
}

function copyToClipboard(name: string) { navigator.clipboard.writeText(name) }

function sourceLabel(s: string) {
  const map: Record<string, string> = { pipeline: 'Pipeline', mining: 'Mining', manual: 'Manual' }
  return map[s] || s || '—'
}

function fmtDate(d: string | null) {
  if (!d) return '—'
  return d.slice(5, 16).replace('T', ' ')
}

async function toggleStatus(factor: string) {
  const f = factors.value.find(x => x.factor === factor)
  if (!f) return
  const next = f.status === 'active' ? 'inactive' : 'active'
  try {
    await api.patch(`/factor/status/${factor}`, { status: next })
    f.status = next
  } catch (e) { console.error('toggle status failed:', e) }
}
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Factor Registry</h2>
        <span class="stats">{{ stats.total }} factors ({{ stats.active }} active, {{ stats.categories }} categories)</span>
      </div>
      <div class="header-actions">
        <button v-if="!computing" class="btn btn-primary btn-sm" @click="startComputeAll">⚡ Compute All</button>
        <div v-else class="compute-badge">
          <span class="spinner"></span>
          {{ computeMsg || 'Computing...' }}
        </div>
      </div>
    </div>

    <!-- Compute progress -->
    <div v-if="computing" class="progress-bar-compact">
      <div class="progress-fill" :style="{ width: computeProgress + '%' }"></div>
      <span class="progress-pct">{{ computeProgress }}%</span>
    </div>

    <div class="toolbar">
      <input v-model="searchQuery" type="text" class="search-input" placeholder="Search factors..." />
    </div>

    <div v-if="loading" class="loading">Loading...</div>
    <div v-else class="card table-card">
      <table class="af factor-table">
        <thead>
          <tr>
            <th>ID</th>
            <th>Factor Name</th>
            <th>Category</th>
            <th>Source</th>
            <th>Status</th>
            <th>Created</th>
            <th style="width:60px"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="f in filteredFactors" :key="f.factor">
            <td class="id-cell mono">{{ f.id }}</td>
            <td class="name-cell">
              <span class="factor-name" @click="router.push(`/factor/${encodeURIComponent(f.factor)}`)">{{ f.factor }}</span>
            </td>
            <td><span class="badge" :class="'cat-' + f.category.toLowerCase().replace(/\s+/g, '-')">{{ f.category }}</span></td>
            <td><span class="source-tag" :class="'src-' + (f.source || 'manual').toLowerCase()">{{ sourceLabel(f.source) }}</span></td>
            <td><span class="status-badge" :class="'status-' + f.status" @click="toggleStatus(f.factor)" style="cursor:pointer" :title="'Click to ' + (f.status === 'active' ? 'deactivate' : 'activate')">{{ f.status }}</span></td>
            <td class="date-cell">{{ fmtDate(f.created_at) }}</td>
            <td class="actions-cell" @click.stop>
              <button class="btn btn-xs" @click="copyToClipboard(f.factor)" title="Copy">Copy</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }
.header-actions { display: flex; align-items: center; gap: 8px; }
.compute-badge { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--primary); font-weight: 600; }
.spinner { display: inline-block; width: 14px; height: 14px; border: 2px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

.progress-bar-compact { display: flex; align-items: center; gap: 8px; height: 8px; background: var(--hover); border-radius: 4px; overflow: hidden; margin-bottom: 12px; }
.progress-fill { height: 100%; background: var(--primary); border-radius: 4px; transition: width 0.5s ease; }
.progress-pct { font-size: 11px; font-weight: 600; color: var(--primary); min-width: 32px; }

.toolbar { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
.search-input { flex: 1; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; }
.table-card { overflow-x: auto; }
.factor-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.factor-table th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.factor-table td { padding: 6px 8px; border-bottom: 1px solid var(--border); }

.id-cell { font-family: var(--mono); font-size: 10px; }
.name-cell { max-width: 200px; }
.factor-name { color: var(--primary); cursor: pointer; text-decoration: none; font-weight: 500; }
.factor-name:hover { text-decoration: underline; }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }
.source-tag { font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 500; }
.status-badge { font-size: 9px; padding: 1px 5px; border-radius: 3px; text-transform: capitalize; }
.status-active { background: #dcfce7; color: #15803d; }
.status-inactive { background: #fee2e2; color: #991b1b; }

.src-pipeline { background: #dbeafe; color: #1e40af; }
.src-mining { background: #f3e8ff; color: #7e22ce; }
.src-manual { background: #f3f4f6; color: #4b5563; }

.date-cell { font-size: 10px; color: var(--text2); }
.actions-cell { text-align: right; }
.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; }

.loading { text-align: center; color: var(--text2); padding: 30px; }
</style>
