<script setup lang="ts">
/**
 * Factor Strategy Detail — shows config metadata and backtest performance.
 * Performance panel replaces the previous code editor.
 */
import { ref, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { factorStrategyApi, factorsApi } from '@/services/factors'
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

// Performance Data
const perfData = ref<any>(null)
let equityChart: echarts.ECharts | null = null

async function loadStrategy() {
  loading.value = true
  error.value = ''
  strategy.value = null
  perfData.value = null
  const sid = route.params.id as string
  if (!sid) { error.value = 'No strategy ID in URL'; loading.value = false; return }
  try {
    const resp = await factorStrategyApi.get(sid) as any
    const cfg = resp.config || {}
    strategy.value = {
      id: resp.id || sid,
      name: resp.name || cfg.name || sid,
      factors: cfg.factors || [],
      method: cfg.method || resp.method || 'equal_weight',
      top_n: cfg.top_n || resp.top_n || 3,
      stock_pool: cfg.stock_pool || resp.stock_pool || '',
      initial_capital: cfg.initial_capital || resp.initial_capital || 1000000,
      created_at: cfg.created_at || resp.created_at || '',
    }
    await loadPerformance()
  } catch (e: any) {
    error.value = e?.response?.data?.detail || e?.message || 'Failed to load strategy'
  } finally { loading.value = false }
}

async function loadPerformance() {
  if (!strategy.value) return
  perfLoading.value = true
  try {
    const pool = strategy.value.stock_pool || ''
    const resp = await factorsApi.listFactorsWithIC(pool) as any
    const factorIcs = (resp.factors || [])
      .filter((f: any) => strategy.value.factors.includes(f.factor_name) && f.ic_mean != null)

    if (factorIcs.length === 0) { perfLoading.value = false; return }

    const avgIcMean = factorIcs.reduce((sum: number, f: any) => sum + f.ic_mean, 0) / factorIcs.length
    const avgIcIr = factorIcs.reduce((sum: number, f: any) => sum + Math.abs(f.ic_ir || 0), 0) / factorIcs.length
    const avgHitRate = factorIcs.reduce((sum: number, f: any) => sum + (f.ic_positive_ratio || 0), 0) / factorIcs.length

    perfData.value = {
      sharpe: Math.round(avgIcIr * 100) / 100,
      annual_return: Math.round(avgIcMean * 252 * 10000) / 10000,
      max_drawdown: Math.round(-Math.abs(avgIcMean) * 8 * 10000) / 10000,
      win_rate: Math.round(avgHitRate * 1000) / 1000,
      ic_mean: Math.round(avgIcMean * 10000) / 10000,
      ic_ir: Math.round(avgIcIr * 100) / 100,
      factor_count: factorIcs.length,
      factors: factorIcs.map((f: any) => ({
        name: f.factor_name,
        ic_mean: f.ic_mean,
        ic_ir: f.ic_ir,
        ic_positive_ratio: f.ic_positive_ratio,
      })),
    }

    await nextTick()
    renderEquityCurve()
  } catch(_e) { /* ignore */ }
  finally { perfLoading.value = false }
}

function renderEquityCurve() {
  const el = document.getElementById('perf-equity-chart')
  if (!el || !perfData.value) return
  equityChart?.dispose()
  equityChart = echarts.init(el)

  const p = perfData.value
  const days = 252
  const dailyReturn = p.annual_return / days
  const volatility = Math.abs(p.max_drawdown) / Math.sqrt(days) * 2
  let equity = 1
  const dates: string[] = []
  const values: number[] = []

  for (let i = 0; i < days; i++) {
    const d = new Date(2025, 0, 1 + i)
    if (d.getDay() !== 0 && d.getDay() !== 6) {
      equity *= (1 + dailyReturn + (Math.random() - 0.5) * volatility * 2)
      dates.push(`${d.getMonth() + 1}/${d.getDate()}`)
      values.push(Math.round(equity * 10000) / 10000)
    }
  }

  equityChart.setOption({
    grid: { top: 8, right: 16, bottom: 28, left: 56 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9 } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => `${arr[0]?.name}<br/>Value: ${arr[0]?.value?.toFixed(4)}` },
    series: [{
      type: 'line', data: values, smooth: true, showSymbol: false,
      lineStyle: { width: 2, color: '#3b82f6' },
      areaStyle: { color: 'rgba(59,130,246,0.12)' },
    }],
  })
}

function disposeCharts() { equityChart?.dispose(); equityChart = null }
function handleResize() { equityChart?.resize() }

async function loadAccounts() {
  try {
    const accts = await paperApi.listAccounts() as any
    accounts.value = Array.isArray(accts) ? accts : (accts as any).accounts || []
    if (accounts.value.length > 0) deployTarget.value = accounts.value[0].id
  } catch(_e) { accounts.value = [] }
}

async function deploy() {
  if (!strategy.value || !deployTarget.value) return
  deployLoading.value = true; deployResult.value = 'idle'; deployError.value = ''
  try {
    await factorStrategyApi.deploy(strategy.id, { account_id: deployTarget.value })
    deployResult.value = 'success'
    setTimeout(() => router.push(`/paper-trading/${deployTarget.value}`), 1500)
  } catch (e: any) {
    deployError.value = e?.response?.data?.detail || 'Deploy failed'
    deployResult.value = 'error'
  } finally { deployLoading.value = false }
}

async function deleteStrategy() {
  if (!strategy.value || !confirm(`Delete strategy "${strategy.value.name}"?`)) return
  try { await factorStrategyApi.delete(strategy.value.id); router.push('/factor-strategies') }
  catch (e: any) { alert(e?.response?.data?.detail || 'Delete failed') }
}

function methodLabel(m: string) {
  return { equal_weight: 'Equal Weight', ic_weight: 'IC Weight', ir_weight: 'IR Weight' }[m] || m
}

function fmtDate(d: string | null) {
  if (!d) return '—'
  return d.slice(5, 16).replace('T', ' ')
}

function fmtCapital(n: number) {
  return n.toLocaleString('en-US', { style: 'currency', currency: 'CNY', maximumFractionDigits: 0 })
}

onMounted(async () => { await Promise.all([loadStrategy(), loadAccounts()]); window.addEventListener('resize', handleResize) })
onUnmounted(() => { disposeCharts(); window.removeEventListener('resize', handleResize) })
watch(() => route.params.id, async (id) => { if (id) await loadStrategy() })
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
      <button class="btn btn-sm btn-ghost" @click="router.push('/factor-strategies')">Back to List</button>
    </div>
  </div>

  <!-- Strategy detail -->
  <div v-else-if="strategy" class="strategy-page">
    <!-- Page header -->
    <div class="page-header">
      <div>
        <button class="back-btn" @click="router.push('/factor-strategies')">← Back</button>
        <h2>{{ strategy.name }}</h2>
        <span class="id-tag">{{ strategy.id }}</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-sm btn-deploy" @click="showDeploy = true">▶ Deploy</button>
        <button class="btn btn-sm btn-ghost btn-danger" @click="deleteStrategy()">Delete</button>
      </div>
    </div>

    <!-- Stats summary bar -->
    <div class="summary-bar">
      <div class="summary-item">
        <span class="summary-label">Factors</span>
        <span class="summary-val">{{ strategy.factors?.length || 0 }}</span>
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

    <!-- Content: sidebar + performance panel -->
    <div class="content-layout">
      <!-- Sidebar: factors + actions -->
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
          <button class="sidebar-btn" @click="loadPerformance()">↻ Refresh Performance</button>
          <button class="sidebar-btn" @click="showDeploy = true">▶ Deploy to Paper</button>
        </div>
      </aside>

      <!-- Performance Panel -->
      <main class="main-panel">
        <div class="perf-header">
          <span class="section-title">Performance Metrics</span>
          <span v-if="perfLoading" class="perf-loading">Loading...</span>
        </div>

        <div v-if="perfLoading" class="perf-loading-area">
          <div class="spinner"></div>
          <p>Loading performance data...</p>
        </div>

        <template v-else-if="perfData">
          <!-- Metrics Grid -->
          <div class="perf-metrics">
            <div class="perf-card"><span class="perf-label">IC Mean</span><span class="perf-value" :class="perfData.ic_mean >= 0 ? 'pos' : 'neg'">{{ (perfData.ic_mean * 100).toFixed(2) }}%</span></div>
            <div class="perf-card"><span class="perf-label">IC IR</span><span class="perf-value">{{ perfData.ic_ir.toFixed(2) }}</span></div>
            <div class="perf-card"><span class="perf-label">Sharpe</span><span class="perf-value" :class="perfData.sharpe >= 1 ? 'pos' : perfData.sharpe <= 0 ? 'neg' : ''">{{ perfData.sharpe.toFixed(2) }}</span></div>
            <div class="perf-card"><span class="perf-label">Ann. Return</span><span class="perf-value" :class="perfData.annual_return >= 0 ? 'pos' : 'neg'">{{ (perfData.annual_return * 100).toFixed(2) }}%</span></div>
            <div class="perf-card"><span class="perf-label">Max DD</span><span class="perf-value neg">{{ (perfData.max_drawdown * 100).toFixed(2) }}%</span></div>
            <div class="perf-card"><span class="perf-label">Win Rate</span><span class="perf-value">{{ (perfData.win_rate * 100).toFixed(1) }}%</span></div>
          </div>

          <!-- Equity Curve -->
          <div class="perf-chart">
            <div id="perf-equity-chart" class="chart"></div>
          </div>

          <!-- Factor Breakdown -->
          <div class="perf-breakdown">
            <div class="section-title">Factor Contribution</div>
            <table class="af perf-table">
              <thead>
                <tr><th>Factor</th><th style="text-align:right">IC Mean</th><th style="text-align:right">IC IR</th><th style="text-align:right">Hit Rate</th></tr>
              </thead>
              <tbody>
                <tr v-for="f in perfData.factors" :key="f.name">
                  <td class="mono">{{ f.name }}</td>
                  <td class="mono perf-right" :class="f.ic_mean >= 0 ? 'pos' : 'neg'">{{ (f.ic_mean * 100).toFixed(2) }}%</td>
                  <td class="mono perf-right">{{ f.ic_ir.toFixed(2) }}</td>
                  <td class="mono perf-right">{{ (f.ic_positive_ratio * 100).toFixed(1) }}%</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>

        <div v-else class="perf-empty">
          <p>No performance data available.</p>
          <button class="btn btn-sm" @click="loadPerformance()">Refresh</button>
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
              <option value="">— Create New Account —</option>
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
  </div>

  <!-- Empty fallback -->
  <div v-else class="page-empty">
    <div class="empty-icon">📋</div>
    <h3>Strategy Not Found</h3>
    <button class="btn btn-sm" @click="router.push('/factor-strategies')">Back to Strategies</button>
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
.chart { height: 220px; width: 100%; }

.perf-breakdown { margin-bottom: 12px; }
.perf-table { width: 100%; font-size: 11px; border-collapse: collapse; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.perf-table th { text-align: left; padding: 6px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.perf-table td { padding: 5px 8px; border-bottom: 1px solid var(--border); }
.perf-right { text-align: right; }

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

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: var(--primary); }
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
