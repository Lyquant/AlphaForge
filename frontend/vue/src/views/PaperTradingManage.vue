<script setup lang="ts">
/**
 * Paper Trading Manage — Manage factor portfolio deployments to paper accounts.
 * Provides:
 * - View all deployed factor strategies across paper accounts
 * - One-click deploy from Research Workspace
 * - Compare performance of multiple deployed strategies
 * - Execute/backfill operations per account
 */
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { paperApi, poolsApi } from '@/services/data'
import { factorsApi } from '@/services/factors'
import * as echarts from 'echarts'

const router = useRouter()

// ── Deployed factor strategies ──
const deployedStrategies = ref<any[]>([])
const loading = ref(false)

// ── Deploy form ──
const showDeployForm = ref(false)
const deployConfig = ref({
  account_id: '',
  name: '',
  factors: [] as string[],
  stock_pool: '',
  method: 'equal_weight' as 'equal_weight' | 'ic_weight' | 'ir_weight',
  top_n: 30,
  initial_capital: 1000000,
})

// ── Paper accounts ──
const paperAccounts = ref<any[]>([])
const pools = ref<any[]>([])
const availableFactors = ref<any[]>([])

// ── Factor search in deploy modal ──
const factorSearch = ref('')
const filteredFactors = computed(() => {
  const q = factorSearch.value.toLowerCase().trim()
  if (!q) return availableFactors.value
  return availableFactors.value.filter(f =>
    f.factor_name?.toLowerCase().includes(q) ||
    f.description?.toLowerCase().includes(q) ||
    f.category?.toLowerCase().includes(q)
  )
})

// ── Charts ──
let comparisonChart: echarts.ECharts | null = null

// ── Computed ──
const sortedStrategies = computed(() => {
  return [...deployedStrategies.value].sort((a, b) => (b.total_return_pct || 0) - (a.total_return_pct || 0))
})

// ── Functions ──
function fmtPct(v: number) { return v != null ? v.toFixed(2) + '%' : '—' }
function fmtCurrency(v: number) { return v != null ? v.toLocaleString(undefined, { maximumFractionDigits: 0 }) : '—' }
function fmtDate(d: string) { return d ? d.slice(0, 10) : '—' }
function icClass(v: number) { return v >= 0 ? 'positive' : 'negative' }

async function loadStrategies() {
  loading.value = true
  try {
    const resp = await paperApi.listStrategies() as any
    deployedStrategies.value = resp.strategies || []
  } catch (e) { console.error('Failed to load strategies:', e) }
  finally { loading.value = false }
}

async function loadAccounts() {
  try {
    const resp = await paperApi.listAccounts() as any
    paperAccounts.value = Array.isArray(resp) ? resp : resp.accounts || []
  } catch(e) { paperAccounts.value = [] }
}

async function loadPools() {
  try { pools.value = (await poolsApi.list() as any).pools || [] } catch(e) { pools.value = [] }
}

async function loadFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    availableFactors.value = (resp.factors || []).filter((f: any) => f.status === 'active' && f.ic_mean != null)
  } catch(e) { availableFactors.value = [] }
}

function toggleFactor(name: string) {
  const idx = deployConfig.value.factors.indexOf(name)
  if (idx >= 0) deployConfig.value.factors.splice(idx, 1)
  else if (deployConfig.value.factors.length < 10) deployConfig.value.factors.push(name)
}

async function createAndDeploy() {
  const cfg = deployConfig.value
  if (!cfg.name || cfg.factors.length === 0) return

  try {
    // 1. Create paper account
    const acct = await paperApi.createAccount({
      name: cfg.name,
      initial_capital: cfg.initial_capital,
      stock_pool_id: cfg.stock_pool || '',
    }) as any

    const acctId = acct?.id || acct?.data?.id

    // 2. If stock pool specified, link it
    if (cfg.stock_pool) {
      await paperApi.setStockPool(acctId, cfg.stock_pool)
    }

    // 3. Deploy factor portfolio
    await paperApi.deployFactor(acctId, {
      factors: cfg.factors,
      stock_pool: cfg.stock_pool,
      method: cfg.method,
      top_n: cfg.top_n,
    })

    // 4. Run backfill
    await paperApi.backfill(acctId)

    // 5. Reset form and reload
    showDeployForm.value = false
    deployConfig.value = {
      account_id: '', name: '', factors: [], stock_pool: '',
      method: 'equal_weight', top_n: 30, initial_capital: 1000000,
    }
    await loadStrategies()
    router.push(`/paper-trading/${acctId}`)
  } catch(e: any) {
    alert('Deploy failed: ' + (e?.response?.data?.detail || e.message))
  }
}

async function executeToday(accountId: string) {
  try {
    await paperApi.execute(accountId)
    await loadStrategies()
  } catch(e) { alert('Execute failed: ' + (e?.response?.data?.detail || e.message)) }
}

async function runBackfill(accountId: string) {
  if (!confirm('Run full historical backfill? This may take a while.')) return
  try {
    await paperApi.backfill(accountId)
    await loadStrategies()
  } catch(e) { alert('Backfill failed: ' + (e?.response?.data?.detail || e.message)) }
}

function viewAccount(id: string) { router.push(`/paper-trading/${id}`) }

// ── Comparison chart ──
function renderComparisonChart() {
  const el = document.getElementById('comparison-chart')
  if (!el) return
  comparisonChart?.dispose()
  comparisonChart = echarts.init(el)

  const strategies = deployedStrategies.value.filter(s => s.account_id)
  if (strategies.length === 0) return

  // Fetch equity curves for all strategies
  Promise.all(strategies.map(s =>
    paperApi.getEquity(s.account_id).catch(() => ({ curve: [] }))
  )).then(results => {
    const series = results.map((r: any, i) => {
      const curve = r.curve || r.data || []
      const dates = curve.map((d: any) => d.date || d.day || '')
      const values = curve.map((d: any) => d.total_value || d.value || 0)
      const colors = ['#3b82f6', '#059669', '#f59e0b', '#dc2626', '#8b5cf6', '#06b6d4', '#ec4899']
      return {
        name: strategies[i].name || strategies[i].account_id,
        type: 'line',
        data: values.map((v: number, j: number) => ({ name: dates[j], value: v })),
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 2, color: colors[i % colors.length] },
      }
    }).filter(s => s.data.length > 0)

    if (series.length === 0) return

    comparisonChart.setOption({
      title: { text: 'Equity Curve Comparison', left: 'center', textStyle: { fontSize: 12, color: '#6b7280' } },
      tooltip: { trigger: 'axis', formatter: (arr: any[]) => {
        let html = arr[0]?.name || ''
        for (const item of arr) {
          html += `<br/>${item.seriesName}: ${item.value?.toLocaleString?.() || item.value}`
        }
        return html
      } },
      legend: { top: 20, textStyle: { fontSize: 10 } },
      grid: { top: 50, right: 20, bottom: 30, left: 70 },
      xAxis: { type: 'category', data: series[0]?.data?.map((d: any) => d.name) || [], axisLabel: { fontSize: 9, rotate: 30 } },
      yAxis: { type: 'value', name: 'Total Value', scale: true, axisLabel: { fontSize: 9 } },
      series,
    })
  })
}

// ── Load ──
onMounted(async () => {
  await Promise.all([loadStrategies(), loadAccounts(), loadPools(), loadFactors()])
  await nextTick()
  setTimeout(renderComparisonChart, 100)
  window.addEventListener('resize', () => comparisonChart?.resize())
})

onUnmounted(() => {
  comparisonChart?.dispose()
  window.removeEventListener('resize', () => comparisonChart?.resize())
})
</script>

<template>
  <div class="paper-manage-page">
    <!-- Header -->
    <div class="page-header">
      <div>
        <h2>📊 Factor Strategy Management</h2>
        <span class="stats">{{ deployedStrategies.length }} deployed · {{ paperAccounts.length }} accounts</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-primary btn-sm" @click="showDeployForm = true">+ Deploy Factor Portfolio</button>
        <button class="btn btn-sm" @click="loadStrategies()">↻ Refresh</button>
      </div>
    </div>

    <!-- Deployed strategies table -->
    <div class="card table-card" v-if="deployedStrategies.length > 0">
      <div class="card-header">
        <span class="card-title">Deployed Factor Strategies</span>
      </div>
      <table class="af strategy-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Factors</th>
            <th>Method</th>
            <th>Top N</th>
            <th>Pool</th>
            <th>Value</th>
            <th>Return</th>
            <th>Positions</th>
            <th>Orders</th>
            <th>Last Trade</th>
            <th>Status</th>
            <th style="width:160px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in sortedStrategies" :key="s.account_id">
            <td class="name-cell">
              <span class="strategy-name" @click="viewAccount(s.account_id)">{{ s.name }}</span>
              <span class="acct-id">{{ s.account_id }}</span>
            </td>
            <td>
              <div class="factor-tags">
                <span v-for="f in s.factors.slice(0, 3)" :key="f" class="factor-tag"
                      @click="router.push(`/factor/${encodeURIComponent(f)}`)">{{ f }}</span>
                <span v-if="s.factors.length > 3" class="factor-tag more">+{{ s.factors.length - 3 }}</span>
              </div>
            </td>
            <td class="mono">{{ s.method }}</td>
            <td>{{ s.top_n }}</td>
            <td>{{ s.stock_pool || 'All' }}</td>
            <td class="mono">{{ fmtCurrency(s.total_value) }}</td>
            <td class="mono return-cell" :class="icClass(s.total_return_pct)">{{ fmtPct(s.total_return_pct) }}</td>
            <td>{{ s.n_positions }}</td>
            <td>{{ s.n_orders }}</td>
            <td>{{ fmtDate(s.last_trade_date) }}</td>
            <td>
              <span class="status-dot" :class="s.status === 'running' ? 'on' : 'off'"></span>
              {{ s.status }}
            </td>
            <td class="actions-cell" @click.stop>
              <button class="btn btn-xs" @click="viewAccount(s.account_id)">View</button>
              <button class="btn btn-xs" @click="executeToday(s.account_id)" title="Execute today">⚡</button>
              <button class="btn btn-xs" @click="runBackfill(s.account_id)" title="Re-backfill">↺</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Empty state -->
    <div v-else class="empty-state">
      <div class="empty-icon">📊</div>
      <p>No factor strategies deployed yet.</p>
      <p class="hint">Click <strong>+ Deploy Factor Portfolio</strong> to deploy your research results.</p>
    </div>

    <!-- Comparison chart -->
    <div class="card chart-card" v-if="deployedStrategies.length >= 2">
      <div class="card-title">Equity Curve Comparison</div>
      <div id="comparison-chart" style="height: 250px;"></div>
    </div>

    <!-- Deploy Modal -->
    <div v-if="showDeployForm" class="modal-overlay" @click.self="showDeployForm = false">
      <div class="modal modal-wide" @click.stop>
        <h3>Deploy Factor Portfolio to Paper Trading</h3>

        <div class="form-group">
          <label>Account Name</label>
          <input v-model="deployConfig.name" placeholder="e.g., ma20+obv+bb Top30" />
        </div>

        <div class="form-group">
          <label>Initial Capital (CNY)</label>
          <input v-model.number="deployConfig.initial_capital" type="number" min="100000" step="100000" />
        </div>

        <div class="form-group">
          <label>Stock Pool <span class="form-hint">(required for deployment)</span></label>
          <select v-model="deployConfig.stock_pool">
            <option value="">— Select Pool —</option>
            <option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }} ({{ p.symbols?.length || 0 }} stocks)</option>
          </select>
        </div>

        <div class="form-row">
          <div class="form-group">
            <label>Weight Method</label>
            <select v-model="deployConfig.method">
              <option value="equal_weight">Equal Weight</option>
              <option value="ic_weight">IC Weight</option>
              <option value="ir_weight">IR Weight</option>
            </select>
          </div>
          <div class="form-group">
            <label>Holdings (Top N)</label>
            <input v-model.number="deployConfig.top_n" type="number" min="1" max="200" />
          </div>
        </div>

        <div class="form-group">
          <label>Select Factors ({{ deployConfig.factors.length }}/10)</label>
          <input v-model="factorSearch" placeholder="Search factors..." class="search-input" style="margin-bottom: 6px;" />
          <div class="factor-picker">
            <div v-for="f in filteredFactors.slice(0, 30)" :key="f.factor_name"
                 class="factor-pick" :class="{ selected: deployConfig.factors.includes(f.factor_name) }"
                 @click="toggleFactor(f.factor_name)">
              <span>{{ f.factor_name }}</span>
              <span class="ic">IC={{ (f.ic_mean ?? 0).toFixed(3) }}</span>
            </div>
          </div>
        </div>

        <div class="modal-actions">
          <button class="btn" @click="showDeployForm = false">Cancel</button>
          <button class="btn btn-primary" :disabled="!deployConfig.name || deployConfig.factors.length === 0 || !deployConfig.stock_pool" @click="createAndDeploy">
            Deploy & Backfill
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.paper-manage-page { min-height: 100vh; }

.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }
.header-actions { display: flex; gap: 8px; }

/* Strategy table */
.table-card { margin-bottom: 16px; overflow-x: auto; }
.card-header { display: flex; align-items: center; justify-content: space-between; padding: 10px; border-bottom: 1px solid var(--border); }
.card-title { font-size: 12px; font-weight: 600; color: var(--text2); text-transform: uppercase; }

.strategy-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.strategy-table th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); position: sticky; top: 0; background: var(--card); }
.strategy-table td { padding: 6px 8px; border-bottom: 1px solid var(--border); }

.name-cell { max-width: 180px; }
.strategy-name { color: var(--primary); cursor: pointer; font-weight: 500; display: block; }
.strategy-name:hover { text-decoration: underline; }
.acct-id { font-size: 9px; color: var(--text2); font-family: var(--mono); }

.factor-tags { display: flex; flex-wrap: wrap; gap: 2px; max-width: 200px; }
.factor-tag { font-size: 9px; padding: 1px 4px; border-radius: 3px; background: var(--hover); font-family: var(--mono); cursor: pointer; }
.factor-tag:hover { background: var(--primary); color: white; }
.factor-tag.more { background: var(--border); }

.return-cell { font-weight: 600; }
.positive { color: #059669; }
.negative { color: #dc2626; }

.status-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 4px; }
.status-dot.on { background: #16a34a; }
.status-dot.off { background: #999; }

.actions-cell { text-align: right; white-space: nowrap; }

/* Empty state */
.empty-state { text-align: center; padding: 60px; color: var(--text2); }
.empty-icon { font-size: 48px; margin-bottom: 12px; }
.hint { font-size: 12px; margin-top: 4px; }

/* Comparison chart */
.chart-card { padding: 12px; margin-bottom: 16px; }
.chart-card .card-title { font-size: 11px; color: var(--text2); font-weight: 600; text-transform: uppercase; margin-bottom: 8px; }

/* Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; width: 420px; max-height: 80vh; overflow-y: auto; }
.modal-wide { width: 560px; max-width: 90vw; }
.modal h3 { margin: 0 0 16px 0; font-size: 16px; }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 16px; }

.form-group { margin-bottom: 14px; }
.form-group label { display: block; font-size: 12px; color: var(--text2); margin-bottom: 6px; }
.form-group input, .form-group select { width: 100%; padding: 8px 12px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); font-size: 12px; box-sizing: border-box; }
.form-group input:focus, .form-group select:focus { outline: none; border-color: var(--primary); }
.form-row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.form-hint { font-size: 10px; color: var(--text2); font-weight: normal; }

/* Factor picker */
.search-input { padding: 6px 10px; }
.factor-picker { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; max-height: 200px; overflow-y: auto; }
.factor-pick { display: flex; justify-content: space-between; padding: 4px 8px; font-size: 11px; border-radius: 3px; cursor: pointer; background: var(--bg); }
.factor-pick:hover { background: var(--hover); }
.factor-pick.selected { background: var(--selected-bg); border-left: 2px solid var(--primary); }
.factor-pick .ic { color: var(--text2); font-family: var(--mono); font-size: 10px; }

/* Buttons */
.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: var(--primary); }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; }
</style>
