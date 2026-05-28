<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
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

const route = useRoute()
const router = useRouter()
const poolId = computed(() => route.params.id as string)

const pool = ref<Pool | null>(null)
const searchQuery = ref('')
const loading = ref(false)

const filteredSymbols = computed(() => {
  if (!searchQuery.value) return pool.value?.symbols || []
  const q = searchQuery.value.toLowerCase()
  return (pool.value?.symbols || []).filter(s => s.toLowerCase().includes(q))
})

const typeLabel = (t: string) => ({ manual: 'Manual', index: 'Index', sector: 'Sector' }[t] || t)
const typeBadge = (t: string) => ({ manual: 'blue', index: 'purple', sector: 'green' }[t] || 'blue')

async function fetchData() {
  loading.value = true
  try {
    const res = await poolsApi.get(poolId.value)
    pool.value = res as any
  } catch {
    pool.value = null
  } finally {
    loading.value = false
  }
}

function goBack() {
  router.push('/data-pools')
}

function fmtDate(d: string) {
  if (!d) return '-'
  return d.slice(0, 19)
}

onMounted(fetchData)
onUnmounted(() => { pool.value = null })
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Stock Pool: {{ pool?.name || poolId }}</h2>
      <div class="header-actions">
        <router-link to="/data-pools" class="btn btn-sm">← Back to Pools</router-link>
      </div>
    </div>

    <!-- Pool info -->
    <div class="info-bar" v-if="pool">
      <div class="stat-card">
        <span class="stat-label">Type</span>
        <span class="stat-value">
          <span class="badge" :class="typeBadge(pool.pool_type)">{{ typeLabel(pool.pool_type) }}</span>
        </span>
      </div>
      <div class="stat-card">
        <span class="stat-label">Description</span>
        <span class="stat-value" style="font-size:13px;font-weight:400">{{ pool.description || '—' }}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">Symbols</span>
        <span class="stat-value mono">{{ pool.symbol_count }}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">Created</span>
        <span class="stat-value mono" style="font-size:12px">{{ fmtDate(pool.created_at) }}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">Updated</span>
        <span class="stat-value mono" style="font-size:12px">{{ fmtDate(pool.updated_at) }}</span>
      </div>
    </div>
    <div v-else class="empty">No pool data.</div>

    <!-- Symbol table -->
    <div class="toolbar">
      <div class="toolbar-left">
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search symbols..." />
      </div>
      <span class="count-label">{{ filteredSymbols.length }} symbols</span>
    </div>

    <div class="card table-card">
      <h4>Symbols</h4>
      <table class="af" v-if="filteredSymbols.length">
        <thead>
          <tr>
            <th style="width:60px">#</th>
            <th>Symbol</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(sym, idx) in filteredSymbols" :key="sym">
            <td class="mono">{{ idx + 1 }}</td>
            <td class="mono">{{ sym }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty">No symbols in this pool</p>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.page-header h2 { margin: 0; font-size: 18px; }
.header-actions { display: flex; align-items: center; gap: 12px; }

.info-bar { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 10px; margin-bottom: 16px; }
.stat-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 10px; display: flex; flex-direction: column; gap: 2px; }
.stat-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.stat-value { font-size: 16px; font-weight: 700; }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }
.badge.blue { background: #dbeafe; color: #1e40af; }
.badge.purple { background: #ede9fe; color: #6d28d9; }
.badge.green { background: #d1fae5; color: #065f46; }

.toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.toolbar-left { display: flex; gap: 8px; }
.search-input { width: 220px; padding: 6px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); }
.search-input:focus { outline: none; border-color: var(--primary); }
.count-label { font-size: 11px; color: var(--text2); }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.table-card { margin-bottom: 16px; }
.table-card h4 { margin: 0; padding: 8px 10px; font-size: 10px; text-transform: uppercase; color: var(--text2); border-bottom: 1px solid var(--border); }
.af { width: 100%; border-collapse: collapse; font-size: 11px; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); position: sticky; top: 0; background: var(--card); z-index: 1; }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.af tbody tr:hover td { background: var(--hover); }

.mono { font-family: monospace; }
.empty { color: var(--text2); text-align: center; padding: 20px; font-size: 12px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; text-decoration: none; }
.btn:hover { opacity: 0.85; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
</style>
