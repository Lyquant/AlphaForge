<script setup lang="ts">
/**
 * Strategy Detail — Unified detail view for all strategy types.
 * Loads config from factorStrategyApi, runs a REAL backtest (not IC average).
 */
import { ref, onMounted, onUnmounted, watch, nextTick, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { factorStrategyApi, factorsApi, strategyBacktestApi } from '@/services/factors'
import { studioApi } from '@/services/strategies'
import { paperApi } from '@/services/data'
import * as echarts from 'echarts'

const route = useRoute()
const router = useRouter()

const loading = ref(false)
const error = ref('')
const strategy = ref<any>(null)
const showDeploy = ref(false)
const perfLoading = ref(false)

const accounts = ref<any[]>([])
const deployTarget = ref('')
const deployLoading = ref(false)
const deployResult = ref<'idle' | 'success' | 'error'>('idle')
const deployError = ref('')

// Source code
const strategyCode = ref('')
const codeLoading = ref(false)
const showCode = ref(false)

// Real backtest results
const btResult = ref<any>(null)
let equityChart: echarts.ECharts | null = null
let drawdownChart: echarts.ECharts | null = null

async function loadStrategy() {
  loading.value = true
  error.value = ''
  strategy.value = null
  btResult.value = null
  const sid = route.params.id as string
  if (!sid) { error.value = 'No strategy ID in URL'; loading.value = false; return }
  try {
    // Try factor strategy API first, fallback to studio API (ML strategies)
    let resp: any
    let isMlStrategy = false
    try {
      resp = await factorStrategyApi.get(sid) as any
    } catch {
      const studioResp = await studioApi.strategies() as any
      const strategies = studioResp.strategies || []
      resp = strategies.find((s: any) => (s.id || s.strategy_id) === sid)
      if (!resp) throw new Error('Strategy not found')
      isMlStrategy = true
    }
    const cfg = resp.config || {}
    strategy.value = {
      id: resp.id || sid,
      name: resp.name || cfg.name || sid,
      type: isMlStrategy ? 'ml' : 'factor',
      model_id: resp.model_id || cfg.model_id || '',
      factors: cfg.factors || resp.factor_names || [],
      method: cfg.method || resp.method || (isMlStrategy ? 'PPO' : 'equal_weight'),
      top_n: cfg.top_n || resp.top_n || 3,
      stock_pool: cfg.stock_pool || resp.stock_pool_id || '',
      initial_capital: cfg.initial_capital || resp.initial_capital || 1000000,
      created_at: cfg.created_at || resp.created_at || '',
      rebalance_freq: cfg.rebalance_freq || resp.rebalance_freq || 'monthly',
    }
    // Run backtest for factor strategies (ML backtest needs torch on worker)
    if (!isMlStrategy) {
      await runBacktest()
    }
  } catch(e: any) {
    error.value = e?.response?.data?.detail || e?.message || 'Failed to load strategy'
  } finally { loading.value = false }
}

async function runBacktest() {
  if (!strategy.value) return
  perfLoading.value = true
  try {
    const resp = await strategyBacktestApi.run({
      factors: strategy.value.factors,
      stock_pool: strategy.value.stock_pool || undefined,
      method: strategy.value.method,
      top_n: strategy.value.top_n,
      initial_capital: strategy.value.initial_capital,
      rebalance_freq: strategy.value.rebalance_freq || 'monthly',
    }) as any

    const metrics = resp.metrics || resp
    const equity = resp.equity_curve || resp.equity || []

    btResult.value = {
      sharpe: metrics.sharpe_ratio ?? metrics.sharpe ?? 0,
      annual_return: metrics.annual_return ?? 0,
      max_drawdown: metrics.max_drawdown ?? 0,
      win_rate: metrics.win_rate ?? 0,
      total_return: metrics.total_return ?? 0,
      volatility: metrics.volatility ?? 0,
      sortino: metrics.sortino_ratio ?? 0,
      calmar: metrics.calmar_ratio ?? 0,
      total_trades: metrics.total_trades ?? metrics.trade_count ?? 0,
      equity_curve: equity.map((e: any) => ({
        date: e.date || e[0],
        value: typeof e.value === 'number' ? e.value : e[1] || 0,
      })),
    }

    await nextTick()
    renderCharts()
  } catch(e: any) {
    console.error('Backtest failed:', e)
    btResult.value = null
  } finally { perfLoading.value = false }
}

function renderCharts() {
  const eqData = btResult.value?.equity_curve
  if (!eqData?.length) return

  const dates = eqData.map((p: any) => p.date)
  const values = eqData.map((p: any) => p.value)

  // Equity curve
  const eqEl = document.getElementById('perf-equity-chart')
  if (eqEl) {
    equityChart?.dispose()
    equityChart = echarts.init(eqEl)
    equityChart.setOption({
      grid: { top: 8, right: 16, bottom: 28, left: 56 },
      xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 }, axisLine: { show: false } },
      yAxis: { type: 'value', scale: true, splitLine: { lineStyle: { color: 'rgba(128,128,128,0.08)' } }, axisLabel: { fontSize: 9 } },
      tooltip: { trigger: 'axis' },
      series: [{
        type: 'line', data: values, smooth: true, showSymbol: false,
        lineStyle: { width: 2, color: '#3b82f6' },
        areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(59,130,246,0.2)' }, { offset: 1, color: 'rgba(59,130,246,0.02)' }] } },
      }],
    })
  }

  // Drawdown chart
  const ddEl = document.getElementById('perf-drawdown-chart')
  if (ddEl && values.length > 1) {
    const peak = [values[0]]
    const drawdowns = values.map((v: number, i: number) => {
      const p = i === 0 ? v : Math.max(peak[i - 1], v)
      peak.push(p)
      return (v - p) / p
    })
    drawdownChart?.dispose()
    drawdownChart = echarts.init(ddEl)
    drawdownChart.setOption({
      grid: { top: 8, right: 16, bottom: 28, left: 56 },
      xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 }, axisLine: { show: false } },
      yAxis: { type: 'value', scale: true, splitLine: { lineStyle: { color: 'rgba(128,128,128,0.08)' } }, axisLabel: { fontSize: 9, formatter: (v: number) => `${(v * 100).toFixed(0)}%` } },
      tooltip: { trigger: 'axis', valueFormatter: (v: number) => `${(v * 100).toFixed(2)}%` },
      series: [{
        type: 'bar', data: drawdowns,
        itemStyle: { color: (p: any) => p.value < 0 ? '#ef4444' : 'rgba(16,185,129,0.3)' },
        barMaxWidth: 4,
      }],
    })
  }
}

function disposeCharts() {
  equityChart?.dispose(); equityChart = null
  drawdownChart?.dispose(); drawdownChart = null
}

function handleResize() { equityChart?.resize(); drawdownChart?.resize() }

async function loadAccounts() {
  try {
    const accts = await paperApi.listAccounts() as any
    accounts.value = Array.isArray(accts) ? accts : (accts as any).accounts || []
    if (accounts.value.length > 0) deployTarget.value = accounts.value[0].id
  } catch(e) { accounts.value = [] }
}

async function deploy() {
  if (!strategy.value || !deployTarget.value) return
  deployLoading.value = true; deployResult.value = 'idle'; deployError.value = ''
  try {
    if (strategy.value.type === 'ml') {
      await studioApi.deploy({ strategy_id: strategy.value.id, account_ids: [deployTarget.value], execution_mode: 'paper' })
    } else {
      await factorStrategyApi.deploy(strategy.value.id, { account_id: deployTarget.value })
    }
    deployResult.value = 'success'
    setTimeout(() => router.push(`/trading/accounts/${deployTarget.value}`), 1500)
  } catch(e: any) {
    deployError.value = e?.response?.data?.detail || 'Deploy failed'
    deployResult.value = 'error'
  } finally { deployLoading.value = false }
}

async function deleteStrategy() {
  if (!strategy.value || !confirm(`Delete strategy "${strategy.value.name}"?`)) return
  try { await factorStrategyApi.delete(strategy.value.id); router.push('/strategies') }
  catch (e: any) { alert(e?.response?.data?.detail || 'Delete failed') }
}

async function loadSourceCode() {
  if (!strategy.value) return
  codeLoading.value = true
  showCode.value = true
  try {
    // Try studio API first (ML strategies)
    const resp = await studioApi.getStrategy(strategy.value.id) as any
    if (resp?.code) {
      strategyCode.value = resp.code
      return
    }
  } catch {
    // Fallback: try factor strategy API
    try {
      const resp = await factorStrategyApi.get(strategy.value.id) as any
      strategyCode.value = resp.code || resp.source || ''
    } catch {
      strategyCode.value = '# Source code not available'
    }
  } finally {
    codeLoading.value = false
  }
}

function methodLabel(m: string) {
  return { equal_weight: 'Equal Weight', ic_weight: 'IC Weight', ir_weight: 'IR Weight', PPO: 'PPO' }[m] || m || '—'
}

function fmtDate(d: string | null) {
  if (!d) return '—'
  return d.slice(5, 16).replace('T', ' ')
}

function fmtCapital(n: number) {
  return n.toLocaleString('en-US', { style: 'currency', currency: 'CNY', maximumFractionDigits: 0 })
}

function fmtPct(n: number | null | undefined) {
  if (n == null) return '—'
  return `${(n >= 0 ? '+' : '')}${(n * 100).toFixed(2)}%`
}

function fmtNum(n: number | null | undefined, decimals = 2) {
  if (n == null) return '—'
  return n.toFixed(decimals)
}

const isProfitable = computed(() => (btResult.value?.annual_return ?? 0) > 0)

onMounted(async () => {
  await Promise.all([loadStrategy(), loadAccounts()])
  window.addEventListener('resize', handleResize)
})

onUnmounted(() => {
  disposeCharts()
  window.removeEventListener('resize', handleResize)
})

watch(() => route.params.id, async (id) => {
  if (id) await loadStrategy()
})
</script>

<template>
  <!-- Loading -->
  <div v-if="loading" class="page-loading">
    <div class="spinner"></div>
    <p>Loading strategy...</p>
  </div>

  <!-- Error -->
  <div v-else-if="error" class="page-error">
    <div class="error-icon">⚠</div>
    <h3>Failed to Load Strategy</h3>
    <p>{{ error }}</p>
    <div class="error-actions">
      <button class="btn btn-sm" @click="loadStrategy()">Retry</button>
      <button class="btn btn-sm btn-ghost" @click="router.push('/strategies')">Back to List</button>
    </div>
  </div>

  <!-- Strategy detail -->
  <div v-else-if="strategy" class="strategy-page">
    <!-- Page header -->
    <div class="page-header">
      <div>
        <button class="back-btn" @click="router.push('/strategies')">← Back</button>
        <h2>{{ strategy.name }}</h2>
        <span class="id-tag">{{ strategy.id }}</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-sm btn-secondary" @click="runBacktest()" :disabled="perfLoading">⟳ Re-Backtest</button>
        <button class="btn btn-sm btn-deploy" @click="showDeploy = true">▶ Deploy</button>
        <button class="btn btn-sm btn-ghost btn-danger" @click="deleteStrategy()">Delete</button>
      </div>
    </div>

    <!-- Summary bar -->
    <div class="summary-bar">
      <div class="summary-item" v-if="strategy.type === 'factor'">
        <span class="summary-label">Factors</span>
        <span class="summary-val">{{ strategy.factors?.length || 0 }}</span>
      </div>
      <div class="summary-item" v-if="strategy.type === 'ml'">
        <span class="summary-label">Model</span>
        <span class="summary-val mono" style="font-size:10px">{{ strategy.model_id || '—' }}</span>
      </div>
      <div class="summary-divider"></div>
      <div class="summary-item">
        <span class="summary-label">Method</span>
        <span class="summary-val">{{ methodLabel(strategy.method) }}</span>
      </div>
      <div class="summary-divider"></div>
      <div class="summary-item">
        <span class="summary-label">Holdings</span>
        <span class="summary-val">Top {{ strategy.top_n }}</span>
      </div>
      <div class="summary-divider"></div>
      <div class="summary-item">
        <span class="summary-label">Capital</span>
        <span class="summary-val mono">{{ fmtCapital(strategy.initial_capital) }}</span>
      </div>
      <div class="summary-divider"></div>
      <div class="summary-item">
        <span class="summary-label">Stock Pool</span>
        <span class="summary-val">{{ strategy.stock_pool || 'All Stocks' }}</span>
      </div>
      <div class="summary-divider"></div>
      <div class="summary-item">
        <span class="summary-label">Created</span>
        <span class="summary-val">{{ fmtDate(strategy.created_at) }}</span>
      </div>
    </div>

    <!-- Content layout -->
    <div class="content-layout">
      <!-- Sidebar -->
      <aside class="sidebar-panel">
        <div class="sidebar-section">
          <div class="section-title">Factors</div>
          <div class="factor-list">
            <span
              v-for="f in strategy.factors"
              :key="f"
              class="factor-chip"
              @click="router.push(`/factor/${encodeURIComponent(f)}`)"
            >{{ f }}</span>
          </div>
          <p v-if="!strategy.factors?.length" class="empty-note">No factors configured</p>
        </div>

        <div class="sidebar-section">
          <div class="section-title">Quick Actions</div>
          <button class="sidebar-btn" @click="runBacktest()">⟳ Re-run Backtest</button>
          <button class="sidebar-btn" @click="showDeploy = true">▶ Deploy to Paper</button>
          <button class="sidebar-btn" @click="loadSourceCode()">📄 View Source Code</button>
        </div>
      </aside>

      <!-- Main panel -->
      <main class="main-panel">
        <!-- Backtest running -->
        <div v-if="perfLoading" class="perf-loading-area">
          <div class="spinner"></div>
          <p>Running strategy backtest...</p>
        </div>

        <!-- Backtest results -->
        <template v-else-if="btResult">
          <!-- REAL metrics grid -->
          <div class="perf-metrics">
            <div class="perf-card">
              <span class="perf-label">Sharpe</span>
              <span class="perf-value" :class="btResult.sharpe >= 1 ? 'pos' : btResult.sharpe <= 0 ? 'neg' : ''">{{ fmtNum(btResult.sharpe) }}</span>
            </div>
            <div class="perf-card">
              <span class="perf-label">Ann. Return</span>
              <span class="perf-value" :class="btResult.annual_return >= 0 ? 'pos' : 'neg'">{{ fmtPct(btResult.annual_return) }}</span>
            </div>
            <div class="perf-card">
              <span class="perf-label">Max Drawdown</span>
              <span class="perf-value neg">{{ fmtPct(btResult.max_drawdown) }}</span>
            </div>
            <div class="perf-card">
              <span class="perf-label">Win Rate</span>
              <span class="perf-value">{{ fmtPct(btResult.win_rate) }}</span>
            </div>
            <div class="perf-card">
              <span class="perf-label">Total Return</span>
              <span class="perf-value" :class="btResult.total_return >= 0 ? 'pos' : 'neg'">{{ fmtPct(btResult.total_return) }}</span>
            </div>
            <div class="perf-card">
              <span class="perf-label">Sortino</span>
              <span class="perf-value" :class="btResult.sortino >= 1 ? 'pos' : btResult.sortino <= 0 ? 'neg' : ''">{{ fmtNum(btResult.sortino) }}</span>
            </div>
            <div class="perf-card">
              <span class="perf-label">Calmar</span>
              <span class="perf-value" :class="btResult.calmar >= 1 ? 'pos' : btResult.calmar <= 0 ? 'neg' : ''">{{ fmtNum(btResult.calmar) }}</span>
            </div>
            <div class="perf-card">
              <span class="perf-label">Volatility</span>
              <span class="perf-value">{{ fmtPct(btResult.volatility) }}</span>
            </div>
            <div class="perf-card">
              <span class="perf-label">Trades</span>
              <span class="perf-value" style="font-size:16px;">{{ btResult.total_trades }}</span>
            </div>
          </div>

          <!-- REAL Equity Curve -->
          <div class="perf-chart" v-if="btResult.equity_curve?.length">
            <div class="perf-chart-header">
              <span class="section-title">Equity Curve</span>
              <span class="perf-chart-note">(backtested from {{ btResult.equity_curve[0]?.date }} to {{ btResult.equity_curve[btResult.equity_curve.length - 1]?.date }})</span>
            </div>
            <div id="perf-equity-chart" class="chart"></div>
          </div>

          <!-- Drawdown Chart -->
          <div class="perf-chart" v-if="btResult.equity_curve?.length > 1">
            <div class="perf-chart-header">
              <span class="section-title">Drawdown</span>
            </div>
            <div id="perf-drawdown-chart" class="chart"></div>
          </div>

          <!-- Factor IC context -->
          <div class="perf-context">
            <div class="section-title">Factor Context</div>
            <p class="context-hint">Individual factor IC values for the selected stock pool.</p>
          </div>
        </template>

        <!-- No data -->
        <div v-else class="perf-empty">
          <p>No backtest data yet.</p>
          <button class="btn btn-sm" @click="runBacktest()" :disabled="perfLoading">Run Backtest</button>
        </div>
      </main>
    </div>

    <!-- Deploy panel -->
    <div v-if="showDeploy" class="deploy-panel">
      <div class="deploy-header">
        <h3>Deploy to Paper Trading</h3>
        <button class="close-btn" @click="showDeploy = false">✕</button>
      </div>
      <div v-if="deployResult === 'success'" class="msg-success">
        ✓ Deployed successfully! Redirecting...
      </div>
      <div v-else-if="deployResult === 'error'" class="msg-error">
        <strong>Deployment failed:</strong> {{ deployError }}
        <button class="btn btn-xs" @click="deployResult = 'idle'">Try Again</button>
      </div>
      <template v-else>
        <div class="deploy-form">
          <div class="form-row">
            <label class="form-label">Paper Trading Account</label>
            <select v-model="deployTarget" class="af-select">
              <option value="">— Select Account —</option>
              <option v-for="a in accounts" :key="a.id" :value="a.id">{{ a.name }} ({{ a.id }})</option>
            </select>
          </div>
          <div class="deploy-summary-row">
            <span class="summary-kv"><span>Strategy:</span><span class="mono">{{ strategy.name }}</span></span>
            <span class="summary-kv"><span>Factors:</span><span>{{ strategy.factors?.length || 0 }}</span></span>
            <span class="summary-kv"><span>Method:</span><span>{{ methodLabel(strategy.method) }}</span></span>
            <span class="summary-kv"><span>Holdings:</span><span>Top {{ strategy.top_n }}</span></span>
          </div>
          <button class="btn btn-primary btn-full" :disabled="deployLoading" @click="deploy()">
            {{ deployLoading ? 'Deploying...' : '▶ Deploy Strategy' }}
          </button>
        </div>
      </template>
    </div>

    <!-- Source Code Panel -->
    <div v-if="showCode" class="card source-panel">
      <div class="source-header">
        <h3>Source Code</h3>
        <button class="close-btn" @click="showCode = false">✕</button>
      </div>
      <div v-if="codeLoading" class="source-loading">Loading source code...</div>
      <pre v-else class="source-code"><code>{{ strategyCode }}</code></pre>
    </div>
  </div>

  <!-- Empty fallback -->
  <div v-else class="page-empty">
    <div class="empty-icon">📋</div>
    <h3>Strategy Not Found</h3>
    <button class="btn btn-sm" @click="router.push('/strategies')">Back to Strategies</button>
  </div>
</template>

<style scoped>
.strategy-page { padding-bottom: 24px; }

.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.page-header h2 { margin: 0; font-size: 18px; }
.back-btn { background: none; border: none; color: var(--text2); cursor: pointer; font-size: 12px; padding: 0; margin-bottom: 4px; display: block; }
.back-btn:hover { color: var(--text); }
.id-tag { font-size: 10px; color: var(--text2); background: var(--hover); padding: 2px 6px; border-radius: 3px; font-family: var(--mono); margin-left: 8px; }
.header-actions { display: flex; gap: 6px; }

.summary-bar { display: flex; align-items: center; gap: 0; padding: 10px 16px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); margin-bottom: 16px; }
.summary-item { display: flex; flex-direction: column; align-items: center; min-width: 0; }
.summary-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.summary-val { font-size: 14px; font-weight: 600; }
.summary-val.mono { font-family: var(--mono); font-size: 12px; }
.summary-divider { width: 1px; height: 28px; background: var(--border); margin: 0 16px; flex-shrink: 0; }

.content-layout { display: grid; grid-template-columns: 220px 1fr; gap: 16px; align-items: start; }

.sidebar-panel { display: flex; flex-direction: column; gap: 12px; }
.sidebar-section { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; }
.section-title { font-size: 11px; font-weight: 600; color: var(--text2); text-transform: uppercase; letter-spacing: 0.04em; margin-bottom: 8px; }

.factor-list { display: flex; flex-direction: column; gap: 4px; }
.factor-chip { font-size: 11px; padding: 4px 8px; background: var(--hover); border-radius: 4px; font-family: var(--mono); cursor: pointer; text-align: center; transition: all 0.15s; }
.factor-chip:hover { background: var(--primary); color: white; }
.empty-note { font-size: 11px; color: var(--text2); text-align: center; padding: 8px; }

.sidebar-btn { display: block; width: 100%; padding: 6px 10px; margin-top: 4px; font-size: 12px; text-align: left; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); cursor: pointer; transition: all 0.15s; }
.sidebar-btn:hover { border-color: var(--primary); color: var(--primary); background: rgba(59,130,246,0.05); }

/* Performance Panel */
.main-panel { min-width: 0; }
.perf-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.perf-loading { font-size: 11px; color: var(--text2); }

.perf-metrics { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 12px; }
@media (max-width: 900px) { .perf-metrics { grid-template-columns: repeat(2, 1fr); } }
.perf-card { text-align: center; padding: 14px 10px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.perf-label { font-size: 10px; color: var(--text2); text-transform: uppercase; display: block; margin-bottom: 4px; }
.perf-value { font-size: 20px; font-weight: 700; display: block; }
.perf-value.pos { color: #059669; }
.perf-value.neg { color: #dc2626; }

.perf-chart { margin-bottom: 12px; }
.perf-chart-header { display: flex; align-items: baseline; gap: 8px; margin-bottom: 6px; }
.perf-chart-note { font-size: 10px; color: var(--text3); }
.chart { height: 220px; width: 100%; }
.perf-context { margin-top: 12px; padding: 12px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.context-hint { font-size: 11px; color: var(--text3); margin: 0; }

.perf-loading-area { text-align: center; padding: 40px; color: var(--text2); }
.perf-empty { text-align: center; padding: 40px; color: var(--text2); }

/* Deploy */
.deploy-panel { margin-top: 16px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px; }
.deploy-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.deploy-header h3 { margin: 0; font-size: 14px; }
.close-btn { background: none; border: none; color: var(--text2); cursor: pointer; font-size: 16px; }
.close-btn:hover { color: var(--text); }

.deploy-form { max-width: 500px; }
.form-row { margin-bottom: 10px; }
.form-label { display: block; font-size: 12px; color: var(--text2); margin-bottom: 4px; }
.af-select { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.deploy-summary-row { display: flex; gap: 16px; flex-wrap: wrap; padding: 8px 12px; background: var(--bg); border-radius: 6px; margin-bottom: 12px; }
.summary-kv { font-size: 12px; display: flex; gap: 4px; }
.summary-kv span:first-child { color: var(--text2); }
.summary-kv .mono { font-family: var(--mono); }
.btn-full { width: 100%; }

.msg-success { background: #d1fae5; color: #065f46; padding: 12px; border-radius: 6px; text-align: center; font-weight: 600; font-size: 13px; margin-bottom: 12px; }
.msg-error { background: #fee2e2; color: #991b1b; padding: 12px; border-radius: 6px; font-size: 12px; margin-bottom: 12px; }

.source-panel { margin-top: 16px; padding: 0; overflow: hidden; }
.source-header { display: flex; justify-content: space-between; align-items: center; padding: 12px 16px; border-bottom: 1px solid var(--border); }
.source-header h3 { margin: 0; font-size: 14px; }
.source-loading { padding: 24px; text-align: center; color: var(--text2); font-size: 13px; }
.source-code { padding: 16px; margin: 0; font-family: var(--mono); font-size: 11px; line-height: 1.5; overflow-x: auto; max-height: 500px; background: var(--bg); color: var(--text); }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; transition: opacity 0.15s; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: var(--primary); }
.btn-secondary { background: #555; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 8px; font-size: 10px; background: #444; color: #ccc; }
.btn-deploy { background: var(--green); color: white; }
.btn-ghost { background: transparent; border: 1px solid var(--border); color: var(--text2); }
.btn-ghost:hover { border-color: var(--text2); color: var(--text); opacity: 1; }
.btn-danger { border-color: var(--red); color: var(--red); }
.btn-danger:hover { background: var(--red); color: white; opacity: 1; }

.page-loading, .page-error, .page-empty { text-align: center; padding: 80px; }
.error-icon, .empty-icon { font-size: 48px; margin-bottom: 12px; }
.page-error h3, .page-empty h3 { margin: 0 0 8px; }
.page-error p, .page-empty p { margin: 0 0 16px; color: var(--text2); }
.error-actions { display: flex; gap: 8px; justify-content: center; }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

.pos { color: #059669; }
.neg { color: #dc2626; }
.mono { font-family: var(--mono); font-size: 11px; }
.af { width: 100%; border-collapse: collapse; }
</style>
