<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import { liveApi } from '../services/live'
import * as echarts from 'echarts'

interface AccountInfo {
  total_assets: number
  cash: number
  market_value: number
  today_pnl: number
  total_pnl: number
  total_pnl_ratio: number
  timestamp: string
}

interface Position {
  symbol: string
  volume: number
  available_volume: number
  cost_price: number
  current_price: number
  market_value: number
  pnl: number
  pnl_ratio: number
  timestamp: string
}

interface Order {
  order_id: string
  symbol: string
  direction: string
  price_type: string
  order_price: number
  volume: number
  traded_volume: number
  traded_price: number | null
  status: string
  created_at: string
  updated_at: string
}

interface StrategyStatus {
  strategy_id: string
  name: string
  strategy_type: string
  enabled: boolean
  last_run: string | null
  last_error: string | null
  run_count: number
}

const route = useRoute()
const accountId = computed(() => route.params.id as string)

const account = ref<AccountInfo | null>(null)
const positions = ref<Position[]>([])
const orders = ref<Order[]>([])
const strategies = ref<StrategyStatus[]>([])
const loading = ref(false)
const autoRefresh = ref(true)
const refreshTimer = ref<ReturnType<typeof setInterval> | null>(null)
const pnlHistory = ref<Array<{ timestamp: string; total_assets: number }>>([])
const connectionStatus = ref<{ terminal_connected: boolean; terminal_url: string; fetcher_age_seconds: number | null } | null>(null)
let chart: echarts.ECharts | null = null

const totalPnl = computed(() => account.value?.total_pnl ?? 0)
const totalPnlClass = computed(() => totalPnl.value >= 0 ? 'profit' : 'loss')

function fmt(n: number | null | undefined) {
  if (n == null) return '—'
  return n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

async function fetchData() {
  loading.value = true
  try {
    const [posRes, ordRes, acctRes, stratRes] = await Promise.all([
      liveApi.positions(accountId.value).catch(() => ({ positions: [] })),
      liveApi.orders(accountId.value).catch(() => ({ orders: [] })),
      liveApi.account(accountId.value).catch(() => ({ account: null })),
      liveApi.strategies(accountId.value).catch(() => ({ strategies: [] })),
    ])
    positions.value = (posRes as any).positions || []
    orders.value = ((ordRes as any).orders || []).slice().reverse()
    account.value = (acctRes as any).account
    strategies.value = (stratRes as any).strategies || []

    // Fetch connection status
    try {
      const connRes = await liveApi.connection()
      connectionStatus.value = connRes as any
    } catch(e) {
      connectionStatus.value = null
    }

    try {
      const pnlRes = await liveApi.pnl(accountId.value).catch(() => ({ pnl: [] }))
      pnlHistory.value = (pnlRes as any).pnl || []
    } catch(e) {
      pnlHistory.value = []
    }
    renderChart()
  } finally {
    loading.value = false
  }
}

function renderChart() {
  const el = document.getElementById('pnl-chart')
  if (!el) return
  if (chart) chart.dispose()
  chart = echarts.init(el)

  const data = pnlHistory.value
    .filter((d) => d.total_assets != null)
    .map((d) => ({ time: d.timestamp || (d as any).updated_at, assets: d.total_assets }))
    .slice(-200)

  if (!data.length) {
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
      data: data.map((d) => d.time.slice(0, 19)),
      axisLabel: { rotate: 30, fontSize: 10 },
    },
    yAxis: { type: 'value', name: 'Total Assets', scale: true },
    series: [{
      type: 'line',
      data: data.map((d) => d.assets),
      smooth: true,
      areaStyle: { opacity: 0.15 },
      lineStyle: { width: 2 },
    }],
  })
}

function startAutoRefresh() {
  stopAutoRefresh()
  refreshTimer.value = setInterval(fetchData, 10000)
}

function stopAutoRefresh() {
  if (refreshTimer.value) {
    clearInterval(refreshTimer.value)
    refreshTimer.value = null
  }
}

function toggleAutoRefresh() {
  if (autoRefresh.value) startAutoRefresh()
  else stopAutoRefresh()
}

function statusColor(status: string) {
  const map: Record<string, string> = {
    filled: '#059669', submitted: '#3b82f6', partial: '#f59e0b',
    cancelled: '#6b7280', rejected: '#dc2626',
  }
  return map[status] || '#6b7280'
}

onMounted(() => {
  fetchData()
  if (autoRefresh.value) startAutoRefresh()
  window.addEventListener('resize', () => chart?.resize())
})

onUnmounted(() => {
  stopAutoRefresh()
  chart?.dispose()
})
</script>

<template>
  <div>
    <div class="page-header">
      <div class="header-left">
        <h2>Account {{ accountId }}</h2>
        <span v-if="connectionStatus" class="conn-status" :class="connectionStatus.terminal_connected ? 'ok' : 'fail'">
          <span class="conn-dot"></span>
          {{ connectionStatus.terminal_connected ? 'Terminal Connected' : 'Terminal Disconnected' }}
          <template v-if="connectionStatus.fetcher_age_seconds != null">
            · Data age: {{ connectionStatus.fetcher_age_seconds }}s
          </template>
        </span>
      </div>
      <div class="header-actions">
        <router-link to="/live-trading" class="btn btn-sm">← Back to Accounts</router-link>
        <label class="toggle-label">
          <input type="checkbox" v-model="autoRefresh" @change="toggleAutoRefresh" />
          Auto Refresh (10s)
        </label>
        <button class="btn btn-primary btn-sm" @click="fetchData" :disabled="loading">
          {{ loading ? 'Refreshing...' : 'Refresh Now' }}
        </button>
      </div>
    </div>

    <!-- Account overview -->
    <div class="account-overview" v-if="account">
      <div class="stat-card">
        <span class="stat-label">Total Assets</span>
        <span class="stat-value">{{ fmt(account.total_assets) }}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">Cash</span>
        <span class="stat-value">{{ fmt(account.cash) }}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">Market Value</span>
        <span class="stat-value">{{ fmt(account.market_value) }}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">Today P&L</span>
        <span class="stat-value" :class="account.today_pnl >= 0 ? 'profit' : 'loss'">
          {{ fmt(account.today_pnl) }}
        </span>
      </div>
      <div class="stat-card">
        <span class="stat-label">Total P&L</span>
        <span class="stat-value" :class="totalPnlClass">
          {{ fmt(account.total_pnl) }} ({{ (account.total_pnl_ratio * 100).toFixed(2) }}%)
        </span>
      </div>
    </div>
    <div v-else class="empty">No account data available.</div>

    <!-- PnL chart -->
    <div class="card chart-card">
      <div id="pnl-chart" style="width: 100%; height: 260px;"></div>
    </div>

    <!-- Positions -->
    <div class="card table-card">
      <table class="af">
        <thead><tr><th>Symbol</th><th>Volume</th><th>Available</th><th>Cost</th><th>Price</th><th>Value</th><th>P&L</th><th>P&L%</th></tr></thead>
        <tbody>
          <tr v-for="p in positions" :key="p.symbol">
            <td class="mono">{{ p.symbol }}</td>
            <td>{{ p.volume }}</td>
            <td>{{ p.available_volume }}</td>
            <td>{{ fmt(p.cost_price) }}</td>
            <td>{{ fmt(p.current_price) }}</td>
            <td>{{ fmt(p.market_value) }}</td>
            <td :class="p.pnl >= 0 ? 'profit' : 'loss'">{{ fmt(p.pnl) }}</td>
            <td :class="p.pnl_ratio >= 0 ? 'profit' : 'loss'">{{ (p.pnl_ratio * 100).toFixed(2) }}%</td>
          </tr>
        </tbody>
      </table>
      <p v-if="!positions.length" class="empty">No positions</p>
    </div>

    <!-- Orders -->
    <div class="card table-card">
      <h4>Recent Orders</h4>
      <table class="af">
        <thead><tr><th>Time</th><th>Symbol</th><th>Side</th><th>Price</th><th>Volume</th><th>Filled Price</th><th>Filled Vol</th><th>Status</th></tr></thead>
        <tbody>
          <tr v-for="o in orders.slice(0, 50)" :key="o.order_id">
            <td class="mono">{{ o.created_at?.slice(0, 19) }}</td>
            <td class="mono">{{ o.symbol }}</td>
            <td :class="o.direction === 'buy' ? 'buy' : 'sell'">{{ o.direction === 'buy' ? 'Buy' : 'Sell' }}</td>
            <td>{{ fmt(o.order_price) }}</td>
            <td>{{ o.volume }}</td>
            <td>{{ o.traded_price ? fmt(o.traded_price) : '—' }}</td>
            <td>{{ o.traded_volume || 0 }}</td>
            <td class="mono">{{ o.status }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="!orders.length" class="empty">No orders</p>
    </div>

    <!-- Strategy status -->
    <div class="card table-card">
      <h4>Strategies</h4>
      <table class="af">
        <thead><tr><th>Strategy ID</th><th>Name</th><th>Type</th><th>Status</th><th>Last Run</th><th>Runs</th><th>Error</th></tr></thead>
        <tbody>
          <tr v-for="s in strategies" :key="s.strategy_id">
            <td class="mono">{{ s.strategy_id }}</td>
            <td>{{ s.name }}</td>
            <td>{{ s.strategy_type }}</td>
            <td>
              <span class="status-dot" :class="s.enabled ? 'on' : 'off'"></span>
              {{ s.enabled ? 'Running' : 'Stopped' }}
            </td>
            <td class="mono">{{ s.last_run ? s.last_run.slice(0, 19) : 'Never' }}</td>
            <td>{{ s.run_count }}</td>
            <td class="error-text">{{ s.last_error || '—' }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="!strategies.length" class="empty">No deployed strategies</p>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.page-header h2 { margin: 0; font-size: 18px; }
.header-actions { display: flex; align-items: center; gap: 12px; }
.toggle-label { font-size: 12px; color: var(--text2); display: flex; align-items: center; gap: 6px; cursor: pointer; }

.account-overview { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 10px; margin-bottom: 16px; }
.stat-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 10px; display: flex; flex-direction: column; gap: 2px; }
.stat-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.stat-value { font-size: 16px; font-weight: 700; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.chart-card { padding: 12px; margin-bottom: 16px; }
.table-card { margin-bottom: 16px; }
.table-card h4 { margin: 0; padding: 8px 10px; font-size: 10px; text-transform: uppercase; color: var(--text2); border-bottom: 1px solid var(--border); }

.mono { font-family: monospace; }
.profit { color: #ef4444; }
.loss { color: #22c55e; }
.buy { color: #ef4444; }
.sell { color: #22c55e; }
.error-text { color: #dc2626; font-size: 10px; }

.status-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 4px; }
.status-dot.on { background: #059669; }
.status-dot.off { background: #6b7280; }

.empty { color: var(--text2); text-align: center; padding: 20px; font-size: 12px; }

.header-left { display: flex; align-items: center; gap: 12px; }
.conn-status { font-size: 11px; display: flex; align-items: center; gap: 4px; padding: 2px 8px; border-radius: 4px; }
.conn-status.ok { background: #d1fae5; color: #065f46; }
.conn-status.fail { background: #fee2e2; color: #991b1b; }
.conn-dot { width: 6px; height: 6px; border-radius: 50%; }
.conn-status.ok .conn-dot { background: #059669; }
.conn-status.fail .conn-dot { background: #dc2626; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; text-decoration: none; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: #409EFF; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
</style>
