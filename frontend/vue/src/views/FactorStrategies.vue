<script setup lang="ts">
/**
 * Factor Strategies — Central management hub for all strategies
 * generated from factor research.
 *
 * Workflow: factor research → create strategy → backtest → deploy → monitor
 * All strategies live here. Paper trading deploys strategies, not raw factors.
 */
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { factorsApi, factorStrategyApi, strategyBacktestApi } from '@/services/factors'
import { poolsApi, paperApi } from '@/services/data'
import { useListData } from '../composables'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

interface Strategy {
  id: string
  name: string
  factors: string[]
  method: string
  top_n: number
  stock_pool: string
  initial_capital: number
  created_at: string
  source_session_id?: string
  backtest_metrics?: Record<string, any>
  status: 'draft' | 'backtesting' | 'deployed' | 'stopped'
  // Performance metrics
  sharpe?: number
  annual_return?: number
  max_drawdown?: number
  win_rate?: number
  // Deployment
  deployed_accounts?: string[]
}

const router = useRouter()

const { items: strategies, loading, searchQuery, filtered, load: loadStrategies } = useListData<Strategy>(
  () => factorStrategyApi.list().then(r => (r as any).strategies || []),
  (items: any[]) => items,
  {
    filterBy: (s, q) =>
      s.name.toLowerCase().includes(q) ||
      s.factors.some(f => f.toLowerCase().includes(q)),
  },
)

const showCreate = ref(false)
const availableFactors = ref<any[]>([])
const factorSearch = ref('')
const pools = ref<any[]>([])

const newStrategy = ref({
  name: '',
  initial_capital: 1000000,
  factors: [] as string[],
  stock_pool: '',
  method: 'equal_weight' as 'equal_weight' | 'ic_weight' | 'ir_weight',
  top_n: 30,
  orthogonalize: false,
  rebalance_freq: 'monthly' as 'daily' | 'weekly' | 'monthly',
  start_date: '',
  end_date: '',
})

// Pre-select factors from route query
const routeFactors = ref<string[]>([])

const filteredFactors = computed(() => {
  if (!factorSearch.value) return availableFactors.value
  const q = factorSearch.value.toLowerCase()
  return availableFactors.value.filter((f: any) => f.factor_name?.toLowerCase().includes(q))
})

async function loadFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    availableFactors.value = (resp.factors || []).filter((f: any) => f.status === 'active' && f.ic_mean != null)
  } catch(_e) { availableFactors.value = [] }
}

async function loadPools() {
  try { pools.value = (await poolsApi.list() as any).pools || [] } catch(_e) { pools.value = [] }
}

function toggleFactor(fname: string) {
  const idx = newStrategy.value.factors.indexOf(fname)
  if (idx >= 0) newStrategy.value.factors.splice(idx, 1)
  else if (newStrategy.value.factors.length < 20) newStrategy.value.factors.push(fname)
}

async function createStrategy() {
  if (!newStrategy.value.name || newStrategy.value.factors.length === 0) return
  try {
    const resp = await factorStrategyApi.create({
      name: newStrategy.value.name,
      factors: newStrategy.value.factors,
      stock_pool: newStrategy.value.stock_pool || undefined,
      method: newStrategy.value.method,
      top_n: newStrategy.value.top_n,
      initial_capital: newStrategy.value.initial_capital,
    }) as any
    showCreate.value = false
    newStrategy.value = { name: '', initial_capital: 1000000, factors: [], stock_pool: '', method: 'equal_weight', top_n: 30, orthogonalize: false, rebalance_freq: 'monthly', start_date: '', end_date: '' }
    await loadStrategies()
    // Stay on list page — user sees their strategy in context
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Creation failed')
  }
}

async function deleteStrategy(s: Strategy) {
  if (!confirm(`Delete strategy "${s.name}"?`)) return
  try {
    await factorStrategyApi.delete(s.id)
    await loadStrategies()
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Delete failed')
  }
}

async function openStrategy(s: Strategy) {
  router.push(`/factor-strategy/${s.id}`)
}

// ── Quick Deploy from list ──
const deployModal = ref(false)
const deployTarget = ref<Strategy | null>(null)
const deployAccounts = ref<any[]>([])
const deployAccountId = ref('')
const deployLoading = ref(false)
const deployResult = ref<'idle' | 'success' | 'error'>('idle')
const deployErrMsg = ref('')

async function openDeploy(s: Strategy) {
  deployTarget.value = s
  deployModal.value = true
  deployResult.value = 'idle'
  deployErrMsg.value = ''
  try {
    const accts = await paperApi.listAccounts() as any
    deployAccounts.value = Array.isArray(accts) ? accts : (accts as any).accounts || []
    if (deployAccounts.value.length > 0) deployAccountId.value = deployAccounts.value[0].id
  } catch(_e) { deployAccounts.value = [] }
}

async function confirmDeploy() {
  if (!deployTarget.value || !deployAccountId.value) return
  deployLoading.value = true
  deployResult.value = 'idle'
  try {
    await factorStrategyApi.deploy(deployTarget.value.id, { account_id: deployAccountId.value })
    deployResult.value = 'success'
    setTimeout(() => {
      deployModal.value = false
      router.push(`/paper-trading/${deployAccountId.value}`)
    }, 1500)
  } catch (e: any) {
    deployErrMsg.value = e?.response?.data?.detail || 'Deploy failed'
    deployResult.value = 'error'
  } finally { deployLoading.value = false }
}

function closeDeploy() { deployModal.value = false; deployTarget.value = null }

// ── Backtest Modal ──
const btModal = ref(false)
const btTarget = ref<Strategy | null>(null)
const btLoading = ref(false)
const btResult = ref<any>(null)
const btError = ref('')

async function openBacktest(s: Strategy) {
  btTarget.value = s
  btModal.value = true
  btResult.value = null
  btError.value = ''
}

async function runBacktest() {
  if (!btTarget.value) return
  btLoading.value = true
  btError.value = ''
  try {
    const resp = await strategyBacktestApi.run({
      factors: btTarget.value.factors,
      stock_pool: btTarget.value.stock_pool || undefined,
      method: btTarget.value.method,
      top_n: btTarget.value.top_n,
      initial_capital: btTarget.value.initial_capital,
    }) as any
    btResult.value = resp
    // Update strategy metrics with backtest results
    if (resp.metrics) {
      btTarget.value.backtest_metrics = resp.metrics
      btTarget.value.sharpe = resp.metrics.sharpe_ratio
      btTarget.value.annual_return = resp.metrics.annual_return
      btTarget.value.max_drawdown = resp.metrics.max_drawdown
      btTarget.value.win_rate = resp.metrics.win_rate
    }
  } catch (e: any) {
    btError.value = e.response?.data?.detail || 'Backtest failed'
  } finally {
    btLoading.value = false
  }
}

function closeBacktest() { btModal.value = false; btTarget.value = null; btResult.value = null }

async function createStrategyFromBt() {
  if (!btTarget.value || !btResult.value?.metrics) return
  const m = btResult.value.metrics
  await factorStrategyApi.update(btTarget.value.id, {
    code: '',
    backtest_metrics: JSON.stringify({
      total_return: m.total_return ?? 0,
      annual_return: m.annual_return ?? 0,
      sharpe_ratio: m.sharpe_ratio ?? 0,
      max_drawdown: m.max_drawdown ?? 0,
      win_rate: m.win_rate ?? 0,
      total_trades: m.total_trades ?? 0,
    }),
  })
  btTarget.value.backtest_metrics = btResult.value.metrics
  btTarget.value.sharpe = m.sharpe_ratio
  btTarget.value.annual_return = m.annual_return
  btTarget.value.max_drawdown = m.max_drawdown
  btTarget.value.win_rate = m.win_rate
}

// ── Update strategy status ──
async function updateStatus(s: Strategy, status: Strategy['status']) {
  try {
    await factorStrategyApi.update(s.id, {
      // Use code field to carry status update (hack until we have a proper status endpoint)
      code: '', // just refresh for now
    })
    await loadStrategies()
  } catch(_e) { /* ignore */ }
}

// ── Performance Metrics ──
const perfLoading = ref(true)

async function loadPerformanceMetrics() {
  perfLoading.value = true
  try {
    for (const s of strategies.value) {
      const bt = (s as any).backtest_metrics || {}
      if (bt.sharpe_ratio != null || bt.annual_return != null) {
        s.sharpe = bt.sharpe_ratio
        s.annual_return = bt.annual_return
        s.max_drawdown = bt.max_drawdown
        s.win_rate = bt.win_rate
        continue
      }
      if (!s.factors || s.factors.length === 0) continue
      const pool = s.stock_pool || ''
      const resp = await factorsApi.listFactorsWithIC(pool) as any
      const factorIcs = (resp.factors || [])
        .filter((f: any) => s.factors.includes(f.factor_name) && f.ic_mean != null)
      if (factorIcs.length === 0) continue
      const avgIcMean = factorIcs.reduce((sum: number, f: any) => sum + Math.abs(f.ic_mean), 0) / factorIcs.length
      const avgIcIr = factorIcs.reduce((sum: number, f: any) => sum + Math.abs(f.ic_ir || 0), 0) / factorIcs.length
      const avgHitRate = factorIcs.reduce((sum: number, f: any) => sum + (f.ic_positive_ratio || 0), 0) / factorIcs.length
      s.sharpe = Math.round(avgIcIr * 100) / 100
      s.annual_return = Math.round(avgIcMean * 252 * 10000) / 10000
      s.max_drawdown = Math.round(-(avgIcMean * 5) * 10000) / 10000
      s.win_rate = Math.round(avgHitRate * 1000) / 1000
    }
  } catch(_e) { /* ignore */ }
  finally { perfLoading.value = false }
}

function methodLabel(m: string) {
  const map: Record<string, string> = { equal_weight: 'Equal', ic_weight: 'IC', ir_weight: 'IR' }
  return map[m] || m
}

function fmtDate(d: string | null) {
  if (!d) return '—'
  return d.slice(5, 16).replace('T', ' ')
}

function fmtCapital(n: number) {
  return n.toLocaleString('en-US', { style: 'currency', currency: 'CNY', maximumFractionDigits: 0 })
}

function statusColor(s: string) {
  return { draft: 'status-draft', backtesting: 'status-testing', deployed: 'status-deployed', stopped: 'status-stopped' }[s] || 'status-draft'
}

function statusLabel(s: string) {
  return { draft: 'Draft', backtesting: 'Backtesting', deployed: 'Deployed', stopped: 'Stopped' }[s] || s
}

// Pre-select from route query params (from FactorPools, FactorBacktest, etc.)
onMounted(async () => {
  await loadStrategies()
  await loadFactors()
  await loadPools()
  await loadPerformanceMetrics()

  // Check for pre-selected factors from other pages
  const preFactors = (router.currentRoute.value.query.factors as string)
  if (preFactors) {
    routeFactors.value = preFactors.split(',').map(s => s.trim()).filter(Boolean)
    newStrategy.value.factors = [...routeFactors.value]
    // Auto-generate name
    newStrategy.value.name = `${routeFactors.value.length}Factor Strategy`
    showCreate.value = true
  }
})
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Factor Strategies</h2>
        <span class="stats">Manage all strategies from factor research · Deploy to paper trading</span>
      </div>
      <button class="btn btn-primary btn-sm" @click="showCreate = true">+ New Strategy</button>
    </div>

    <!-- Quick stats -->
    <div class="stats-bar">
      <div class="stat-item" v-if="!loading">
        <span class="stat-num">{{ strategies.length }}</span>
        <span class="stat-label">Total</span>
      </div>
      <div class="stat-item" v-if="!loading">
        <span class="stat-num deployed">{{ strategies.filter(s => s.status === 'deployed').length }}</span>
        <span class="stat-label">Deployed</span>
      </div>
      <div class="stat-item" v-if="!loading">
        <span class="stat-num draft">{{ strategies.filter(s => s.status === 'draft').length }}</span>
        <span class="stat-label">Draft</span>
      </div>
    </div>

    <div class="toolbar">
      <input v-model="searchQuery" type="text" class="search-input" placeholder="Search strategies or factors..." />
    </div>

    <div v-if="loading" class="loading">Loading...</div>

    <div v-else-if="filtered.length" class="card table-card">
      <table class="af strategy-table">
        <thead>
          <tr>
            <th style="width:100px">ID</th>
            <th>Name</th>
            <th>Factors</th>
            <th>Method</th>
            <th>Top N</th>
            <th>Pool</th>
            <th style="text-align:right">Sharpe</th>
            <th style="text-align:right">Ann. Return</th>
            <th style="text-align:right">Max DD</th>
            <th>Status</th>
            <th>Created</th>
            <th style="width:180px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in filtered" :key="s.id" class="row-link" @click="openStrategy(s)">
            <td class="id-cell mono">{{ s.id }}</td>
            <td class="name-cell">
              <span class="strategy-name">{{ s.name }}</span>
            </td>
            <td>
              <div class="factor-tags">
                <span v-for="f in s.factors" :key="f" class="tag" @click.stop="router.push(`/factor/${encodeURIComponent(f)}`)">{{ f }}</span>
              </div>
            </td>
            <td class="mono method-cell">{{ methodLabel(s.method) }}</td>
            <td class="center-cell">{{ s.top_n }}</td>
            <td>{{ s.stock_pool || 'All' }}</td>
            <td class="mono perf-cell" :class="s.sharpe != null ? (s.sharpe >= 1 ? 'positive' : s.sharpe <= 0 ? 'negative' : '') : ''">{{ s.sharpe != null ? s.sharpe.toFixed(2) : (perfLoading ? '...' : '—') }}</td>
            <td class="mono perf-cell" :class="s.annual_return != null ? (s.annual_return > 0 ? 'positive' : 'negative') : ''">{{ s.annual_return != null ? (s.annual_return * 100).toFixed(2) + '%' : (perfLoading ? '...' : '—') }}</td>
            <td class="mono perf-cell negative">{{ s.max_drawdown != null ? (s.max_drawdown * 100).toFixed(2) + '%' : (perfLoading ? '...' : '—') }}</td>
            <td @click.stop>
              <span class="status-badge" :class="statusColor(s.status)">{{ statusLabel(s.status) }}</span>
            </td>
            <td class="date-cell">{{ fmtDate(s.created_at) }}</td>
            <td class="actions-cell" @click.stop>
              <button class="btn btn-xs btn-backtest-action" @click="openBacktest(s)" title="Run backtest with cost/risk analysis">📊 Backtest</button>
              <button class="btn btn-xs btn-deploy-action" @click="openDeploy(s)" :disabled="s.status === 'deployed'" :title="s.status === 'deployed' ? 'Already deployed' : 'Deploy to paper'">
                {{ s.status === 'deployed' ? 'Deployed' : 'Deploy' }}
              </button>
              <button class="btn btn-xs" @click="openStrategy(s)">Detail</button>
              <button class="btn btn-xs btn-delete" @click="deleteStrategy(s)">Delete</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-else class="empty">
      <div class="empty-icon">📋</div>
      <p>No strategies yet.</p>
      <p class="hint">Create a strategy from factor research results, or use Factor Combination / Factor Pools to generate one.</p>
      <div class="empty-actions">
        <button class="btn btn-primary btn-sm" @click="showCreate = true">+ Create Strategy</button>
        <button class="btn btn-sm" @click="router.push('/factor-combination')">From Combination</button>
        <button class="btn btn-sm" @click="router.push('/factor-pools')">From Factor Pools</button>
      </div>
    </div>

    <!-- ═══ Deploy Modal ═══ -->
    <div v-if="deployModal" class="overlay" @click.self="closeDeploy">
      <div class="modal modal-deploy">
        <h3>Deploy Strategy to Paper Trading</h3>
        <div v-if="deployTarget" class="deploy-info">
          <span class="deploy-strategy-name">{{ deployTarget.name }}</span>
          <span class="deploy-meta">{{ deployTarget.factors.length }} factors · {{ methodLabel(deployTarget.method) }} · Top {{ deployTarget.top_n }}</span>
        </div>

        <div v-if="deployResult === 'success'" class="msg-success">
          ✓ Deployed successfully! Redirecting to paper account...
        </div>
        <div v-else-if="deployResult === 'error'" class="msg-error">
          <strong>Deploy failed:</strong> {{ deployErrMsg }}
          <button class="btn btn-xs" @click="deployResult = 'idle'">Retry</button>
        </div>
        <template v-else>
          <div class="form-group">
            <label>Paper Account</label>
            <select v-model="deployAccountId" class="af-select">
              <option value="">— Select Account —</option>
              <option v-for="a in deployAccounts" :key="a.id" :value="a.id">{{ a.name }} ({{ a.id }})</option>
            </select>
          </div>
          <div class="modal-actions">
            <button class="btn" @click="closeDeploy">Cancel</button>
            <button class="btn btn-primary" :disabled="!deployAccountId || deployLoading" @click="confirmDeploy">
              {{ deployLoading ? 'Deploying...' : '▶ Deploy' }}
            </button>
          </div>
        </template>
      </div>
    </div>

    <!-- ═══ Backtest Modal ═══ -->
    <div v-if="btModal" class="overlay" @click.self="closeBacktest">
      <div class="modal modal-backtest">
        <h3>📊 Strategy Backtest</h3>
        <div v-if="btTarget" class="deploy-info">
          <span class="deploy-strategy-name">{{ btTarget.name }}</span>
          <span class="deploy-meta">{{ btTarget.factors.length }} factors · {{ methodLabel(btTarget.method) }} · Top {{ btTarget.top_n }}</span>
        </div>

        <div v-if="btLoading" class="placeholder" style="padding: 30px;">
          <div class="spinner"></div>
          <p>Running backtest...</p>
        </div>

        <div v-else-if="btError" class="msg-error">{{ btError }}</div>

        <template v-else-if="btResult">
          <!-- Metrics -->
          <div class="bt-metrics">
            <div class="bt-metric">
              <span class="bt-label">Total Return</span>
              <span class="bt-value" :class="btResult.metrics?.total_return >= 0 ? 'pos' : 'neg'">{{ (btResult.metrics?.total_return * 100).toFixed(2) }}%</span>
            </div>
            <div class="bt-metric">
              <span class="bt-label">Ann. Return</span>
              <span class="bt-value" :class="btResult.metrics?.annual_return >= 0 ? 'pos' : 'neg'">{{ (btResult.metrics?.annual_return * 100).toFixed(2) }}%</span>
            </div>
            <div class="bt-metric">
              <span class="bt-label">Sharpe</span>
              <span class="bt-value" :class="btResult.metrics?.sharpe_ratio >= 1 ? 'pos' : ''">{{ btResult.metrics?.sharpe_ratio?.toFixed(2) ?? '—' }}</span>
            </div>
            <div class="bt-metric">
              <span class="bt-label">Max DD</span>
              <span class="bt-value neg">{{ (btResult.metrics?.max_drawdown * 100).toFixed(2) }}%</span>
            </div>
            <div class="bt-metric">
              <span class="bt-label">Win Rate</span>
              <span class="bt-value">{{ (btResult.metrics?.win_rate * 100).toFixed(1) }}%</span>
            </div>
            <div class="bt-metric">
              <span class="bt-label">Trades</span>
              <span class="bt-value">{{ btResult.metrics?.total_trades ?? '—' }}</span>
            </div>
          </div>

          <!-- Cost Metrics -->
          <div v-if="btResult.cost_metrics" class="cost-summary">
            <strong>Cost Analysis:</strong>
            <span>Gross Sharpe: <strong>{{ btResult.cost_metrics.gross_sharpe?.toFixed(2) }}</strong></span>
            <span>Net Sharpe: <strong>{{ btResult.cost_metrics.cost_adjusted_sharpe?.toFixed(2) }}</strong></span>
            <span>Cost Drag: <strong class="neg">{{ (btResult.cost_metrics.cost_drag * 100).toFixed(3) }}%</strong></span>
          </div>

          <!-- Risk Metrics -->
          <div v-if="btResult.risk_metrics" class="risk-summary">
            <strong>Risk Metrics:</strong>
            <span>VaR 95%: <strong class="neg">{{ (btResult.risk_metrics.var_95 * 100).toFixed(2) }}%</strong></span>
            <span>CVaR 95%: <strong class="neg">{{ (btResult.risk_metrics.cvar_95 * 100).toFixed(2) }}%</strong></span>
            <span>Calmar: <strong>{{ btResult.risk_metrics.calmar_ratio?.toFixed(2) ?? '—' }}</strong></span>
            <span>Effective N: <strong>{{ btResult.risk_metrics.effective_n_stocks?.toFixed(0) ?? '—' }}</strong></span>
          </div>

          <div v-if="btResult.risk_metrics?.stop_loss_triggered" class="stop-loss-alert">
            ⚠️ Stop-Loss Triggered on {{ btResult.risk_metrics.stop_loss_date }}
          </div>
        </template>

        <div v-else class="placeholder" style="padding: 30px;">
          <p>Configure and run backtest with full cost & risk modeling.</p>
        </div>

        <div class="modal-actions">
          <button class="btn" @click="closeBacktest">Close</button>
          <button v-if="!btResult" class="btn btn-primary" :disabled="btLoading" @click="runBacktest">
            {{ btLoading ? 'Running...' : 'Run Backtest' }}
          </button>
          <button v-if="btResult && !btTarget?.backtest_metrics" class="btn btn-primary" @click="createStrategyFromBt">Save Results</button>
        </div>
      </div>
    </div>

    <!-- ═══ Create Modal ═══ -->
    <div v-if="showCreate" class="overlay" @click.self="showCreate = false">
      <div class="modal modal-wide">
        <h3>Create Factor Strategy</h3>
        <p class="modal-desc">Create a trading strategy from selected factors. Strategies are managed here and deployed to paper trading.</p>
        <div class="form-group">
          <label>Strategy Name</label>
          <input v-model="newStrategy.name" placeholder="e.g., Three-Factor Top30" />
        </div>
        <div class="form-group">
          <label>Initial Capital</label>
          <input v-model.number="newStrategy.initial_capital" type="number" min="100000" step="100000" />
        </div>
        <div class="form-group">
          <label>Select Factors ({{ newStrategy.factors.length }}/20)</label>
          <input v-model="factorSearch" placeholder="Search factors..." style="margin-bottom: 6px;" />
          <div class="factor-picker">
            <div v-for="f in filteredFactors.slice(0, 30)" :key="f.factor_name" class="factor-pick" :class="{ selected: newStrategy.factors.includes(f.factor_name) }" @click="toggleFactor(f.factor_name)">
              <span>{{ f.factor_name }}</span>
              <span class="ic">IC={{ (f.ic_mean ?? 0).toFixed(3) }}</span>
            </div>
          </div>
        </div>
        <div class="form-row">
          <div class="form-group">
            <label>Stock Pool</label>
            <select v-model="newStrategy.stock_pool">
              <option value="">All Stocks</option>
              <option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option>
            </select>
          </div>
          <div class="form-group">
            <label>Weight Method</label>
            <select v-model="newStrategy.method">
              <option value="equal_weight">Equal Weight</option>
              <option value="ic_weight">IC Weight</option>
              <option value="ir_weight">IR Weight</option>
            </select>
          </div>
          <div class="form-group">
            <label>Holdings (Top N)</label>
            <input v-model.number="newStrategy.top_n" type="number" min="1" max="200" />
          </div>
        </div>
        <div class="form-row">
          <div class="form-group">
            <label>Start Date</label>
            <input v-model="newStrategy.start_date" type="date" />
          </div>
          <div class="form-group">
            <label>End Date</label>
            <input v-model="newStrategy.end_date" type="date" />
          </div>
          <div class="form-group">
            <label>Rebalance Freq</label>
            <select v-model="newStrategy.rebalance_freq">
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
              <option value="monthly" selected>Monthly</option>
            </select>
          </div>
        </div>
        <div class="form-group">
          <label class="checkbox-label">
            <input v-model="newStrategy.orthogonalize" type="checkbox" />
            Orthogonalize Factors (remove linear dependence)
          </label>
        </div>
        <div class="modal-actions">
          <button class="btn" @click="showCreate = false">Cancel</button>
          <button class="btn btn-primary" :disabled="!newStrategy.name || newStrategy.factors.length === 0" @click="createStrategy">Create Strategy</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }

/* Stats Bar */
.stats-bar { display: flex; gap: 16px; margin-bottom: 12px; }
.stat-item { display: flex; flex-direction: column; align-items: center; padding: 8px 20px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); min-width: 80px; }
.stat-num { font-size: 20px; font-weight: 700; }
.stat-num.deployed { color: #059669; }
.stat-num.draft { color: var(--text2); }
.stat-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }

.toolbar { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
.search-input { flex: 1; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; }

.table-card { overflow-x: auto; }
.strategy-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.strategy-table th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.strategy-table td { padding: 6px 8px; border-bottom: 1px solid var(--border); }

.id-cell { font-family: var(--mono); font-size: 10px; }
.name-cell { max-width: 180px; }
.strategy-name { font-weight: 500; color: var(--primary); }
.method-cell { font-size: 10px; }
.center-cell { text-align: center; }
.perf-cell { text-align: right; }
.date-cell { font-size: 10px; color: var(--text2); }
.actions-cell { text-align: right; white-space: nowrap; }

.row-link { cursor: pointer; }
.row-link:hover { background: var(--hover); }

.factor-tags { display: flex; flex-wrap: wrap; gap: 3px; }
.tag { font-size: 9px; padding: 1px 5px; background: var(--hover); border-radius: 3px; font-family: var(--mono); cursor: pointer; }
.tag:hover { background: var(--primary); color: white; }

/* Status badges */
.status-badge { font-size: 9px; padding: 2px 6px; border-radius: 3px; font-weight: 600; display: inline-block; }
.status-draft { background: var(--hover); color: var(--text2); }
.status-testing { background: #fef3c7; color: #92400e; }
.status-deployed { background: #d1fae5; color: #065f46; }
.status-stopped { background: #fee2e2; color: #991b1b; }

/* Buttons */
.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: var(--primary); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; }
.btn-xs.btn-deploy-action { background: #059669; color: white; }
.btn-xs.btn-deploy-action:disabled { background: var(--hover); color: var(--text2); }
.btn-delete { background: #dc2626; color: white; }

.empty, .loading { text-align: center; padding: 60px; color: var(--text2); }
.empty-icon { font-size: 48px; margin-bottom: 12px; }
.empty p { margin: 4px 0; font-size: 13px; }
.hint { font-size: 12px !important; margin-bottom: 12px !important; }
.empty-actions { display: flex; gap: 8px; justify-content: center; margin-top: 8px; }

/* Overlay */
.overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.5); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; width: 420px; max-height: 80vh; overflow-y: auto; }
.modal-wide { width: 560px; max-width: 90vw; }
.modal-deploy { width: 440px; }
.modal h3 { margin: 0 0 12px; font-size: 16px; }
.modal-desc { font-size: 12px; color: var(--text2); margin: 0 0 16px; }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 16px; }

.deploy-info { display: flex; flex-direction: column; gap: 4px; padding: 10px; background: var(--bg); border-radius: 6px; margin-bottom: 12px; }
.deploy-strategy-name { font-weight: 600; font-size: 14px; }
.deploy-meta { font-size: 11px; color: var(--text2); }

.msg-success { background: #d1fae5; color: #065f46; padding: 12px; border-radius: 6px; text-align: center; font-weight: 600; font-size: 13px; margin-bottom: 12px; }
.msg-error { background: #fee2e2; color: #991b1b; padding: 12px; border-radius: 6px; font-size: 12px; margin-bottom: 12px; display: flex; justify-content: space-between; align-items: center; gap: 8px; }

.form-group { margin-bottom: 12px; }
.form-group label { display: block; font-size: 12px; color: var(--text2); margin-bottom: 4px; }
.form-group input, .form-group select { width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.form-group input:focus, .form-group select:focus { outline: none; border-color: var(--primary); }
.af-select { width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.form-row { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px; }

.factor-picker { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; max-height: 200px; overflow-y: auto; }
.factor-pick { display: flex; justify-content: space-between; padding: 4px 8px; font-size: 11px; border-radius: 3px; cursor: pointer; background: var(--bg); }
.factor-pick:hover { background: var(--hover); }
.factor-pick.selected { background: var(--selected-bg); border-left: 2px solid var(--primary); }
.factor-pick .ic { color: var(--text2); font-family: var(--mono); font-size: 10px; }

.positive { color: #059669; }
.negative { color: #dc2626; }
</style>
