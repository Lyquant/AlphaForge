<script setup lang="ts">
/**
 * My Factor Strategies — centralized view of all deployed factor portfolio strategies.
 * Shows each strategy's config, live P&L, and quick actions.
 */
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { paperApi, poolsApi } from '@/services/data'
import { usePolling, useFormatting } from '../composables'

const router = useRouter()
const { fmtCurrency, fmtDate } = useFormatting()

interface FactorStrategy {
  account_id: string
  name: string
  status: 'running' | 'stopped'
  factors: string[]
  method: string
  top_n: number
  stock_pool: string
  initial_capital: number
  total_value: number
  total_return_pct: number
  n_positions: number
  n_orders: number
  last_trade_date: string
  created_at: string
}

const strategies = ref<FactorStrategy[]>([])
const loading = ref(false)
const statusFilter = ref('')
const showCreate = ref(false)

const newStrategy = ref({
  name: '',
  initial_capital: 1000000,
  factors: [] as string[],
  stock_pool: '',
  method: 'equal_weight',
  top_n: 3,
})

// Available factors
const availableFactors = ref<any[]>([])
const factorSearch = ref('')
const filteredFactors = computed(() => {
  if (!factorSearch.value) return availableFactors.value
  const q = factorSearch.value.toLowerCase()
  return availableFactors.value.filter(f => f.factor_name?.toLowerCase().includes(q))
})

// Available stock pools
const pools = ref<any[]>([])

const filteredByStatus = computed(() => {
  if (!statusFilter.value) return strategies.value
  return strategies.value.filter(s => s.status === statusFilter.value)
})

async function loadData() {
  loading.value = true
  try {
    const resp = await paperApi.listStrategies?.() as any
    strategies.value = resp?.strategies || []
  } catch(_e) { strategies.value = [] }
  finally { loading.value = false }
}

async function loadFactors() {
  try {
    const { factorsApi } = await import('@/services/factors')
    const resp = await factorsApi.listFactorsWithIC() as any
    availableFactors.value = (resp.factors || []).filter((f: any) => f.status === 'active' && f.ic_mean != null)
  } catch(_e) { availableFactors.value = [] }
}

async function loadPools() {
  try {
    const resp = await poolsApi.list()
    pools.value = (resp as any).pools || []
  } catch(_e) { pools.value = [] }
}

async function toggleStrategy(s: FactorStrategy) {
  await (s.status === 'running' ? paperApi.stop(s.account_id) : paperApi.start(s.account_id))
  await loadData()
}

async function executeToday(s: FactorStrategy) {
  try {
    await paperApi.execute(s.account_id)
    await loadData()
  } catch (e: any) { alert(e?.response?.data?.detail || 'Execute failed') }
}

async function backfill(s: FactorStrategy) {
  if (!confirm(`Re-run full backfill for "${s.name}"? This resets the account.`)) return
  try {
    await paperApi.backfill(s.account_id)
    await loadData()
  } catch (e: any) { alert(e?.response?.data?.detail || 'Backfill failed') }
}

async function deleteStrategy(s: FactorStrategy) {
  if (!confirm(`Delete "${s.name}"? This stops the strategy and removes all data.`)) return
  try {
    await paperApi.stop(s.account_id)
    await paperApi.delete(s.account_id)
    await loadData()
  } catch (e: any) { alert(e?.response?.data?.detail || 'Delete failed') }
}

function toggleFactor(fname: string) {
  const idx = newStrategy.value.factors.indexOf(fname)
  if (idx >= 0) newStrategy.value.factors.splice(idx, 1)
  else if (newStrategy.value.factors.length < 10) newStrategy.value.factors.push(fname)
}

async function createStrategy() {
  if (!newStrategy.value.name || newStrategy.value.factors.length === 0) return
  try {
    const acct = await paperApi.createAccount({
      name: newStrategy.value.name,
      initial_capital: newStrategy.value.initial_capital,
    }) as any
    const acctId = acct?.id
    await paperApi.deployFactor(acctId, {
      factors: newStrategy.value.factors,
      stock_pool: newStrategy.value.stock_pool || undefined,
      method: newStrategy.value.method,
      top_n: newStrategy.value.top_n,
    })
    showCreate.value = false
    newStrategy.value = { name: '', initial_capital: 1000000, factors: [], stock_pool: '', method: 'equal_weight', top_n: 3 }
    await loadData()
  } catch (e: any) { alert(e?.response?.data?.detail || 'Create failed') }
}

const { start, stop } = usePolling(loadData, 15000)
const autoRefresh = ref(true)

async function toggleAutoRefresh() {
  autoRefresh.value ? start() : stop()
}

onMounted(async () => {
  await Promise.all([loadData(), loadFactors(), loadPools()])
  if (autoRefresh.value) start()
})
onUnmounted(stop)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>我的因子策略</h2>
      <div class="header-actions">
        <label class="toggle-label">
          <input type="checkbox" v-model="autoRefresh" @change="toggleAutoRefresh" />
          Auto Refresh (15s)
        </label>
        <button class="btn btn-primary btn-sm" @click="showCreate = true">+ 新建策略</button>
      </div>
    </div>

    <!-- Filters -->
    <div class="toolbar">
      <div class="toolbar-left">
        <select v-model="statusFilter" class="select-sm">
          <option value="">全部状态</option>
          <option value="running">运行中</option>
          <option value="stopped">已停止</option>
        </select>
      </div>
      <div class="toolbar-right">
        <span class="strategy-count">共 {{ filteredByStatus.length }} 个策略</span>
      </div>
    </div>

    <!-- Strategy Cards -->
    <div v-if="loading" class="loading-state">加载中...</div>

    <div v-else-if="filteredByStatus.length === 0" class="empty-state">
      <p>暂无因子策略。点击右上角 "+ 新建策略" 创建。</p>
    </div>

    <div v-else class="strategy-grid">
      <div v-for="s in filteredByStatus" :key="s.account_id" class="strategy-card" :class="{ stopped: s.status === 'stopped' }">
        <!-- Card Header -->
        <div class="card-header">
          <div class="card-title">
            <span class="status-dot" :class="s.status === 'running' ? 'on' : 'off'"></span>
            <span class="name" @click="router.push(`/paper-trading/${s.account_id}`)">{{ s.name }}</span>
            <span class="id">{{ s.account_id }}</span>
          </div>
          <div class="card-actions">
            <button class="btn btn-xs" @click="router.push(`/paper-trading/${s.account_id}`)">详情</button>
            <button class="btn btn-xs btn-info" @click="executeToday(s)" :disabled="s.status !== 'running'">执行</button>
            <button class="btn btn-xs btn-warning" @click="backfill(s)">回测</button>
          </div>
        </div>

        <!-- Config -->
        <div class="card-config">
          <div class="config-row">
            <span class="label">因子</span>
            <span class="factors">
              <span v-for="f in s.factors" :key="f" class="factor-tag" @click="router.push(`/factor/${encodeURIComponent(f)}`)">{{ f }}</span>
            </span>
          </div>
          <div class="config-row">
            <span class="label">方法</span>
            <span class="value">{{ s.method }} · Top {{ s.top_n }}</span>
          </div>
          <div class="config-row">
            <span class="label">股票池</span>
            <span class="value">{{ s.stock_pool || '全部' }}</span>
          </div>
          <div class="config-row">
            <span class="label">最后交易</span>
            <span class="value">{{ s.last_trade_date?.slice(0, 10) || '—' }}</span>
          </div>
        </div>

        <!-- Metrics -->
        <div class="card-metrics">
          <div class="metric">
            <span class="metric-label">初始资金</span>
            <span class="metric-value">{{ fmtCurrency(s.initial_capital) }}</span>
          </div>
          <div class="metric">
            <span class="metric-label">当前净值</span>
            <span class="metric-value">{{ fmtCurrency(s.total_value) }}</span>
          </div>
          <div class="metric">
            <span class="metric-label">总收益率</span>
            <span class="metric-value return" :class="s.total_return_pct >= 0 ? 'pos' : 'neg'">
              {{ s.total_return_pct >= 0 ? '+' : '' }}{{ s.total_return_pct.toFixed(2) }}%
            </span>
          </div>
          <div class="metric">
            <span class="metric-label">持仓</span>
            <span class="metric-value">{{ s.n_positions }}</span>
          </div>
          <div class="metric">
            <span class="metric-label">订单</span>
            <span class="metric-value">{{ s.n_orders }}</span>
          </div>
        </div>

        <!-- Footer -->
        <div class="card-footer">
          <button class="btn btn-xs" :class="s.status === 'running' ? 'btn-warning' : 'btn-success'" @click="toggleStrategy(s)">
            {{ s.status === 'running' ? '停止' : '启动' }}
          </button>
          <button class="btn btn-xs btn-danger" @click="deleteStrategy(s)" :disabled="s.status === 'running'">删除</button>
        </div>
      </div>
    </div>

    <!-- Create Modal -->
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate = false">
      <div class="modal modal-wide" @click.stop>
        <h3>新建因子策略</h3>
        <div class="form-group"><label>策略名称</label><input v-model="newStrategy.name" class="af-input full-width" placeholder="e.g. 三因子Top3每日调仓" /></div>
        <div class="form-group"><label>初始资金</label><input v-model.number="newStrategy.initial_capital" type="number" class="af-input full-width" /></div>

        <div class="form-group">
          <label>选择因子 ({{ newStrategy.factors.length }}/10)</label>
          <input v-model="factorSearch" class="af-input full-width" placeholder="搜索因子..." style="margin-bottom: 8px;" />
          <div class="factor-picker">
            <div v-for="f in filteredFactors.slice(0, 30)" :key="f.factor_name" class="factor-pick" :class="{ selected: newStrategy.factors.includes(f.factor_name) }" @click="toggleFactor(f.factor_name)">
              <span>{{ f.factor_name }}</span>
              <span class="ic">IC={{ (f.ic_mean ?? 0).toFixed(3) }}</span>
            </div>
          </div>
        </div>

        <div class="form-row">
          <div class="form-group"><label>股票池</label>
            <select v-model="newStrategy.stock_pool" class="af-select full-width">
              <option value="">全部</option>
              <option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option>
            </select>
          </div>
          <div class="form-group"><label>权重方法</label>
            <select v-model="newStrategy.method" class="af-select full-width">
              <option value="equal_weight">等权</option>
              <option value="ic_weight">IC加权</option>
              <option value="ir_weight">IR加权</option>
            </select>
          </div>
          <div class="form-group"><label>持仓数 (Top N)</label>
            <input v-model.number="newStrategy.top_n" type="number" class="af-input full-width" min="1" max="20" />
          </div>
        </div>

        <div class="modal-actions">
          <button class="btn" @click="showCreate = false">取消</button>
          <button class="btn btn-primary" @click="createStrategy" :disabled="newStrategy.factors.length === 0 || !newStrategy.name">创建并部署</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.header-actions { display: flex; align-items: center; gap: 12px; }
.toggle-label { font-size: 12px; color: var(--text2); display: flex; align-items: center; gap: 6px; cursor: pointer; }

.toolbar { display: flex; justify-content: space-between; margin-bottom: 16px; }
.toolbar-left { display: flex; gap: 8px; }
.select-sm { padding: 5px 8px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }
.strategy-count { font-size: 12px; color: var(--text2); }

.loading-state, .empty-state { text-align: center; padding: 40px; color: var(--text2); }

/* Strategy Cards Grid */
.strategy-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(420px, 1fr)); gap: 12px; }
.strategy-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; transition: box-shadow 0.2s; }
.strategy-card:hover { box-shadow: 0 2px 8px rgba(0,0,0,0.3); }
.strategy-card.stopped { opacity: 0.7; }

.card-header { display: flex; justify-content: space-between; align-items: center; padding: 10px 14px; border-bottom: 1px solid var(--border); background: var(--bg); }
.card-title { display: flex; align-items: center; gap: 8px; }
.name { font-weight: 600; font-size: 14px; color: var(--primary); cursor: pointer; }
.name:hover { text-decoration: underline; }
.id { font-size: 10px; font-family: var(--mono); color: var(--text2); }
.card-actions { display: flex; gap: 4px; }

.card-config { padding: 10px 14px; border-bottom: 1px solid var(--border); }
.config-row { display: flex; align-items: flex-start; margin-bottom: 6px; font-size: 12px; }
.config-row:last-child { margin-bottom: 0; }
.label { min-width: 60px; color: var(--text2); flex-shrink: 0; }
.value { color: var(--text); }
.factors { display: flex; flex-wrap: wrap; gap: 4px; }
.factor-tag { font-size: 10px; padding: 2px 6px; background: var(--hover); border-radius: 3px; font-family: var(--mono); cursor: pointer; }
.factor-tag:hover { background: var(--primary); color: white; }

.card-metrics { display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; padding: 12px 14px; }
.metric { text-align: center; }
.metric-label { font-size: 9px; color: var(--text2); text-transform: uppercase; display: block; }
.metric-value { font-size: 13px; font-weight: 600; display: block; }
.metric-value.return.pos { color: var(--green); }
.metric-value.return.neg { color: var(--red); }

.card-footer { display: flex; justify-content: flex-end; gap: 6px; padding: 8px 14px; border-top: 1px solid var(--border); background: var(--bg); }

/* Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.5); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; width: 420px; max-height: 80vh; overflow-y: auto; }
.modal-wide { width: 560px; }
.modal h3 { margin: 0 0 16px; font-size: 16px; }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 20px; }
.form-group { margin-bottom: 12px; }
.form-group label { display: block; font-size: 12px; color: var(--text2); margin-bottom: 4px; }
.form-row { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px; }
.af-input { width: 100%; padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); box-sizing: border-box; }
.af-select { width: 100%; padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); box-sizing: border-box; }
.full-width { width: 100%; box-sizing: border-box; }

.factor-picker { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; max-height: 200px; overflow-y: auto; }
.factor-pick { display: flex; justify-content: space-between; padding: 4px 8px; font-size: 11px; border-radius: 3px; cursor: pointer; background: var(--bg); }
.factor-pick:hover { background: var(--hover); }
.factor-pick.selected { background: var(--selected-bg); border-left: 2px solid var(--primary); }
.ic { color: var(--text2); font-family: var(--mono); font-size: 10px; }

/* Buttons */
.btn { padding: 4px 10px; border: none; border-radius: 4px; cursor: pointer; font-size: 11px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: var(--primary); }
.btn-info { background: #3b82f6; }
.btn-success { background: #16a34a; }
.btn-warning { background: #f59e0b; color: #000; }
.btn-danger { background: #dc2626; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
.btn-sm { padding: 4px 10px; font-size: 11px; }

.status-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; }
.status-dot.on { background: var(--green); }
.status-dot.off { background: var(--text2); }
</style>
