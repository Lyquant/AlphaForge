<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { catalogApi } from '@/services/data'

interface DataAsset {
  symbol: string
  type: string
  start_date: string
  end_date: string
  records: number
  size_mb: number
  status: string
}

const assets = ref<DataAsset[]>([])
const catalogLoading = ref(false)
const searchQuery = ref('')
const typeFilter = ref('daily')
const page = ref(0)
const totalSymbols = ref(0)
const PAGE_SIZE = 50

const summary = ref<Record<string, { symbols: number; records: number; start_date: string; end_date: string }>>({
  daily: { symbols: 0, records: 0, start_date: '', end_date: '' },
  minute: { symbols: 0, records: 0, start_date: '', end_date: '' },
  tick: { symbols: 0, records: 0, start_date: '', end_date: '' },
})

const totalPages = computed(() => Math.max(1, Math.ceil(totalSymbols.value / PAGE_SIZE)))
const allPeriods = [
  { value: 'daily', label: 'Daily' },
  { value: 'minute', label: 'Minute' },
  { value: 'tick', label: 'Tick' },
]

// filteredAssets only filters by searchQuery since type-specific data comes from API
const filteredAssets = computed(() => {
  if (!searchQuery.value) return assets.value
  const q = searchQuery.value.toLowerCase()
  return assets.value.filter(a => a.symbol.toLowerCase().includes(q))
})

const activeType = computed(() => typeFilter.value || 'daily')
const activeData = computed(() => summary.value[activeType.value] || {})

const metricCards = computed(() => [
  { label: 'Symbols', value: (activeData.value.symbols || 0).toLocaleString(), detail: 'stocks' },
  { label: 'Records', value: (activeData.value.records || 0).toLocaleString(), detail: 'bars' },
  { label: 'From', value: fmtDate(activeData.value.start_date), detail: activeType.value },
  { label: 'To', value: fmtDate(activeData.value.end_date), detail: activeType.value },
])

function getExchange(symbol: string) {
  if (symbol.endsWith('.SH')) return 'SH'
  if (symbol.endsWith('.SZ')) return 'SZ'
  return '-'
}

function fmtDate(d: string) {
  if (!d) return '-'
  return d.slice(0, 10)
}

function fmtDt(d: string, type: string) {
  if (!d) return '-'
  if (type === 'daily') return d.slice(0, 10)
  return d.slice(0, 16).replace('T', ' ')  // show YYYY-MM-DD HH:MM
}

function goToPage(p: number) {
  if (p < 0 || p >= totalPages.value) return
  page.value = p
  loadCatalog()
}

async function loadCatalog() {
  catalogLoading.value = true
  try {
    const res = await catalogApi.list(page.value * PAGE_SIZE, PAGE_SIZE, typeFilter.value)
    assets.value = res.assets || []
    totalSymbols.value = res.total || 0
    if (res.summary) summary.value = res.summary
  } catch(_e) {
    assets.value = []
    totalSymbols.value = 0
  } finally {
    catalogLoading.value = false
  }
}

function freqBadgeClass(f: string) {
  return { daily: 'blue', minute: 'purple', tick: 'orange' }[f] || 'grey'
}

// Watch type filter: reset page and reload
function onTypeChange(event: Event) {
  const newType = (event.target as HTMLSelectElement).value
  typeFilter.value = newType
  page.value = 0
  assets.value = []       // clear stale data immediately
  catalogLoading.value = true
  loadCatalog()
}

onMounted(() => { loadCatalog() })
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Data Overview</h2>
    </div>

    <!-- Stats + Browser -->
    <div class="section-header">
      <h3>Data Browser</h3>
      <div class="toolbar-right">
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search symbol..." />
        <select :value="typeFilter" class="select-sm" @change="onTypeChange">
          <option v-for="p in allPeriods" :key="p.value" :value="p.value">{{ p.label }}</option>
        </select>
        <button class="btn btn-xs btn-ghost" @click="loadCatalog()">Refresh</button>
      </div>
    </div>

    <div class="stats-row">
      <div v-for="m in metricCards" :key="m.label" class="stat-card" :class="`stat-${activeType}`">
        <span class="stat-label">{{ m.label }}</span>
        <span class="stat-value">{{ m.value }}</span>
        <span class="stat-detail">{{ m.detail }}</span>
      </div>
    </div>

    <div v-if="catalogLoading" class="loading-state">Loading catalog...</div>
    <div v-else-if="filteredAssets.length === 0" class="empty-state">No data found.</div>
    <div v-else class="card table-card">
      <table class="af asset-table">
        <thead>
          <tr>
            <th>Symbol</th>
            <th>Type</th>
            <th>Exchange</th>
            <th>Start</th>
            <th>End</th>
            <th>Records</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="a in filteredAssets" :key="a.symbol + ':' + a.type">
            <td class="code-cell">
              <router-link :to="`/data-overview/${a.symbol}`" class="symbol-link">{{ a.symbol }}</router-link>
            </td>
            <td><span class="badge" :class="freqBadgeClass(a.type)">{{ a.type }}</span></td>
            <td>{{ getExchange(a.symbol) }}</td>
            <td class="date-cell">{{ fmtDt(a.start_date, a.type) }}</td>
            <td class="date-cell">{{ fmtDt(a.end_date, a.type) }}</td>
            <td class="number-cell">{{ a.records?.toLocaleString() || 0 }}</td>
            <td><span class="badge green">{{ a.status }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="!catalogLoading && totalSymbols > 0" class="pagination">
      <button class="btn btn-sm" :disabled="page === 0" @click="goToPage(0)">First</button>
      <button class="btn btn-sm" :disabled="page === 0" @click="goToPage(page - 1)">Prev</button>
      <span class="page-info">Page {{ page + 1 }} / {{ totalPages }} ({{ totalSymbols.toLocaleString() }} symbols)</span>
      <button class="btn btn-sm" :disabled="page >= totalPages - 1" @click="goToPage(page + 1)">Next</button>
      <button class="btn btn-sm" :disabled="page >= totalPages - 1" @click="goToPage(totalPages - 1)">Last</button>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.section-header { display: flex; justify-content: space-between; align-items: center; margin: 0 0 12px; }
.section-header h3 { margin: 0; font-size: 14px; font-weight: 600; }
.toolbar-right { display: flex; gap: 8px; align-items: center; }

.stats-row { display: flex; gap: 12px; margin-bottom: 14px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px 16px; display: flex; flex-direction: column; gap: 2px; }
.stat-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.stat-value { font-size: 20px; font-weight: 700; }
.stat-detail { font-size: 10px; color: var(--text2); }
.stat-daily .stat-value { color: #3b82f6; }
.stat-minute .stat-value { color: #8b5cf6; }
.stat-tick .stat-value { color: #d97706; }

.table-card { overflow-x: auto; }
.asset-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.asset-table th { text-align: left; padding: 7px 6px; color: var(--text2); font-weight: 600; font-size: 9px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.asset-table td { padding: 6px 6px; border-bottom: 1px solid var(--border); }
.asset-table tr:hover td { background: var(--hover); }
.code-cell { font-family: var(--mono); color: var(--primary); }
.symbol-link { color: var(--primary); text-decoration: none; cursor: pointer; }
.symbol-link:hover { text-decoration: underline; color: #1d4ed8; }
.date-cell { color: var(--text2); font-size: 11px; }
.number-cell { font-family: var(--mono); }

.search-input { width: 180px; padding: 5px 10px; font-size: 11px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); }
.search-input:focus { outline: none; border-color: var(--primary); }
.select-sm { padding: 5px 8px; font-size: 11px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }

.loading-state, .empty-state { padding: 40px; text-align: center; color: var(--text2); font-size: 13px; }

.pagination { display: flex; align-items: center; justify-content: center; gap: 8px; margin-top: 12px; padding: 8px 0; }
.page-info { font-size: 11px; color: var(--text2); }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }
.badge.blue { background: #dbeafe; color: #1e40af; }
.badge.purple { background: #ede9fe; color: #6d28d9; }
.badge.orange { background: #ffedd5; color: #c2410c; }
.badge.green { background: #d1fae5; color: #065f46; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }

.btn { padding: 5px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); cursor: pointer; }
.btn-sm { padding: 4px 10px; font-size: 11px; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
.btn-ghost { background: none; border: none; color: var(--primary, #409EFF); font-size: 10px; padding: 2px 4px; cursor: pointer; }
.btn-ghost:hover { text-decoration: underline; }
</style>
