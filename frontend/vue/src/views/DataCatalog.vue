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
  status: 'ready' | 'updating' | 'missing'
}

interface CatalogStats {
  daily: { symbols: number; records: number; start_date: string; end_date: string; periods: string[] }
  minute: { symbols: number; records: number; start_date: string; end_date: string; periods: string[] }
  tick: { symbols: number; records: number; start_date: string; end_date: string; available: boolean }
  storage_gb: number
  total_symbols: number
}

const assets = ref<DataAsset[]>([])
const stats = ref<CatalogStats | null>(null)
const loading = ref(false)
const searchQuery = ref('')
const typeFilter = ref('daily_1d')

// QMT-supported periods mapped to catalog type format
const allPeriods: { value: string; label: string }[] = [
  { value: 'daily_1d', label: 'Daily (1d)' },
  { value: 'minute_1m', label: '1 Min' },
  { value: 'minute_5m', label: '5 Min' },
  { value: 'minute_15m', label: '15 Min' },
  { value: 'minute_30m', label: '30 Min' },
  { value: 'minute_60m', label: '60 Min' },
  { value: 'tick', label: 'Tick' },
]

// Show all QMT-supported periods regardless of data availability
const availablePeriods = computed(() => {
  return allPeriods
})

async function loadCatalog() {
  loading.value = true
  try {
    const res = await catalogApi.list()
    assets.value = res.assets || []
  } catch {
    assets.value = []
  } finally {
    loading.value = false
  }
}

async function loadStats() {
  try {
    const resp = await catalogApi.stats()
    stats.value = (resp as any) as CatalogStats
  } catch {
    stats.value = null
  }
}

const filteredAssets = computed(() => {
  let result = [...assets.value]
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    result = result.filter(a => a.symbol.toLowerCase().includes(q))
  }
  if (typeFilter.value) result = result.filter(a => a.type === typeFilter.value)
  return result
})

function formatType(t: string) {
  if (t === 'daily_1d') return 'Daily'
  if (t.startsWith('minute_')) return t.replace('minute_', '')
  if (t === 'tick') return 'Tick'
  return t
}

function getTypeBadge(type: string) {
  if (type === 'tick') return 'green'
  return type.startsWith('daily') ? 'blue' : 'purple'
}

function getExchange(symbol: string) {
  if (symbol.endsWith('.SH')) return 'SH'
  if (symbol.endsWith('.SZ')) return 'SZ'
  return '-'
}

function fmtDate(d: string) {
  if (!d) return '-'
  return d.slice(0, 10)
}

onMounted(async () => { loadCatalog(); loadStats() })
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Data Catalog</h2>
      <button class="btn btn-sm" @click="loadCatalog(); loadStats()">Refresh</button>
    </div>

    <!-- Stats Cards -->
    <div v-if="stats" class="stats-row">
      <div class="stat-card stat-blue">
        <span class="stat-label">Symbols</span>
        <span class="stat-value">{{ stats.total_symbols }}</span>
        <span class="stat-detail">Total unique symbols</span>
      </div>
      <div class="stat-card stat-green">
        <span class="stat-label">Daily</span>
        <span class="stat-value">{{ stats.daily.records.toLocaleString() }}</span>
        <span class="stat-detail">{{ stats.daily.symbols }} symbols · {{ fmtDate(stats.daily.start_date) }} ~ {{ fmtDate(stats.daily.end_date) }}</span>
      </div>
      <div class="stat-card stat-purple">
        <span class="stat-label">Minute</span>
        <span class="stat-value">{{ stats.minute.records.toLocaleString() }}</span>
        <span class="stat-detail">{{ stats.minute.symbols }} symbols · {{ fmtDate(stats.minute.start_date) }} ~ {{ fmtDate(stats.minute.end_date) }}</span>
      </div>
      <div class="stat-card stat-teal">
        <span class="stat-label">Tick</span>
        <span class="stat-value">{{ stats.tick.records.toLocaleString() }}</span>
        <span class="stat-detail">{{ stats.tick.symbols }} symbols · {{ fmtDate(stats.tick.start_date) }} ~ {{ fmtDate(stats.tick.end_date) }}</span>
      </div>
      <div class="stat-card stat-orange">
        <span class="stat-label">Storage</span>
        <span class="stat-value">{{ stats.storage_gb }} GB</span>
        <span class="stat-detail">PostgreSQL</span>
      </div>
    </div>

    <!-- Toolbar -->
    <div class="toolbar">
      <div class="toolbar-left">
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search by symbol..." />
        <select v-model="typeFilter" class="select-sm">
          <option v-for="p in availablePeriods" :key="p.value" :value="p.value">{{ p.label }}</option>
        </select>
      </div>
    </div>

    <div v-if="loading" class="loading-state">Loading catalog...</div>

    <div v-else-if="filteredAssets.length === 0" class="empty-state">
      No data assets found. Sync data from a source first.
    </div>

    <div v-else class="card table-card">
      <table class="af asset-table">
        <thead>
          <tr>
            <th>Symbol</th>
            <th>Type</th>
            <th>Exchange</th>
            <th>Start Date</th>
            <th>End Date</th>
            <th>Records</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="a in filteredAssets" :key="a.symbol + ':' + a.type">
            <td class="code-cell">{{ a.symbol }}</td>
            <td><span class="badge" :class="getTypeBadge(a.type)">{{ formatType(a.type) }}</span></td>
            <td>{{ getExchange(a.symbol) }}</td>
            <td class="date-cell">{{ a.start_date || '-' }}</td>
            <td class="date-cell">{{ a.end_date || '-' }}</td>
            <td class="number-cell">{{ a.records.toLocaleString() }}</td>
            <td><span class="badge green">{{ a.status }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.page-header h2 { margin: 0; font-size: 18px; }

.stats-row { display: flex; gap: 12px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 18px; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.stat-label { font-size: 11px; color: var(--text2); font-weight: 500; }
.stat-value { font-size: 22px; font-weight: 700; }
.stat-detail { font-size: 10px; color: var(--text2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.stat-blue .stat-value { color: var(--primary); }
.stat-green .stat-value { color: var(--green); }
.stat-purple .stat-value { color: var(--purple); }
.stat-teal .stat-value { color: var(--teal); }
.stat-orange .stat-value { color: var(--amber); }

.toolbar { display: flex; justify-content: space-between; margin-bottom: 12px; }
.toolbar-left { display: flex; gap: 8px; }
.search-input { width: 220px; padding: 6px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); }
.search-input:focus { outline: none; border-color: var(--primary); }
.select-sm { padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }

.table-card { overflow-x: auto; }
.asset-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.asset-table th { text-align: left; padding: 7px 6px; color: var(--text2); font-weight: 600; font-size: 9px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.asset-table td { padding: 6px 6px; border-bottom: 1px solid var(--border); }
.asset-table tr:hover td { background: var(--hover); }

.code-cell { font-family: var(--mono); color: var(--primary); }
.date-cell { color: var(--text2); font-size: 11px; }
.number-cell { font-family: var(--mono); }

.loading-state, .empty-state { padding: 40px; text-align: center; color: var(--text2); font-size: 13px; }

.btn { padding: 5px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); cursor: pointer; }
.btn-sm { padding: 4px 10px; font-size: 11px; }
</style>
