<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import { paperApi } from '@/services/data'
import * as echarts from 'echarts'
import type { Position, Order } from '../types'

const route = useRoute()
const accountId = computed(() => route.params.id as string)

interface EquityPoint {
  timestamp: string
  total_assets: number
}

interface ChartDataPoint {
  time: string
  assets: number
}

const account = ref<any>(null)
const equityCurve = ref<EquityPoint[]>([])
const orders = ref<Order[]>([])
const positions = ref<Position[]>([])
const loading = ref(false)
const autoRefresh = ref(true)
const refreshTimer = ref<ReturnType<typeof setInterval> | null>(null)
let chart: echarts.ECharts | null = null

function fmt(n: number | null | undefined) {
  if (n == null) return '—'
  return n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

async function fetchData() {
  loading.value = true
  try {
    const [acct, eq, ord, pos] = await Promise.all([
      paperApi.getAccount(accountId.value).catch(() => null),
      paperApi.getEquity(accountId.value).catch(() => ({ curve: [] })),
      paperApi.getOrders(accountId.value, 50).catch(() => ({ orders: [] })),
      paperApi.getPositions(accountId.value).catch(() => ({ positions: [] })),
    ])
    account.value = (acct as any)?.data || acct
    equityCurve.value = (eq as any).curve || (eq as any)?.data?.curve || []
    orders.value = (ord as any).orders || (ord as any)?.data?.orders || []
    positions.value = (pos as any).positions || (pos as any)?.data?.positions || []
    renderChart()
  } finally {
    loading.value = false
  }
}

function renderChart() {
  const el = document.getElementById('paper-equity-chart')
  if (!el) return
  if (chart) chart.dispose()
  chart = echarts.init(el)

  const data: ChartDataPoint[] = equityCurve.value
    .map((d) => ({ time: d.timestamp, assets: d.total_assets }))
    .filter((d) => d.time && d.assets != null)
    .sort((a, b) => a.time.localeCompare(b.time))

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
      <h2>Paper Account: {{ account?.name || accountId }}</h2>
      <div class="header-actions">
        <router-link to="/paper-trading" class="btn btn-sm">← Back to Accounts</router-link>
        <label class="toggle-label">
          <input type="checkbox" v-model="autoRefresh" @change="toggleAutoRefresh" />
          Auto Refresh (10s)
        </label>
        <button class="btn btn-primary btn-sm" @click="fetchData" :disabled="loading">
          {{ loading ? 'Refreshing...' : 'Refresh Now' }}
        </button>
      </div>
    </div>

    <!-- Account info -->
    <div class="account-overview" v-if="account">
      <div class="stat-card">
        <span class="stat-label">Initial Capital</span>
        <span class="stat-value">{{ fmt(account.initial_capital) }}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">Status</span>
        <span class="stat-value status-text" :class="account.status">
          {{ account.status === 'running' ? 'Running' : 'Stopped' }}
        </span>
      </div>
      <div class="stat-card">
        <span class="stat-label">Strategies</span>
        <span class="stat-value">{{ account.strategy_ids?.length || 0 }}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">Stock Pool</span>
        <span class="stat-value mono">{{ account.stock_pool_name || 'All' }}</span>
      </div>
    </div>
    <div v-else class="empty">No account data.</div>

    <!-- PnL chart -->
    <div class="card chart-card">
      <div id="paper-equity-chart" style="width: 100%; height: 260px;"></div>
    </div>

    <!-- Positions -->
    <div class="card table-card">
      <h4>Positions ({{ positions.length }})</h4>
      <table class="af" v-if="positions.length">
        <thead><tr><th>Symbol</th><th>Volume</th><th>Cost</th><th>Price</th><th>Value</th><th>P&L</th><th>P&L%</th></tr></thead>
        <tbody>
          <tr v-for="p in positions" :key="p.symbol">
            <td class="mono">{{ p.symbol }}</td>
            <td>{{ (p as any).volume || p.quantity }}</td>
            <td>{{ fmt(p.cost_price) }}</td>
            <td>{{ fmt(p.current_price) }}</td>
            <td>{{ fmt((p as any).market_value || p.current_price * p.quantity) }}</td>
            <td :class="p.pnl > 0 ? 'profit' : 'loss'">{{ fmt(p.pnl) }}</td>
            <td :class="((p as any).pnl_ratio || p.pnl_percent || 0) > 0 ? 'profit' : 'loss'">{{ (((p as any).pnl_ratio || p.pnl_percent || 0) * 100).toFixed(2) }}%</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty">No positions</p>
    </div>

    <!-- Orders -->
    <div class="card table-card">
      <h4>Recent Orders</h4>
      <table class="af" v-if="orders.length">
        <thead><tr><th>Time</th><th>Symbol</th><th>Side</th><th>Price</th><th>Volume</th><th>Filled</th><th>Status</th></tr></thead>
        <tbody>
          <tr v-for="o in orders.slice().reverse()" :key="o.order_id">
            <td class="mono">{{ ((o as any).timestamp || o.created_at)?.slice(0, 19) }}</td>
            <td class="mono">{{ o.symbol }}</td>
            <td :class="o.direction === 'buy' ? 'buy' : 'sell'">{{ o.direction === 'buy' ? 'Buy' : 'Sell' }}</td>
            <td>{{ fmt(o.price) }}</td>
            <td>{{ o.volume }}</td>
            <td>{{ (o as any).traded_price ? fmt((o as any).traded_price) : '—' }}</td>
            <td class="mono">{{ o.status }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty">No orders</p>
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
.status-text.running { color: #16a34a; }
.status-text.stopped { color: #999; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.chart-card { padding: 12px; margin-bottom: 16px; }
.table-card { margin-bottom: 16px; }
.table-card h4 { margin: 0; padding: 8px 10px; font-size: 10px; text-transform: uppercase; color: var(--text2); border-bottom: 1px solid var(--border); }

.mono { font-family: monospace; }
.profit { color: #ef4444; }
.loss { color: #22c55e; }
.buy { color: #ef4444; }
.sell { color: #22c55e; }

.empty { color: var(--text2); text-align: center; padding: 20px; font-size: 12px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; text-decoration: none; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: #409EFF; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
</style>
