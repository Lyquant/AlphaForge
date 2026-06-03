<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { factorBacktestApi } from '@/services/factors'
import { poolsApi } from '@/services/data'

const router = useRouter()

const pools = ref<Array<{ id: string; name: string }>>([])
const selectedPool = ref('')
const startDate = ref('2025-01-01')
const endDate = ref('')
const loading = ref(false)
const error = ref('')
const hasRun = ref(false)

interface BatchResult {
  factor_name: string
  ls_annualized: number
  ls_sharpe: number
  max_drawdown: number
  hit_rate: number
  score: number
  total_dates: number
  n_groups: number
}

const results = ref<BatchResult[]>([])
const sortBy = ref<'ls_sharpe' | 'ls_annualized' | 'score'>('ls_sharpe')

async function loadPools() {
  try {
    const resp = await poolsApi.list()
    pools.value = (resp as any).pools || []
  } catch { pools.value = [] }
}

async function runBatch() {
  loading.value = true
  error.value = ''
  results.value = []
  hasRun.value = true
  try {
    const resp = await factorBacktestApi.batch({
      stock_pool: selectedPool.value || undefined,
      start_date: startDate.value || undefined,
      end_date: endDate.value || undefined,
    })
    results.value = (resp as any).results || []
  } catch (e: any) {
    error.value = e.response?.data?.detail || 'Batch backtest failed'
  } finally { loading.value = false }
}

function fmtPct(v: number) { return (v * 100).toFixed(2) + '%' }
function scoreClass(v: number) { if (v >= 70) return 'positive'; if (v >= 40) return ''; return 'negative' }

const sorted = ref<BatchResult[]>([])
function applySort() {
  const key = sortBy.value
  sorted.value = [...results.value].sort((a, b) => b[key] - a[key])
}

function goDetail(factor: string) {
  router.push(`/factor-backtest/${encodeURIComponent(factor)}`)
}

async function deployFactorToPaper(factor: string) {
  try {
    const { paperApi } = await import('../services/data')
    const accts = await paperApi.listAccounts() as any
    const accounts = Array.isArray(accts) ? accts : (accts as any).accounts || []
    if (accounts.length === 0) {
      alert('No paper accounts found. Create one in Paper Trading first.')
      return
    }
    router.push({ path: '/factor-portfolio', query: { factors: factor, deploy: accounts[0].id } })
  } catch {
    alert('Failed to load paper accounts')
  }
}

onMounted(() => { loadPools() })
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Factor Backtest</h2>
    </div>

    <!-- Controls -->
    <div class="controls">
      <select v-model="selectedPool" class="af-select">
        <option value="">All stocks</option>
        <option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option>
      </select>
      <input v-model="startDate" type="date" class="af-input" />
      <input v-model="endDate" type="date" class="af-input" />
      <button class="btn btn-sm" @click="runBatch" :disabled="loading">
        {{ loading ? 'Running...' : 'Refresh' }}
      </button>
    </div>

    <div v-if="error" class="error-banner">{{ error }}</div>

    <!-- Results table -->
    <template v-if="results.length">
      <div class="results-header">
        <span class="results-count">{{ results.length }} factors</span>
        <div class="sort-controls">
          <span class="sort-label">Sort by:</span>
          <select v-model="sortBy" class="af-select" @change="applySort" style="min-width: 100px;">
            <option value="ls_sharpe">Sharpe</option>
            <option value="ls_annualized">LS Ann.</option>
            <option value="score">BT Score</option>
          </select>
        </div>
      </div>

      <table class="af bt-table">
        <thead>
          <tr>
            <th>Factor</th>
            <th>Days</th>
            <th>Groups</th>
            <th>LS Ann.</th>
            <th>Sharpe</th>
            <th>Hit Rate</th>
            <th>Max DD</th>
            <th>BT Score</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in sorted" :key="r.factor_name" class="bt-row" @click="goDetail(r.factor_name)">
            <td class="mono factor-cell">{{ r.factor_name }}</td>
            <td>{{ r.total_dates }}</td>
            <td>{{ r.n_groups }}</td>
            <td :class="r.ls_annualized > 0 ? 'positive' : 'negative'">{{ fmtPct(r.ls_annualized) }}</td>
            <td>{{ r.ls_sharpe.toFixed(2) }}</td>
            <td>{{ (r.hit_rate * 100).toFixed(1) }}%</td>
            <td class="negative">{{ (r.max_drawdown * 100).toFixed(2) }}%</td>
            <td :class="scoreClass(r.score)">{{ r.score.toFixed(0) }}</td>
            <td class="arrow-cell">
              <button class="btn btn-xs btn-deploy-bt" @click.stop="deployFactorToPaper(r.factor_name)" title="Deploy to paper trading">Deploy</button>
              →
            </td>
          </tr>
        </tbody>
      </table>
    </template>

    <div v-else-if="loading" class="placeholder">
      <p>Running batch backtest for all active factors...</p>
    </div>

    <div v-else class="placeholder">
      <p>No backtest results yet.</p>
      <p class="hint">Configure your stock pool and date range, then click <strong>Run Backtest</strong> to evaluate all active factors.</p>
      <button class="btn btn-primary btn-sm" @click="runBatch" style="margin-top: 12px;">Run Backtest</button>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }

.controls { display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap; align-items: center; }
.af-select { padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); min-width: 140px; }
.af-input { padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }

.results-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.results-count { font-size: 12px; color: var(--text2); }
.sort-controls { display: flex; align-items: center; gap: 6px; }
.sort-label { font-size: 11px; color: var(--text2); }

.bt-table { width: 100%; font-size: 12px; border-collapse: collapse; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.bt-table th { font-weight: 600; color: var(--text2); text-align: left; padding: 6px 10px; border-bottom: 1px solid var(--border); background: var(--bg); }
.bt-table td { padding: 6px 10px; border-bottom: 1px solid var(--border); }
.bt-row { cursor: pointer; }
.bt-row:hover { background: var(--hover); }
.factor-cell { font-family: var(--mono); font-size: 11px; max-width: 200px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.arrow-cell { color: var(--text2); text-align: center; display: flex; align-items: center; justify-content: center; gap: 4px; }
.btn-deploy-bt { background: #059669; color: white; font-size: 9px; padding: 1px 5px; }

.positive { color: #059669; }
.negative { color: #dc2626; }

.error-banner { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; }
.placeholder { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; }
.hint { font-size: 12px; margin-top: 4px; color: var(--text2); }
</style>
