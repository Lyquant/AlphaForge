<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import api from '../services/client'

interface Factor {
  id: string
  factor: string
  category: string
  description: string
  status: string
  source: string
  created_at: string | null
}

const router = useRouter()
const factors = ref<Factor[]>([])
const loading = ref(false)
const searchQuery = ref('')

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
      <h2>Factor Registry</h2>
    </div>

    <div class="stats-row">
      <div class="stat-card stat-blue">
        <span class="stat-label">Total</span>
        <span class="stat-value">{{ stats.total }}</span>
      </div>
      <div class="stat-card stat-green">
        <span class="stat-label">Active</span>
        <span class="stat-value">{{ stats.active }}</span>
      </div>
      <div class="stat-card stat-purple">
        <span class="stat-label">Categories</span>
        <span class="stat-value">{{ stats.categories }}</span>
      </div>
    </div>

    <div class="toolbar">
      <input v-model="searchQuery" type="text" class="search-input" placeholder="Search by name, category, description..." />
    </div>

    <div v-if="loading" class="loading">Loading factors...</div>
    <div class="card table-card" v-else>
      <table class="af factor-table">
        <thead>
          <tr>
            <th style="width:80px">ID</th>
            <th>Factor Name</th>
            <th>Category</th>
            <th>Description</th>
            <th>Source</th>
            <th>Created</th>
            <th>Status</th>
            <th style="width:60px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="f in filteredFactors" :key="f.factor" :class="{ inactive: f.status === 'inactive' }">
            <td class="id-cell">{{ f.id }}</td>
            <td class="name-cell">
              <span class="factor-name" @click="router.push(`/factor/${encodeURIComponent(f.factor)}`)">{{ f.factor }}</span>
            </td>
            <td><span class="badge" :class="'cat-' + f.category.toLowerCase().replace(/\s+/g, '-')">{{ f.category }}</span></td>
            <td class="desc-cell" :title="f.description">{{ f.description || '—' }}</td>
            <td><span class="source-tag" :class="'src-' + (f.source || 'manual').toLowerCase()">{{ sourceLabel(f.source) }}</span></td>
            <td class="date-cell">{{ fmtDate(f.created_at) }}</td>
            <td><span class="status-badge" :class="'status-' + f.status" @click="toggleStatus(f.factor)" style="cursor:pointer" :title="'Click to ' + (f.status === 'active' ? 'deactivate' : 'activate')">{{ f.status }}</span></td>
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

.stats-row { display: flex; gap: 12px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 18px; display: flex; flex-direction: column; gap: 4px; }
.stat-label { font-size: 11px; color: var(--text2); }
.stat-value { font-size: 22px; font-weight: 700; }
.stat-blue .stat-value { color: var(--primary); }
.stat-green .stat-value { color: var(--green); }
.stat-purple .stat-value { color: var(--purple); }

.toolbar { margin-bottom: 12px; }
.search-input {
  width: 100%; padding: 8px 12px; font-size: 12px;
  border: 1px solid var(--border); border-radius: 6px; background: var(--card);
}
.search-input:focus { outline: none; border-color: var(--primary); }

.table-card { overflow-x: auto; }
.factor-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.factor-table th {
  text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600;
  font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border);
  position: sticky; top: 0; background: var(--card); z-index: 1;
}

.name-cell { font-family: var(--mono); }
.factor-name { color: var(--primary); font-weight: 500; cursor: pointer; }
.factor-name:hover { text-decoration: underline; }
.desc-cell { max-width: 250px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 10px; color: var(--text2); }
.actions-cell { white-space: nowrap; }
.id-cell { font-size: 10px; color: var(--text2); font-family: var(--mono); }
.date-cell { font-size: 10px; color: var(--text2); }

tr.inactive { opacity: 0.5; }
.status-badge { font-size: 9px; padding: 1px 5px; border-radius: 3px; text-transform: capitalize; }
.status-active { background: #dcfce7; color: #15803d; }
.status-inactive { background: #fee2e2; color: #991b1b; }

.source-tag { font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 500; text-transform: capitalize; }
.src-pipeline { background: #dbeafe; color: #1e40af; }
.src-mining { background: #f3e8ff; color: #7e22ce; }
.src-manual { background: #f3f4f6; color: #4b5563; }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
.loading { text-align: center; color: var(--text2); padding: 24px; }
</style>
