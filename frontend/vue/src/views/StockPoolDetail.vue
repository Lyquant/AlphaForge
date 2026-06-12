<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { poolsApi } from '@/services/data'
import type { Pool } from '@/types'

const route = useRoute()
const router = useRouter()
const poolId = computed(() => route.params.id as string)

const pool = ref<Pool | null>(null)
const searchQuery = ref('')
const loading = ref(false)
const newSymbolInput = ref('')
const symbolPage = ref(0)
const PAGE_SIZE = 50

const filteredSymbols = computed(() => {
  if (!searchQuery.value) return pool.value?.symbols || []
  const q = searchQuery.value.toLowerCase()
  return (pool.value?.symbols || []).filter(s => s.toLowerCase().includes(q))
})

const totalPages = computed(() => Math.max(1, Math.ceil(filteredSymbols.value.length / PAGE_SIZE)))
const pageSymbols = computed(() => {
  const start = symbolPage.value * PAGE_SIZE
  return filteredSymbols.value.slice(start, start + PAGE_SIZE)
})

const typeLabel = (t: string) => ({ manual: 'Manual', index: 'Index', sector: 'Sector' }[t] || t)
const typeBadge = (t: string) => ({ manual: 'blue', index: 'purple', sector: 'green' }[t] || 'blue')

async function fetchData() {
  loading.value = true
  try {
    const res = await poolsApi.get(poolId.value)
    pool.value = res as any
  } catch(_e) {
    pool.value = null
  } finally {
    loading.value = false
  }
}

async function addSymbols() {
  const symbols = newSymbolInput.value.split(/[\s,]+/).map(s => s.trim()).filter(Boolean)
  if (!symbols.length || !pool.value) return
  try {
    await poolsApi.addSymbols(pool.value.id, symbols)
    newSymbolInput.value = ''
    await fetchData()
  } catch (e: any) { alert(e.response?.data?.detail || 'Failed to add symbols') }
}

async function removeSymbol(symbol: string) {
  if (!pool.value) return
  try {
    await poolsApi.removeSymbol(pool.value.id, symbol)
    await fetchData()
  } catch (e: any) { alert(e.response?.data?.detail || 'Failed to remove symbol') }
}

function goToPage(p: number) {
  if (p < 0 || p >= totalPages.value) return
  symbolPage.value = p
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

    <div v-if="pool" class="add-symbols">
      <input v-model="newSymbolInput" class="symbol-input" placeholder="Enter symbols (space or comma separated)" @keydown.enter="addSymbols" />
      <button class="btn btn-sm btn-primary" @click="addSymbols">Add</button>
    </div>

    <div class="card table-card">
      <table class="af" v-if="pageSymbols.length">
        <thead>
          <tr>
            <th style="width:60px">#</th>
            <th>Symbol</th>
            <th style="width:80px">Action</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(sym, idx) in pageSymbols" :key="sym">
            <td class="mono">{{ symbolPage * PAGE_SIZE + idx + 1 }}</td>
            <td class="mono">{{ sym }}</td>
            <td class="actions-cell">
              <button class="btn btn-xs btn-danger" @click="removeSymbol(sym)">Remove</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty">No symbols in this pool</p>

      <!-- Pagination -->
      <div v-if="totalPages > 1" class="pagination">
        <button class="btn btn-sm" :disabled="symbolPage === 0" @click="goToPage(0)">First</button>
        <button class="btn btn-sm" :disabled="symbolPage === 0" @click="goToPage(symbolPage - 1)">Prev</button>
        <span class="page-info">Page {{ symbolPage + 1 }} / {{ totalPages }}</span>
        <button class="btn btn-sm" :disabled="symbolPage >= totalPages - 1" @click="goToPage(symbolPage + 1)">Next</button>
        <button class="btn btn-sm" :disabled="symbolPage >= totalPages - 1" @click="goToPage(totalPages - 1)">Last</button>
      </div>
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

.add-symbols { display: flex; gap: 8px; margin-bottom: 12px; }
.symbol-input { flex: 1; padding: 6px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); font-family: var(--mono); }
.symbol-input:focus { outline: none; border-color: var(--primary); }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.table-card { margin-bottom: 16px; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); position: sticky; top: 0; background: var(--card); z-index: 1; }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.af tbody tr:hover td { background: var(--hover); }

.mono { font-family: monospace; }
.empty { color: var(--text2); text-align: center; padding: 20px; font-size: 12px; }
.actions-cell { white-space: nowrap; }

.pagination { display: flex; align-items: center; justify-content: center; gap: 8px; padding: 8px 12px; border-top: 1px solid var(--border); }
.page-info { font-size: 11px; color: var(--text2); }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; text-decoration: none; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: #409EFF; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
.btn-danger { background: #dc2626; }
</style>
