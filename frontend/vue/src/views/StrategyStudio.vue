<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import * as echarts from 'echarts'
import { studioApi } from '../services/strategies'
import { liveApi } from '../services/live'
import { poolsApi } from '@/services/data'
import type { Model, Factor, AccountInfo } from '../types'

const route = useRoute()

// ── State ──────────────────────────────────────────────────────────
const activeTab = ref(1)
const loading = ref(false)
const error = ref('')

// Models & Factors
const models = ref<Model[]>([])
const factors = ref<Factor[]>([])
const pools = ref<any[]>([])

// Step 1: Create
const config = ref({
  name: '',
  strategy_type: 'ml',
  model_id: '',
  factor_names: [] as string[],
  top_n: 10,
  initial_capital: 1000000,
  universe: '',
  stock_pool_id: '',
  start_date: '',
  end_date: '',
})

// Step 2: Backtest
const backtestResult = ref<{
  metrics?: Record<string, any>
  equity_curve?: Array<{ date: string; value: number }>
  trades?: Array<{ date: string; side: string; symbol: string; quantity: number; price: number }>
} | null>(null)
let chart: echarts.ECharts | null = null

// Step 3: Deploy
const createdStrategyId = ref('')
const paperAccounts = ref<AccountInfo[]>([])
const liveAccounts = ref<AccountInfo[]>([])
const selectedAccounts = ref<string[]>([])
const executionMode = ref<'live' | 'paper' | 'both'>('paper')
const deployResult = ref<any>(null)

// ── Computed ───────────────────────────────────────────────────────
const selectedModelName = computed(() => {
  const m = models.value.find(x => x.id === config.value.model_id)
  return m?.name || config.value.model_id
})

const allAccounts = computed(() => [...paperAccounts.value, ...liveAccounts.value])

// ── API calls ──────────────────────────────────────────────────────

async function loadModels() {
  try {
    const res = await studioApi.models()
    models.value = (res as any).models || []
  } catch(_e) {
    models.value = []
  }
}

async function loadFactors() {
  try {
    const res = await studioApi.factors()
    factors.value = (res as any).factors || []
  } catch(_e) {
    factors.value = []
  }
}

async function loadPools() {
  try {
    const res = await poolsApi.list()
    pools.value = (res as any).pools || []
  } catch(_e) {
    pools.value = []
  }
}

async function loadAccounts() {
  try {
    const res = await liveApi.accounts()
    const accounts = res.accounts || []
    paperAccounts.value = accounts.filter((a: AccountInfo) => a.account_type === 'paper')
    liveAccounts.value = accounts.filter((a: AccountInfo) => a.account_type === 'live')
  } catch(_e) {
    paperAccounts.value = []
    liveAccounts.value = []
  }
}

// ── Step 1 → Step 2: Run backtest ─────────────────────────────────

async function runBacktest() {
  if (!config.value.name) {
    error.value = 'Please enter a strategy name'
    return
  }
  if (config.value.strategy_type === 'ml' && !config.value.model_id) {
    error.value = 'Please select a model'
    return
  }
  if (config.value.strategy_type === 'factor' && config.value.factor_names.length === 0) {
    error.value = 'Please select at least one factor'
    return
  }

  error.value = ''
  loading.value = true
  try {
    const res = await studioApi.backtest({
      strategy_type: config.value.strategy_type,
      model_id: config.value.model_id,
      factor_names: config.value.factor_names,
      config: {
        top_n: config.value.top_n,
        initial_capital: config.value.initial_capital,
      },
      stock_pool_id: config.value.stock_pool_id,
      start_date: config.value.start_date,
      end_date: config.value.end_date,
    })

    backtestResult.value = (res as any).data || (res as any)
    activeTab.value = 2
    await nextTick()
    renderChart()
  } catch (e: any) {
    error.value = e.response?.data?.detail || e.message || 'Backtest failed'
  } finally {
    loading.value = false
  }
}

// ── Chart ──────────────────────────────────────────────────────────

function renderChart() {
  const el = document.getElementById('equity-chart')
  if (!el) return
  if (chart) chart.dispose()
  chart = echarts.init(el)

  const curve = backtestResult.value?.equity_curve || []
  if (!curve.length) {
    chart.setOption({
      title: { text: 'Equity Curve', left: 'center', textStyle: { fontSize: 14, color: '#666' } },
      graphic: [{ type: 'text', left: 'center', top: 'middle', style: { text: 'No data', fill: '#999' } }],
    })
    return
  }

  chart.setOption({
    title: { text: 'Equity Curve', left: 'center', textStyle: { fontSize: 14 } },
    tooltip: { trigger: 'axis' },
    grid: { top: 40, right: 20, bottom: 30, left: 70 },
    xAxis: {
      type: 'category',
      data: curve.map((d: any) => d.date?.slice(0, 10) || ''),
      axisLabel: { rotate: 30, fontSize: 10 },
    },
    yAxis: { type: 'value', name: 'Portfolio Value', scale: true },
    series: [{
      type: 'line',
      data: curve.map((d: any) => d.value),
      smooth: true,
      areaStyle: { opacity: 0.15 },
      lineStyle: { width: 2 },
    }],
  })
}

// ── Step 2 → Step 3: Prepare deploy ───────────────────────────────

async function proceedToDeploy() {
  loading.value = true
  try {
    const res = await studioApi.create({
      name: config.value.name,
      strategy_type: config.value.strategy_type,
      model_id: config.value.model_id,
      factor_names: config.value.factor_names,
      config: {
        top_n: config.value.top_n,
        initial_capital: config.value.initial_capital,
      },
      stock_pool_id: config.value.stock_pool_id,
      account_ids: [],
    })

    createdStrategyId.value = (res as any).strategy_id || (res as any).data?.strategy_id
    activeTab.value = 3
    await loadAccounts()
  } catch (e: any) {
    error.value = e.response?.data?.detail || e.message || 'Failed to create strategy'
  } finally {
    loading.value = false
  }
}

// ── Step 3: Deploy ─────────────────────────────────────────────────

async function deploy() {
  if (selectedAccounts.value.length === 0) {
    error.value = 'Please select at least one target account'
    return
  }

  loading.value = true
  error.value = ''
  try {
    const res = await studioApi.deploy({
      strategy_id: createdStrategyId.value,
      account_ids: selectedAccounts.value,
      execution_mode: executionMode.value,
    })
    deployResult.value = res
  } catch (e: any) {
    error.value = e.response?.data?.detail || e.message || 'Deploy failed'
  } finally {
    loading.value = false
  }
}

// ── Helpers ────────────────────────────────────────────────────────

function fmt(n: number | null | undefined) {
  if (n == null) return '—'
  return n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function fmtPct(n: number | null | undefined) {
  if (n == null) return '—'
  return (n * 100).toFixed(2) + '%'
}

function toggleFactor(name: string) {
  const idx = config.value.factor_names.indexOf(name)
  if (idx >= 0) config.value.factor_names.splice(idx, 1)
  else config.value.factor_names.push(name)
}

function toggleAccount(id: string) {
  const idx = selectedAccounts.value.indexOf(id)
  if (idx >= 0) selectedAccounts.value.splice(idx, 1)
  else selectedAccounts.value.push(id)
}

// Auto-select strategy type based on route
watch(() => route.path, (path) => {
  if (path === '/factor-strategy') {
    config.value.strategy_type = 'factor'
  } else if (path === '/ml-strategy') {
    config.value.strategy_type = 'ml'
  }
}, { immediate: true })

onMounted(() => {
  loadModels()
  loadFactors()
  loadPools()
  window.addEventListener('resize', () => chart?.resize())
})

onUnmounted(() => {
  chart?.dispose()
})
</script>

<template>
  <div>
    <div class="page-header">
      <h2>{{ route.path === '/factor-strategy' ? 'Factor Strategy' : route.path === '/ml-strategy' ? 'ML Strategy' : 'Strategy Studio' }}</h2>
    </div>

    <!-- Step indicator -->
    <div class="steps">
      <div class="step" :class="{ active: activeTab === 1, done: activeTab > 1 }">
        <span class="step-num">1</span>
        <span class="step-label">Create</span>
      </div>
      <div class="step-line"></div>
      <div class="step" :class="{ active: activeTab === 2, done: activeTab > 2 }">
        <span class="step-num">2</span>
        <span class="step-label">Backtest</span>
      </div>
      <div class="step-line"></div>
      <div class="step" :class="{ active: activeTab === 3 }">
        <span class="step-num">3</span>
        <span class="step-label">Deploy</span>
      </div>
    </div>

    <!-- Error message -->
    <div v-if="error" class="error-banner">{{ error }}</div>

    <!-- ═══ Step 1: Create ═══ -->
    <div v-if="activeTab === 1" class="card form-card">
      <div class="form-group">
        <label>Strategy Name</label>
        <input v-model="config.name" placeholder="e.g. My ML Strategy" />
      </div>

      <div class="form-group">
        <label>Strategy Type</label>
        <div class="type-selector">
          <button class="type-btn" :class="{ selected: config.strategy_type === 'ml' }" @click="config.strategy_type = 'ml'">ML Model</button>
          <button class="type-btn" :class="{ selected: config.strategy_type === 'factor' }" @click="config.strategy_type = 'factor'">Factor Combo</button>
          <button class="type-btn" :class="{ selected: config.strategy_type === 'rule' }" @click="config.strategy_type = 'rule'">Rule Based</button>
        </div>
      </div>

      <!-- ML: select model -->
      <div v-if="config.strategy_type === 'ml'" class="form-group">
        <label>Select Model</label>
        <select v-model="config.model_id" class="select">
          <option value="">-- Select a trained model --</option>
          <option v-for="m in models" :key="m.id" :value="m.id">
            {{ m.name }} ({{ m.model_type }}) — Sharpe: {{ (m.metrics?.sharpe_ratio || 0).toFixed(2) }}
          </option>
        </select>
        <p v-if="!models.length" class="hint">No models available. Train a model first.</p>
      </div>

      <!-- Factor: select factors -->
      <div v-if="config.strategy_type === 'factor'" class="form-group">
        <label>Select Factors (multi-select)</label>
        <div class="factor-list">
          <div v-for="f in factors" :key="f.name" class="factor-item" :class="{ selected: config.factor_names.includes(f.name) }" @click="toggleFactor(f.name)">
            <span class="factor-check">{{ config.factor_names.includes(f.name) ? '✓' : '' }}</span>
            <span class="factor-name">{{ f.name }}</span>
            <span class="factor-meta">{{ (f as any).sample_count || (f as any).count || 0 }} obs</span>
          </div>
          <p v-if="!factors.length" class="hint">No factors available.</p>
        </div>
      </div>

      <!-- Stock Pool -->
      <div class="form-group">
        <label>Stock Pool</label>
        <select v-model="config.stock_pool_id" class="form-select">
          <option value="">— Select stock pool —</option>
          <option v-for="p in pools" :key="p.id" :value="p.id">{{ p.name }} ({{ p.symbols?.length || 0 }} stocks)</option>
        </select>
      </div>

      <!-- Params row -->
      <div class="form-row">
        <div class="form-group">
          <label>Top N Stocks</label>
          <input v-model.number="config.top_n" type="number" min="1" max="50" />
        </div>
        <div class="form-group">
          <label>Initial Capital (CNY)</label>
          <input v-model.number="config.initial_capital" type="number" />
        </div>
        <div class="form-group">
          <label>Backtest Start</label>
          <input v-model="config.start_date" type="date" />
        </div>
        <div class="form-group">
          <label>Backtest End</label>
          <input v-model="config.end_date" type="date" />
        </div>
      </div>

      <div class="form-actions">
        <button class="btn btn-primary" @click="runBacktest" :disabled="loading">
          {{ loading ? 'Running...' : 'Run Backtest →' }}
        </button>
      </div>
    </div>

    <!-- ═══ Step 2: Backtest Results ═══ -->
    <div v-if="activeTab === 2">
      <!-- Metrics cards -->
      <div v-if="backtestResult?.metrics" class="metrics-row">
        <div class="metric-card">
          <span class="metric-label">Total Return</span>
          <span class="metric-value" :class="backtestResult.metrics.total_return >= 0 ? 'profit' : 'loss'">
            {{ fmtPct(backtestResult.metrics.total_return) }}
          </span>
        </div>
        <div class="metric-card">
          <span class="metric-label">Annual Return</span>
          <span class="metric-value">{{ fmtPct(backtestResult.metrics.annual_return) }}</span>
        </div>
        <div class="metric-card">
          <span class="metric-label">Sharpe Ratio</span>
          <span class="metric-value">{{ (backtestResult.metrics.sharpe_ratio || 0).toFixed(2) }}</span>
        </div>
        <div class="metric-card">
          <span class="metric-label">Max Drawdown</span>
          <span class="metric-value loss">{{ fmtPct(backtestResult.metrics.max_drawdown) }}</span>
        </div>
        <div class="metric-card">
          <span class="metric-label">Win Rate</span>
          <span class="metric-value">{{ fmtPct(backtestResult.metrics.win_rate) }}</span>
        </div>
        <div class="metric-card">
          <span class="metric-label">Total Trades</span>
          <span class="metric-value">{{ backtestResult.metrics.total_trades || 0 }}</span>
        </div>
      </div>

      <!-- Equity chart -->
      <div class="card chart-card">
        <div id="equity-chart" style="width: 100%; height: 280px;"></div>
      </div>

      <!-- Recent trades -->
      <div v-if="backtestResult?.trades?.length" class="card table-card">
        <h4>Recent Trades</h4>
        <table class="af">
          <thead><tr><th>Date</th><th>Side</th><th>Symbol</th><th>Quantity</th><th>Price</th></tr></thead>
          <tbody>
            <tr v-for="t in backtestResult.trades" :key="t.date + t.symbol">
              <td class="mono">{{ t.date?.slice(0, 10) }}</td>
              <td :class="t.side === 'buy' ? 'buy' : 'sell'">{{ t.side }}</td>
              <td class="mono">{{ t.symbol }}</td>
              <td>{{ t.quantity }}</td>
              <td>{{ fmt(t.price) }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="form-actions">
        <button class="btn" @click="activeTab = 1">← Edit Config</button>
        <button class="btn btn-primary" @click="proceedToDeploy" :disabled="loading">
          {{ loading ? 'Creating...' : 'Deploy →' }}
        </button>
      </div>
    </div>

    <!-- ═══ Step 3: Deploy ═══ -->
    <div v-if="activeTab === 3">
      <div v-if="!deployResult" class="card form-card">
        <div class="deploy-info">
          <span>Strategy: <strong>{{ config.name }}</strong></span>
          <span class="mono">({{ createdStrategyId }})</span>
        </div>

        <div class="form-group">
          <label>Execution Mode</label>
          <div class="type-selector">
            <button class="type-btn" :class="{ selected: executionMode === 'paper' }" @click="executionMode = 'paper'">Paper Trading</button>
            <button class="type-btn" :class="{ selected: executionMode === 'live' }" @click="executionMode = 'live'">Live Trading</button>
            <button class="type-btn" :class="{ selected: executionMode === 'both' }" @click="executionMode = 'both'">Both</button>
          </div>
        </div>

        <div class="form-group">
          <label>Select Target Accounts</label>
          <div class="account-list">
            <div v-if="paperAccounts.length" class="account-section">
              <span class="section-label">Paper Trading</span>
              <div v-for="a in paperAccounts" :key="a.account_id" class="account-item" :class="{ selected: selectedAccounts.includes(a.account_id) }" @click="toggleAccount(a.account_id)">
                <span class="account-check">{{ selectedAccounts.includes(a.account_id) ? '✓' : '' }}</span>
                <span class="account-name">{{ (a as any).name || a.account_id }}</span>
                <span class="account-meta mono">{{ a.account_id }}</span>
                <span class="status-dot" :class="a.connected ? 'on' : 'off'"></span>
              </div>
            </div>
            <div v-if="liveAccounts.length" class="account-section">
              <span class="section-label">Live Trading</span>
              <div v-for="a in liveAccounts" :key="a.account_id" class="account-item" :class="{ selected: selectedAccounts.includes(a.account_id) }" @click="toggleAccount(a.account_id)">
                <span class="account-check">{{ selectedAccounts.includes(a.account_id) ? '✓' : '' }}</span>
                <span class="account-name">{{ (a as any).name || a.account_id }}</span>
                <span class="account-meta mono">{{ a.account_id }}</span>
                <span class="status-dot" :class="a.connected ? 'on' : 'off'"></span>
              </div>
            </div>
            <p v-if="!allAccounts.length" class="hint">No accounts configured. Set up accounts in Paper Trading or Live Trading first.</p>
          </div>
        </div>

        <div class="form-actions">
          <button class="btn" @click="activeTab = 2">← Back to Results</button>
          <button class="btn btn-primary" @click="deploy" :disabled="loading || selectedAccounts.length === 0">
            {{ loading ? 'Deploying...' : 'Deploy Strategy' }}
          </button>
        </div>
      </div>

      <!-- Deploy success -->
      <div v-else class="card deploy-success">
        <h3>Strategy Deployed Successfully</h3>
        <p>Strategy <strong>{{ config.name }}</strong> ({{ createdStrategyId }}) has been deployed.</p>
        <p>Target accounts: {{ selectedAccounts.length }}</p>
        <div class="form-actions">
          <router-link to="/paper-trading" class="btn btn-primary">View Paper Trading</router-link>
          <router-link to="/live-trading" class="btn">View Live Trading</router-link>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.page-header h2 { margin: 0; font-size: 18px; }

/* Step indicator */
.steps { display: flex; align-items: center; justify-content: center; margin-bottom: 24px; }
.step { display: flex; flex-direction: column; align-items: center; gap: 4px; }
.step-num {
  width: 28px; height: 28px; border-radius: 50%; display: flex; align-items: center; justify-content: center;
  font-size: 13px; font-weight: 600; background: var(--bg); color: var(--text2); border: 2px solid var(--border);
}
.step.active .step-num { background: var(--primary); color: white; border-color: var(--primary); }
.step.done .step-num { background: #059669; color: white; border-color: #059669; }
.step-label { font-size: 11px; color: var(--text2); }
.step.active .step-label { color: var(--primary); font-weight: 600; }
.step-line { width: 60px; height: 2px; background: var(--border); margin: 0 8px; }

.error-banner { background: #fef2f2; color: #dc2626; padding: 10px 14px; border-radius: 8px; margin-bottom: 16px; font-size: 13px; }

/* Card & form */
.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 20px; margin-bottom: 16px; }
.form-group { margin-bottom: 16px; }
.form-group label { display: block; font-size: 12px; color: var(--text2); margin-bottom: 6px; font-weight: 500; }
.form-select { width: 100%; padding: 8px 12px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); box-sizing: border-box; }
.form-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
.form-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 16px; }

input[type="text"], input[type="number"], input[type="date"], .select {
  width: 100%; padding: 8px 12px; background: var(--bg); border: 1px solid var(--border);
  border-radius: 6px; color: var(--text); box-sizing: border-box; font-size: 13px;
}
input:focus, .select:focus { outline: none; border-color: var(--primary); }

/* Type selector */
.type-selector { display: flex; gap: 8px; }
.type-btn {
  padding: 8px 16px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg);
  color: var(--text2); cursor: pointer; font-size: 13px; transition: all 0.15s;
}
.type-btn:hover { border-color: var(--primary); color: var(--primary); }
.type-btn.selected { background: var(--primary); color: white; border-color: var(--primary); }

/* Factor list */
.factor-list { display: flex; flex-direction: column; gap: 4px; max-height: 250px; overflow-y: auto; }
.factor-item {
  display: flex; align-items: center; gap: 8px; padding: 6px 10px; background: var(--bg);
  border-radius: 6px; cursor: pointer; font-size: 13px; border: 1px solid transparent;
}
.factor-item:hover { border-color: var(--primary); }
.factor-item.selected { background: rgba(64, 158, 255, 0.1); border-color: var(--primary); }
.factor-check { width: 18px; text-align: center; color: var(--primary); font-weight: 700; }
.factor-name { font-family: var(--mono); flex: 1; }
.factor-meta { font-size: 11px; color: var(--text2); }

/* Account list */
.account-list { display: flex; flex-direction: column; gap: 12px; }
.account-section { display: flex; flex-direction: column; gap: 4px; }
.section-label { font-size: 11px; color: var(--text2); font-weight: 600; text-transform: uppercase; }
.account-item {
  display: flex; align-items: center; gap: 8px; padding: 8px 10px; background: var(--bg);
  border-radius: 6px; cursor: pointer; font-size: 13px; border: 1px solid transparent;
}
.account-item:hover { border-color: var(--primary); }
.account-item.selected { background: rgba(64, 158, 255, 0.1); border-color: var(--primary); }
.account-check { width: 18px; text-align: center; color: var(--primary); font-weight: 700; }
.account-name { flex: 1; }
.account-meta { font-size: 11px; }

/* Deploy info */
.deploy-info { display: flex; gap: 8px; align-items: baseline; margin-bottom: 16px; font-size: 14px; }
.deploy-info .mono { color: var(--text2); font-size: 12px; }

/* Deploy success */
.deploy-success { text-align: center; padding: 30px; }
.deploy-success h3 { margin: 0 0 12px 0; }
.deploy-success p { color: var(--text2); margin: 4px 0; }

/* Metrics */
.metrics-row { display: grid; grid-template-columns: repeat(6, 1fr); gap: 10px; margin-bottom: 16px; }
.metric-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; text-align: center; }
.metric-label { display: block; font-size: 10px; color: var(--text2); text-transform: uppercase; margin-bottom: 4px; }
.metric-value { display: block; font-size: 16px; font-weight: 700; }

/* Chart */
.chart-card { padding: 12px; margin-bottom: 16px; }

/* Table */
.table-card { overflow-x: auto; padding: 0; }
.table-card h4 { margin: 0; padding: 8px 10px; font-size: 10px; text-transform: uppercase; color: var(--text2); border-bottom: 1px solid var(--border); }
.mono { font-family: var(--mono); }

/* Colors */
.profit { color: #ef4444; }
.loss { color: #22c55e; }
.buy { color: #ef4444; }
.sell { color: #22c55e; }

.status-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; }
.status-dot.on { background: #059669; }
.status-dot.off { background: #6b7280; }

.hint { font-size: 11px; color: var(--text2); margin-top: 4px; font-style: italic; }

/* Buttons */
.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; text-decoration: none; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: #409EFF; }
</style>
