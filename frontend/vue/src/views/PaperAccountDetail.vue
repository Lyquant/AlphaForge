<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { paperApi } from '@/services/data'
import { usePolling, useEcharts, useFormatting } from '../composables'

const route = useRoute()
const router = useRouter()
const accountId = computed(() => route.params.id as string)
const { fmtCurrency } = useFormatting()
const equityChart = useEcharts()

const account = ref<any>(null)
const statusData = ref<any>(null)
const loading = ref(false)
const executing = ref(false)
const backfilling = ref(false)

async function fetchData() {
  loading.value = true
  try {
    const [acct, st] = await Promise.all([
      paperApi.getAccount(accountId.value).catch(() => null),
      paperApi.getStatus(accountId.value).catch(() => null),
    ])
    account.value = (acct as any)?.data || acct
    statusData.value = (st as any) || {}
    // Render equity curve from pnl_history
    const curve = statusData.value?.pnl_history || statusData.value?.equity_curve || []
    if (curve.length) renderChart(curve)
  } finally { loading.value = false }
}

function renderChart(curve: any[]) {
  const dates = curve.map((d: any) => d.date || d.timestamp || d.day)
  const values = curve.map((d: any) => d.total_value || d.value || d.portfolio_value || 0)
  equityChart.initChart()
  equityChart.setOption({
    title: { text: 'Equity Curve', left: 'center', textStyle: { fontSize: 14 } },
    tooltip: { trigger: 'axis' },
    grid: { top: 40, right: 20, bottom: 30, left: 70 },
    xAxis: { type: 'category', data: dates, axisLabel: { rotate: 30, fontSize: 10 } },
    yAxis: { type: 'value', name: 'Total Value', scale: true },
    series: [{ type: 'line', data: values, smooth: true, areaStyle: { opacity: 0.15 }, lineStyle: { width: 2 } }],
  })
}

async function executeToday() {
  executing.value = true
  try { await paperApi.execute(accountId.value); await fetchData() } catch (e: any) { alert(e?.response?.data?.detail || 'Execute failed') }
  finally { executing.value = false }
}

async function runBackfill() {
  if (!confirm('Run full historical backfill? This may take a while.')) return
  backfilling.value = true
  try { await paperApi.backfill(accountId.value); await fetchData() } catch (e: any) { alert(e?.response?.data?.detail || 'Backfill failed') }
  finally { backfilling.value = false }
}

async function toggleAccount() {
  try {
    if (account.value?.status === 'running') await paperApi.stop(accountId.value)
    else await paperApi.start(accountId.value)
    await fetchData()
  } catch (e: any) { alert(e?.response?.data?.detail || 'Toggle failed') }
}

function deployFactor() { router.push({ path: '/factor-combination', query: { deploy: accountId.value } }) }

const { start, stop } = usePolling(fetchData, 10000)
onMounted(() => { fetchData(); start() })
onUnmounted(stop)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Paper Account: {{ account?.name || accountId }}</h2>
      <div class="header-actions">
        <router-link to="/paper-trading" class="btn btn-sm">← Back</router-link>
        <button class="btn btn-xs" :class="account?.status === 'running' ? 'btn-warning' : 'btn-success'" @click="toggleAccount">
          {{ account?.status === 'running' ? 'Stop' : 'Start' }}
        </button>
        <button class="btn btn-xs" @click="executeToday" :disabled="executing">{{ executing ? 'Executing...' : 'Execute Today' }}</button>
        <button class="btn btn-xs" @click="runBackfill" :disabled="backfilling">{{ backfilling ? 'Backfilling...' : 'Backfill' }}</button>
        <button class="btn btn-primary btn-xs" @click="deployFactor">Deploy Factors</button>
      </div>
    </div>

    <div class="account-overview" v-if="statusData">
      <div class="stat-card"><span class="stat-label">Total Value</span><span class="stat-value">{{ fmtCurrency(statusData.live_state?.total_value) }}</span></div>
      <div class="stat-card"><span class="stat-label">Cash</span><span class="stat-value">{{ fmtCurrency(statusData.live_state?.cash) }}</span></div>
      <div class="stat-card"><span class="stat-label">Position Value</span><span class="stat-value">{{ fmtCurrency(statusData.live_state?.position_value) }}</span></div>
      <div class="stat-card"><span class="stat-label">Status</span><span class="stat-value status-text" :class="account?.status">{{ account?.status === 'running' ? 'Running' : 'Stopped' }}</span></div>
      <div class="stat-card"><span class="stat-label">Positions</span><span class="stat-value">{{ (statusData.positions || []).length }}</span></div>
      <div class="stat-card"><span class="stat-label">Strategy</span><span class="stat-value mono">{{ statusData.strategy?.type || '—' }}</span></div>
    </div>

    <!-- Deployed factor config -->
    <div class="card factor-config-card" v-if="statusData?.strategy?.factors">
      <div class="config-header">
        <h4>Deployed Factor Portfolio</h4>
        <span class="config-badge">{{ statusData.strategy.method }} &middot; Top {{ statusData.strategy.top_n }}</span>
      </div>
      <div class="factor-tags">
        <span v-for="f in statusData.strategy.factors" :key="f" class="factor-tag" @click="router.push(`/factor/${encodeURIComponent(f)}`)">{{ f }}</span>
      </div>
      <div class="config-cash">
        <span>Available Cash: {{ fmtCurrency(statusData.strategy.cash) }}</span>
      </div>
    </div>

    <div class="card chart-card">
      <div ref="equityChart.chartRef" style="width: 100%; height: 260px;"></div>
    </div>

    <div class="card table-card">
      <h4>Positions ({{ (statusData.positions || []).length }})</h4>
      <table class="af" v-if="statusData.positions?.length">
        <thead><tr><th>Symbol</th><th>Qty</th><th>Cost</th><th>Price</th><th>Value</th><th>P&L</th></tr></thead>
        <tbody>
          <tr v-for="p in statusData.positions" :key="p.symbol">
            <td class="mono">{{ p.symbol }}</td>
            <td>{{ p.qty?.toLocaleString() }}</td>
            <td>{{ p.avg_cost?.toFixed(3) }}</td>
            <td>{{ p.current_price?.toFixed(3) }}</td>
            <td>{{ p.market_value?.toLocaleString(undefined, {maximumFractionDigits:0}) }}</td>
            <td :class="p.unrealized_pnl >= 0 ? 'profit' : 'loss'">{{ p.unrealized_pnl?.toFixed(0) }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty">No positions</p>
    </div>

    <div class="card table-card">
      <h4>Recent Orders ({{ (statusData.recent_orders || []).length }})</h4>
      <table class="af" v-if="statusData.recent_orders?.length">
        <thead><tr><th>Date</th><th>Symbol</th><th>Side</th><th>Price</th><th>Qty</th><th>Amount</th></tr></thead>
        <tbody>
          <tr v-for="o in statusData.recent_orders" :key="o.created_at || o.date">
            <td class="mono">{{ (o.date || o.created_at)?.slice(0, 10) }}</td>
            <td class="mono">{{ o.symbol }}</td>
            <td :class="o.side === 'buy' ? 'buy' : 'sell'">{{ o.side }}</td>
            <td>{{ o.price?.toFixed(2) }}</td>
            <td>{{ o.qty?.toLocaleString() }}</td>
            <td>{{ o.amount?.toLocaleString(undefined, {maximumFractionDigits:0}) }}</td>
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
.header-actions { display: flex; align-items: center; gap: 8px; }
.account-overview { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 10px; margin-bottom: 16px; }
.stat-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 10px; display: flex; flex-direction: column; gap: 2px; }
.stat-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.stat-value { font-size: 16px; font-weight: 700; }
.status-text.running { color: #16a34a; }
.status-text.stopped { color: #999; }

.factor-config-card { margin-bottom: 16px; }
.config-header { display: flex; align-items: center; justify-content: space-between; padding: 8px 10px; border-bottom: 1px solid var(--border); }
.config-header h4 { margin: 0; font-size: 11px; text-transform: uppercase; color: var(--text2); font-weight: 600; }
.config-badge { font-size: 10px; background: var(--primary); color: white; padding: 2px 8px; border-radius: 3px; }
.factor-tags { display: flex; flex-wrap: wrap; gap: 4px; padding: 10px; }
.factor-tag { font-size: 10px; padding: 3px 8px; border-radius: 4px; background: var(--hover); color: var(--text2); font-family: var(--mono); cursor: pointer; }
.factor-tag:hover { background: var(--primary); color: white; }
.config-cash { padding: 6px 10px; font-size: 11px; color: var(--text2); border-top: 1px solid var(--border); }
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
.btn-success { background: #16a34a; }
.btn-warning { background: #f59e0b; color: #000; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 8px; font-size: 10px; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
</style>
