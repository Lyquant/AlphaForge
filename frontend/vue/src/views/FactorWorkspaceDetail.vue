<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { factorsApi } from '../services/factors'

const route = useRoute()
const router = useRouter()

const libId = ref(route.params.id as string)
const libName = ref('')
const stockPool = ref('')
const factorPool = ref('')
const loading = ref(false)
const activeTab = ref<'config' | 'results'>('results')

interface Factor {
  id: string
  analysis_id: string | null
  factor: string
  category: string
  description: string
  formula: string
  ic_mean: number
  ic_ir: number
  ic_positive_ratio: number
  status: string
  symbol_count: number
  date_count: number
  computed_at: string | null
}

interface FactorPoolOption { id: string; name: string; factor_names: string[] }

const factors = ref<Factor[]>([])
const factorPools = ref<FactorPoolOption[]>([])
const selectedPool = ref('')
const searchQuery = ref('')
const sortBy = ref('ic')

onMounted(async () => {
  const searchParam = route.query.search as string
  if (searchParam) searchQuery.value = searchParam
  await loadFactors()
  await loadFactorPools()
})

async function loadFactors() {
  loading.value = true
  try {
    const resp = await factorsApi.listLibraryFactors(libId.value)
    libName.value = (resp as any).library_name || ''
    stockPool.value = (resp as any).stock_pool || ''
    factorPool.value = (resp as any).factor_pool || ''
    factors.value = ((resp as any).factors || []) as Factor[]
    if (factors.value.length) activeTab.value = 'results'
  } catch (e) { console.error('Failed to load library factors:', e) }
  finally { loading.value = false }
}

async function loadFactorPools() {
  try {
    const resp = await factorsApi.listFactorPools() as any
    factorPools.value = (resp.pools || []) as FactorPoolOption[]
  } catch { /* ignore */ }
}

const filteredFactors = computed(() => {
  let result = factors.value
  // Apply factor pool filter
  if (selectedPool.value) {
    const pool = factorPools.value.find(p => p.id === selectedPool.value || p.name === selectedPool.value)
    if (pool && pool.factor_names.length) {
      result = result.filter(f => pool.factor_names.includes(f.factor))
    }
  }
  // Apply search
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    result = result.filter(f => f.factor.toLowerCase().includes(q) || f.category.toLowerCase().includes(q))
  }
  // Sort
  result.sort((a, b) => {
    if (sortBy.value === 'ic') return Math.abs(b.ic_mean) - Math.abs(a.ic_mean)
    if (sortBy.value === 'ir') return Math.abs(b.ic_ir) - Math.abs(a.ic_ir)
    return 0
  })
  return result
})

function computeScore(f: Factor): number {
  const ic = Math.min(Math.abs(f.ic_mean) / 0.1, 1) * 30
  const ir = Math.min(Math.abs(f.ic_ir) / 2, 1) * 30
  const hit = f.ic_positive_ratio * 25
  const cov = Math.min((f.symbol_count * f.date_count) / 50000, 1) * 15
  return Math.round(ic + ir + hit + cov)
}

const stats = computed(() => {
  const all = factors.value.filter(f => f.computed_at)
  if (!all.length) return { computed: 0, avgIC: '—', avgIR: '—', positiveCount: 0, total: factors.value.length }
  const absIC = all.map(f => Math.abs(f.ic_mean))
  return {
    computed: all.length,
    avgIC: (absIC.reduce((s, v) => s + v, 0) / all.length * 100).toFixed(2) + '%',
    avgIR: (all.reduce((s, f) => s + Math.abs(f.ic_ir), 0) / all.length).toFixed(2),
    positiveCount: all.filter(f => f.ic_mean > 0).length,
    total: factors.value.length,
  }
})

function icClass(v: number) { if (v > 0.03) return 'positive'; if (v < -0.03) return 'negative'; return '' }
function scoreClass(v: number) { if (v >= 70) return 'positive'; if (v >= 40) return ''; return 'negative' }
function copyToClipboard(name: string) { navigator.clipboard.writeText(name) }
function openAnalysis(factor: string) { router.push(`/factor-workspaces/${libId.value}/factor/${encodeURIComponent(factor)}`) }
function fmtDate(d: string | null) { if (!d) return '—'; return d.slice(5, 16).replace('T', ' ') }

// Portfolio builder
const selectedFactors = ref<string[]>([])
const portfolioMethod = ref('equal_weight')
const portfolioTopN = ref(3)
const portfolioResult = ref<any>(null)
const portfolioLoading = ref(false)

function toggleFactor(fname: string) {
  const idx = selectedFactors.value.indexOf(fname)
  if (idx >= 0) selectedFactors.value.splice(idx, 1)
  else selectedFactors.value.push(fname)
}

async function buildPortfolio() {
  if (!selectedFactors.value.length) return
  portfolioLoading.value = true
  portfolioResult.value = null
  try {
    const resp = await factorsApi.buildPortfolio({
      factors: selectedFactors.value,
      stock_pool: stockPool.value,
      method: portfolioMethod.value,
      top_n: portfolioTopN.value,
    })
    portfolioResult.value = resp as any
  } catch (e: any) {
    alert('Portfolio failed: ' + (e?.response?.data?.detail || e.message))
  } finally {
    portfolioLoading.value = false
  }
}
</script>

<template>
  <div>
    <div class="page-header">
      <div class="header-left">
        <button class="btn btn-sm" @click="router.push('/factor-research')">←</button>
        <h2>{{ libName || libId }}</h2>
      </div>
      <div class="header-right">
        <span v-if="stockPool" class="meta-tag">Stocks: {{ stockPool }}</span>
        <span v-if="factorPool" class="meta-tag">Factors: {{ factorPool }}</span>
      </div>
    </div>

    <!-- Tabs -->
    <div class="tabs">
      <span class="tab" :class="{ active: activeTab === 'config' }" @click="activeTab = 'config'">Config</span>
      <span class="tab" :class="{ active: activeTab === 'results' }" @click="activeTab = 'results'">
        Results {{ factors.length ? `(${factors.length})` : '' }}
      </span>
    </div>

    <!-- Tab 1: Config -->
    <div v-if="activeTab === 'config'" class="config-panel">
      <div class="config-card">
        <h3>Workspace Configuration</h3>
        <div class="config-row">
          <label>Name</label>
          <span class="config-value">{{ libName }}</span>
        </div>
        <div class="config-row">
          <label>Stock Pool</label>
          <span class="config-value">{{ stockPool || 'All stocks (universe)' }}</span>
        </div>
        <div class="config-row">
          <label>Factor Pool</label>
          <span class="config-value">{{ factorPool || 'All factors' }}</span>
        </div>
        <div class="config-row">
          <label>Last Compute</label>
          <span class="config-value">{{ stats.computed ? fmtDate(factors.find(f => f.computed_at)?.computed_at) : 'Never' }}</span>
        </div>
        <div class="config-actions">
          <button class="btn btn-sm" @click="router.push('/factor-workspaces')">Back</button>
        </div>
      </div>
    </div>

    <!-- Tab 2: Results -->
    <div v-if="activeTab === 'results'">
      <div class="stats-row">
        <div class="stat-card stat-blue">
          <span class="stat-label">Total Factors</span>
          <span class="stat-value">{{ stats.total }}</span>
        </div>
        <div class="stat-card stat-green">
          <span class="stat-label">Computed</span>
          <span class="stat-value">{{ stats.computed }}</span>
        </div>
        <div class="stat-card stat-purple">
          <span class="stat-label">Avg |IC|</span>
          <span class="stat-value">{{ stats.avgIC }}</span>
        </div>
        <div class="stat-card stat-orange">
          <span class="stat-label">Positive IC</span>
          <span class="stat-value">{{ stats.positiveCount }} / {{ stats.computed }}</span>
        </div>
      </div>

      <div class="toolbar">
        <div class="toolbar-left">
          <input v-model="searchQuery" type="text" class="search-input" placeholder="Search factors..." />
          <select v-model="selectedPool" class="select-sm">
            <option value="">All Factors</option>
            <option v-for="p in factorPools" :key="p.id" :value="p.id">{{ p.name }} ({{ p.factor_names.length }})</option>
          </select>
          <select v-model="sortBy" class="select-sm">
            <option value="ic">Sort by |IC|</option>
            <option value="ir">Sort by |IR|</option>
          </select>
        </div>
      </div>

      <div v-if="loading" class="loading">Loading factors...</div>
      <div class="card table-card" v-else>
        <table class="af factor-table">
          <thead>
            <tr>
              <th style="width:30px"><input type="checkbox" :checked="selectedFactors.length === filteredFactors.length && filteredFactors.length > 0" @change="selectedFactors = $event.target.checked ? filteredFactors.map(f => f.factor) : []" /></th>
              <th style="width:120px">ID</th>
              <th>Factor Name</th>
              <th>Category</th>
              <th>Description</th>
              <th>IC Mean</th>
              <th>IC IR</th>
              <th>Hit Rate</th>
              <th>IC Score</th>
              <th>Computed</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(f, idx) in filteredFactors" :key="f.factor">
              <td><input type="checkbox" :checked="selectedFactors.includes(f.factor)" @change="toggleFactor(f.factor)" /></td>
              <td class="id-cell">{{ f.id }}</td>
              <td class="name-cell">
                <span class="factor-name" @click="openAnalysis(f.factor)">{{ f.factor }}</span>
              </td>
              <td><span class="badge" :class="'cat-' + f.category.toLowerCase().replace(/\s+/g, '-')">{{ f.category }}</span></td>
              <td class="desc-cell" :title="f.description">{{ f.description || '—' }}</td>
              <td :class="icClass(f.ic_mean)">{{ f.ic_mean ? (f.ic_mean * 100).toFixed(2) + '%' : '—' }}</td>
              <td>{{ f.ic_ir ? f.ic_ir.toFixed(2) : '—' }}</td>
              <td>{{ f.ic_positive_ratio ? (f.ic_positive_ratio * 100).toFixed(1) + '%' : '—' }}</td>
              <td :class="scoreClass(computeScore(f))">{{ f.computed_at ? computeScore(f) : '—' }}</td>
              <td class="date-cell">{{ fmtDate(f.computed_at) }}</td>
            </tr>
          </tbody>
        </table>

        <!-- Portfolio builder -->
        <div v-if="selectedFactors.length" class="portfolio-bar">
          <span class="pf-label">{{ selectedFactors.length }} factor(s) selected</span>
          <select v-model="portfolioMethod" class="select-sm">
            <option value="equal_weight">Equal Weight</option>
            <option value="ic_weight">IC Weight</option>
            <option value="ir_weight">IR Weight</option>
          </select>
          <select v-model="portfolioTopN" class="select-sm" style="width:70px">
            <option :value="3">Top 3</option>
            <option :value="5">Top 5</option>
            <option :value="10">Top 10</option>
            <option :value="20">Top 20</option>
          </select>
          <button class="btn btn-primary btn-sm" @click="buildPortfolio" :disabled="portfolioLoading">
            {{ portfolioLoading ? 'Computing...' : '▶ Build Portfolio' }}
          </button>
        </div>
      </div>

      <!-- Portfolio results -->
      <div v-if="portfolioResult" class="portfolio-results">
        <div class="section-title">Portfolio Performance</div>
        <div class="stats-row">
          <div class="stat-card stat-blue">
            <span class="stat-label">Cumulative Return</span>
            <span class="stat-value">{{ (portfolioResult.cumulative_return * 100).toFixed(2) }}%</span>
          </div>
          <div class="stat-card stat-green">
            <span class="stat-label">Annualized Return</span>
            <span class="stat-value">{{ (portfolioResult.annualized_return * 100).toFixed(2) }}%</span>
          </div>
          <div class="stat-card stat-purple">
            <span class="stat-label">Sharpe</span>
            <span class="stat-value">{{ portfolioResult.sharpe?.toFixed(2) }}</span>
          </div>
          <div class="stat-card stat-orange">
            <span class="stat-label">Max Drawdown</span>
            <span class="stat-value neg">{{ (portfolioResult.max_drawdown * 100).toFixed(2) }}%</span>
          </div>
        </div>
      </div>

      <div v-if="!loading && !factors.length" class="empty">
        <p>No results yet. Use Factor page to compute all factors.</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.header-left { display: flex; align-items: center; gap: 10px; }
.header-left h2 { margin: 0; font-size: 18px; }
.header-right { display: flex; align-items: center; gap: 8px; }
.meta-tag { font-size: 11px; padding: 2px 8px; border-radius: 4px; background: var(--hover); color: var(--text2); }

/* Tabs */
.tabs { display: flex; gap: 0; margin-bottom: 16px; border-bottom: 1px solid var(--border); }
.tab { padding: 8px 16px; font-size: 12px; cursor: pointer; color: var(--text2); border-bottom: 2px solid transparent; transition: all 0.15s; user-select: none; }
.tab:hover { color: var(--text); }
.tab.active { color: var(--text); border-bottom-color: var(--primary); font-weight: 600; }

/* Config */
.config-panel { max-width: 600px; }
.config-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 20px 24px; }
.config-card h3 { margin: 0 0 16px; font-size: 14px; }
.config-row { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid var(--border); font-size: 12px; }
.config-row:last-of-type { border-bottom: none; }
.config-row label { color: var(--text2); }
.config-value { font-weight: 500; }
.config-actions { display: flex; gap: 8px; margin-top: 16px; }

/* Stats */
.stats-row { display: flex; gap: 12px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 18px; display: flex; flex-direction: column; gap: 4px; }
.stat-label { font-size: 11px; color: var(--text2); }
.stat-value { font-size: 22px; font-weight: 700; }
.stat-blue .stat-value { color: var(--primary); }
.stat-green .stat-value { color: var(--green); }
.stat-purple .stat-value { color: var(--purple); }
.stat-orange .stat-value { color: var(--amber); }

.toolbar { display: flex; justify-content: space-between; margin-bottom: 12px; }
.toolbar-left { display: flex; gap: 8px; }
.search-input {
  width: 240px; padding: 6px 12px; font-size: 12px;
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
.desc-cell { max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 10px; color: var(--text2); }
.actions-cell { white-space: nowrap; }
.idx-cell { text-align: center; color: var(--text2); font-size: 10px; }
.date-cell { font-size: 10px; color: var(--text2); }

.positive { color: var(--green); font-weight: 600; }
.negative { color: var(--red); font-weight: 600; }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; }

.loading { text-align: center; color: var(--text2); padding: 24px; }
.empty { text-align: center; padding: 40px; color: var(--text2); }
.empty p { margin-bottom: 12px; }
</style>
