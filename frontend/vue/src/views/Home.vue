<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { t } from '../i18n'
import { backtestApi } from '../services/backtest'
import { factorsApi } from '../services/factors'
import { indicatorsApi } from '../services/indicators'
import { jobsApi } from '../services/jobs'
import { marketsApi } from '../services/markets'
import { strategiesApi } from '../services/strategies'
import { tradingApi } from '../services/trading'
import { useJobsStore } from '../stores/jobs'
import HomeChart from '../components/home/HomeChart.vue'

const route = useRoute()
const router = useRouter()
const jobsStore = useJobsStore()

const VIEWS = ['overview', 'portfolio', 'strategies', 'factors', 'jobs'] as const
type HomeView = (typeof VIEWS)[number]

const view = computed<HomeView>(() => {
  const raw = String(route.query.view || '')
  return (VIEWS as readonly string[]).includes(raw) ? (raw as HomeView) : 'overview'
})

const VIEW_TITLES: Record<HomeView, string> = {
  overview: 'Overview',
  portfolio: 'Portfolio',
  strategies: 'Strategies and backtests',
  factors: 'Factors',
  jobs: 'Tasks and alerts',
}
const VIEW_SUBS: Record<HomeView, string> = {
  overview: 'What needs attention across the platform',
  portfolio: 'Paper accounts, equity and positions',
  strategies: 'Strategy sources, deployments and backtest results',
  factors: 'Signal quality across the factor library',
  jobs: 'Background jobs, failures and notifications',
}

const overview = ref<any>(null)
const fleet = ref<any>(null)
const catalog = ref<any>(null)
const notifications = ref<any[]>([])
const runs = ref<any[]>([])
const alerts = ref<any[]>([])
const orders = ref<any[]>([])
const factors = ref<any[]>([])
const strategies = ref<any[]>([])
const failedJobs = ref<any[]>([])
const accountDetail = ref<any>(null)
const equityPoints = ref<any[]>([])
const selectedAccount = ref('')
const loading = ref(false)
const loadError = ref('')

const PALETTE = ['#3b82f6', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#06b6d4', '#ec4899', '#84cc16']

const currencyTotals = computed<any[]>(() => overview.value?.totals?.by_currency || [])
const accounts = computed<any[]>(() => overview.value?.accounts || [])
const runningInstances = computed<any[]>(() => overview.value?.running_instances || [])

const accountNames = computed<Record<string, string>>(() => {
  const map: Record<string, string> = {}
  for (const account of accounts.value) map[account.account_id] = account.name
  return map
})
function accountName(accountId: string) {
  return accountNames.value[accountId] || accountId || '—'
}
function marketName(key: string) {
  const row = (catalog.value?.markets || []).find((m: any) => m.market === key)
  return row ? t(row.label) : key
}
function alertRule(alert: any) {
  const rule = alert.rule || {}
  return `${rule.output || '—'} ${t(rule.operator || 'above')} ${rule.threshold ?? '—'}`
}
function money(value: number | undefined | null) {
  if (value === null || value === undefined) return '—'
  return value.toLocaleString(undefined, { maximumFractionDigits: 0 })
}
function pct(value: number | undefined | null) {
  if (value === null || value === undefined) return '—'
  return (value * 100).toFixed(2) + '%'
}
function when(value: string | undefined | null) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}
function shortName(value: string) {
  const text = String(value || '')
  return text.length > 22 ? `${text.slice(0, 21)}…` : text
}

/** A section must not hold the whole dashboard hostage: a hung or failed
 *  request settles on its own and the rest of the cards still render. */
function withTimeout<T>(promise: Promise<T>, ms = 9000): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(t('Request timed out'))), ms)
    promise.then(
      (value) => { clearTimeout(timer); resolve(value) },
      (error) => { clearTimeout(timer); reject(error) },
    )
  })
}

const loaders = computed(() => {
  const list: { key: string; run: () => Promise<any> }[] = [
    { key: 'overview', run: () => tradingApi.overview() },
    { key: 'catalog', run: () => marketsApi.catalog() },
    { key: 'notifications', run: () => strategiesApi.notifications(true, 8) },
    { key: 'runs', run: () => backtestApi.runs(12) },
    { key: 'alerts', run: () => indicatorsApi.alerts('running') },
    { key: 'failedJobs', run: () => jobsApi.list({ status: 'failed', limit: 8 }) },
  ]
  if (view.value === 'overview' || view.value === 'factors') {
    list.push({
      key: 'factors',
      // No market filter: IC is stored per market, so scoping to a market
      // without stored IC would empty the distribution.
      run: () => factorsApi.list({ limit: 200, sort_by: 'ic_mean', sort_dir: 'desc' }),
    })
  }
  if (view.value === 'strategies') {
    list.push({ key: 'strategies', run: () => strategiesApi.list({ limit: 60 }) })
  }
  if (view.value === 'portfolio') {
    list.push({ key: 'orders', run: () => tradingApi.orders('', 50) })
  }
  if (view.value === 'overview') {
    list.push({ key: 'fleet', run: () => tradingApi.fleet() })
  }
  return list
})

async function load() {
  loading.value = true
  loadError.value = ''
  const pending = loaders.value
  const results = await Promise.allSettled(pending.map(item => withTimeout(item.run())))
  const data: Record<string, any> = {}
  let failed = 0
  results.forEach((res, index) => {
    if (res.status === 'fulfilled') data[pending[index].key] = res.value
    else failed += 1
  })
  if (data.overview) overview.value = data.overview
  if (data.catalog) catalog.value = data.catalog
  if (data.notifications) notifications.value = data.notifications.notifications || []
  if (data.runs) runs.value = data.runs.runs || []
  if (data.alerts) alerts.value = data.alerts.alerts || []
  if (data.orders) orders.value = data.orders.orders || []
  if (data.factors) factors.value = data.factors.factors || []
  if (data.strategies) strategies.value = data.strategies.strategies || []
  if (data.failedJobs) failedJobs.value = data.failedJobs.jobs || []
  if (data.fleet) fleet.value = data.fleet
  if (failed) loadError.value = t('{n} section(s) could not load — showing what is available.', { n: failed })
  loading.value = false
  if (view.value === 'portfolio') {
    if (!selectedAccount.value && accounts.value.length) {
      // Open on the account that actually holds something.
      const busiest = [...accounts.value].sort(
        (a: any, b: any) => (b.positions || 0) - (a.positions || 0) || (b.market_value || 0) - (a.market_value || 0),
      )[0]
      selectedAccount.value = busiest.account_id
    }
    await loadAccount(selectedAccount.value)
  }
}

async function loadAccount(accountId: string) {
  accountDetail.value = null
  equityPoints.value = []
  if (!accountId) return
  const [acct, equity] = await Promise.allSettled([
    withTimeout(tradingApi.account(accountId) as unknown as Promise<any>),
    withTimeout(tradingApi.equity(accountId) as unknown as Promise<{ points: any[] }>),
  ])
  if (acct.status === 'fulfilled') accountDetail.value = acct.value
  if (equity.status === 'fulfilled') equityPoints.value = equity.value.points || []
}

onMounted(load)
watch(view, () => { void load() })

// ── Charts ──────────────────────────────────────────────────────────
const AXIS = { fontSize: 10 }
const GRID = { left: 40, right: 14, top: 16, bottom: 26 }

const icChart = computed(() => {
  const values = factors.value
    .map((row: any) => Number(row.ic_mean))
    .filter((value: number) => Number.isFinite(value))
    .map((value: number) => value * 100)
  if (!values.length) return null
  const bins = 14
  const min = Math.min(...values)
  const max = Math.max(...values)
  const width = (max - min) / bins || 1
  const counts = new Array(bins).fill(0)
  for (const value of values) counts[Math.min(bins - 1, Math.floor((value - min) / width))] += 1
  const points = counts.map((count, index) => [
    Number((min + width * (index + 0.5)).toFixed(3)),
    count,
  ])
  return {
    grid: GRID,
    tooltip: {
      trigger: 'item',
      formatter: (item: any) =>
        `IC ${Number(item.value?.[0]).toFixed(2)}% · ${t('{n} factors', { n: item.value?.[1] ?? 0 })}`,
    },
    xAxis: {
      type: 'value',
      name: 'IC %',
      nameTextStyle: { fontSize: 9, color: '#94a3b8' },
      min,
      max,
      axisLabel: { ...AXIS, formatter: (value: number) => `${Number(value).toFixed(1)}` },
    },
    yAxis: { type: 'value', axisLabel: AXIS, splitLine: { lineStyle: { color: 'rgba(148,163,184,0.16)' } } },
    series: [{
      type: 'bar',
      data: points,
      itemStyle: { color: PALETTE[0], borderRadius: [3, 3, 0, 0] },
      barWidth: '80%',
    }],
  }
})

const runChart = computed(() => {
  const rows = runs.value.slice(0, 8).reverse()
  if (!rows.length) return null
  return {
    grid: { ...GRID, bottom: 54 },
    tooltip: { trigger: 'axis', formatter: (items: any[]) => `${items[0]?.name}: ${Number(items[0]?.value).toFixed(2)}%` },
    xAxis: {
      type: 'category',
      data: rows.map((row: any) => shortName(row.name)),
      axisLabel: { ...AXIS, rotate: 22, interval: 0 },
    },
    yAxis: { type: 'value', axisLabel: { ...AXIS, formatter: '{value}%' }, splitLine: { lineStyle: { color: 'rgba(148,163,184,0.16)' } } },
    series: [{
      type: 'bar',
      data: rows.map((row: any) => Number(row.metrics?.total_return ?? 0) * 100),
      itemStyle: {
        borderRadius: [3, 3, 0, 0],
        color: (params: any) => (params.value >= 0 ? PALETTE[1] : PALETTE[3]),
      },
    }],
  }
})

const jobMixChart = computed(() => {
  const byType = jobsStore.summary?.by_type || {}
  const rows = Object.entries(byType as Record<string, any>)
    .map(([type, value]) => ({
      name: type,
      value: Number(value?.queued || 0) + Number(value?.running || 0) + Number(value?.failed_today || 0),
    }))
    .filter((row) => row.value > 0)
  if (!rows.length) return null
  return {
    tooltip: { trigger: 'item' },
    legend: { bottom: 0, textStyle: { fontSize: 10 }, type: 'scroll' },
    series: [{
      type: 'pie',
      radius: ['46%', '72%'],
      center: ['50%', '44%'],
      avoidLabelOverlap: true,
      itemStyle: { borderRadius: 4, borderColor: 'var(--card)', borderWidth: 2 },
      label: { fontSize: 10 },
      data: rows,
      color: PALETTE,
    }],
  }
})

const equityChart = computed(() => {
  const points = equityPoints.value
  if (points.length < 2) return null
  return {
    grid: { ...GRID, bottom: 30 },
    tooltip: { trigger: 'axis' },
    legend: { top: 0, textStyle: { fontSize: 10 } },
    xAxis: {
      type: 'category',
      data: points.map((point: any) => String(point.trade_date).slice(0, 10)),
      axisLabel: AXIS,
    },
    yAxis: { type: 'value', axisLabel: { ...AXIS, formatter: (value: number) => `${Math.round(value / 1000)}k` }, splitLine: { lineStyle: { color: 'rgba(148,163,184,0.16)' } } },
    series: [
      {
        name: 'Equity',
        type: 'line',
        data: points.map((point: any) => Number(point.equity)),
        smooth: true,
        showSymbol: false,
        itemStyle: { color: PALETTE[0] },
        areaStyle: { color: 'rgba(59,130,246,0.12)' },
      },
      {
        name: 'Cash',
        type: 'line',
        data: points.map((point: any) => Number(point.cash)),
        smooth: true,
        showSymbol: false,
        lineStyle: { type: 'dashed' },
        itemStyle: { color: PALETTE[2] },
      },
    ],
  }
})

const attention = computed(() => [
  ...((fleet.value?.exceptions || []).map((item: any) => ({
    kind: 'ops',
    kindLabel: 'Ops',
    title: t(item.title),
    detail: t('{n} items', { n: item.count }),
    time: '',
    path: item.link,
  }))),
  ...failedJobs.value.map((job: any) => ({
    kind: 'job',
    kindLabel: 'Job',
    title: job.name || job.target || job.id,
    detail: job.error || job.job_type,
    time: job.created_at,
  })),
  ...notifications.value.map((note: any) => ({
    kind: 'note',
    kindLabel: 'Note',
    title: note.title,
    detail: note.body || '',
    time: note.created_at,
  })),
  ...alerts.value.map((alert: any) => ({
    kind: 'alert',
    kindLabel: 'Alert',
    title: `${alert.indicator_key} ${alert.symbol}`,
    detail: alertRule(alert),
    time: alert.last_checked_at,
  })),
])

const topFactors = computed(() => factors.value.filter((row: any) => row.ic_mean != null).slice(0, 12))
const positions = computed<any[]>(() => accountDetail.value?.positions || [])
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>{{ t(VIEW_TITLES[view]) }}</h2>
        <span class="sub">{{ t(VIEW_SUBS[view]) }}</span>
      </div>
      <div class="header-actions">
        <router-link class="btn btn-sm" to="/strategies?view=new">+ {{ t('New strategy') }}</router-link>
        <router-link class="btn btn-sm" to="/strategies/results">{{ t('Run backtest') }}</router-link>
        <button class="btn btn-sm" :disabled="loading" @click="load">
          {{ loading ? t('Refreshing…') : t('Refresh') }}
        </button>
      </div>
    </div>

    <div class="card workflow-card">
      <span class="workflow-title">{{ t('Research path') }}</span>
      <router-link class="workflow-step" to="/markets">{{ t('1. Markets & data') }}</router-link>
      <span class="workflow-arrow">→</span>
      <router-link class="workflow-step" to="/factors">{{ t('2. Factors') }}</router-link>
      <span class="workflow-sep">/</span>
      <router-link class="workflow-step" to="/markets">{{ t('Indicators') }}</router-link>
      <span class="workflow-arrow">→</span>
      <router-link class="workflow-step" to="/strategies">{{ t('3. Strategy') }}</router-link>
      <span class="workflow-arrow">→</span>
      <router-link class="workflow-step" to="/strategies/results">{{ t('4. Backtest') }}</router-link>
      <span class="workflow-arrow">→</span>
      <router-link class="workflow-step" to="/trading?view=operations">{{ t('5. Paper trading') }}</router-link>
    </div>

    <div v-if="loadError" class="app-error-banner">
      <span>{{ loadError }}</span>
      <button class="btn btn-xs" @click="load">{{ t('Retry') }}</button>
    </div>

    <!-- ── Overview ── -->
    <template v-if="view === 'overview'">
      <div class="stat-row home-stats">
        <template v-if="currencyTotals.length">
          <div v-for="bucket in currencyTotals" :key="bucket.currency" class="stat-card">
            <div class="stat-label">{{ bucket.currency }} {{ t('Paper equity') }}</div>
            <div class="stat-value">{{ money(bucket.equity) }}</div>
            <div class="stat-note">{{ t('Cash') }} {{ money(bucket.cash) }}</div>
          </div>
        </template>
        <template v-else>
          <div class="stat-card">
            <div class="stat-label">{{ t('Paper equity') }}</div>
            <div class="stat-value">{{ money(overview?.totals?.equity) }}</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">{{ t('Cash') }}</div>
            <div class="stat-value">{{ money(overview?.totals?.cash) }}</div>
          </div>
        </template>
        <div class="stat-card">
          <div class="stat-label">{{ t('Running instances') }}</div>
          <div class="stat-value">{{ overview?.totals?.running_instances ?? '—' }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('Pending orders') }}</div>
          <div class="stat-value">{{ overview?.totals?.pending_orders ?? '—' }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('Unread notifications') }}</div>
          <div class="stat-value">{{ overview?.totals?.unread_notifications ?? '—' }}</div>
        </div>
      </div>

      <div class="home-grid-2">
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('IC distribution') }}</h3>
            <router-link class="link-btn" to="/factors">{{ t('Open factor library') }} →</router-link>
          </div>
          <HomeChart v-if="icChart" :options="icChart" />
          <div v-else class="placeholder"><p>{{ loading ? t('Loading…') : t('No factor IC yet') }}</p></div>
        </div>
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('Recent backtest returns') }}</h3>
            <router-link class="link-btn" to="/strategies/results">{{ t('All results') }} →</router-link>
          </div>
          <HomeChart v-if="runChart" :options="runChart" />
          <div v-else class="placeholder"><p>{{ loading ? t('Loading…') : t('No backtest yet') }}</p></div>
        </div>
      </div>

      <div class="home-grid-2">
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('Needs attention') }}</h3>
            <router-link class="link-btn" to="/home?view=jobs">{{ t('All tasks') }} →</router-link>
          </div>
          <div v-if="attention.length" class="attention-list">
            <div class="attention-head">
              <span>{{ t('Type') }}</span>
              <span>{{ t('Item') }}</span>
              <span>{{ t('Detail') }}</span>
              <span>{{ t('Time') }}</span>
            </div>
            <div
              v-for="(item, index) in attention.slice(0, 8)"
              :key="index"
              class="attention-row"
              :class="{ clickable: item.path }"
              @click="item.path && router.push(item.path)"
            >
              <span class="badge" :class="item.kind === 'job' || item.kind === 'ops' ? 'red' : item.kind === 'alert' ? 'amber' : 'blue'">{{ t(item.kindLabel) }}</span>
              <span class="attention-title">{{ item.title }}</span>
              <span class="attention-detail">{{ item.detail }}</span>
              <span class="attention-time mono">{{ when(item.time) }}</span>
            </div>
          </div>
          <div v-else class="placeholder"><p>{{ t('Nothing to report.') }}</p></div>
        </div>
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('Running instances') }}</h3>
            <router-link class="link-btn" to="/strategies">{{ t('All strategies') }} →</router-link>
          </div>
          <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Instance') }}</th><th>{{ t('Version') }}</th><th>{{ t('Next run') }}</th><th>{{ t('Last run') }}</th></tr></thead>
              <tbody>
                <tr v-for="instance in runningInstances" :key="instance.instance_id">
                  <td>{{ instance.name }}</td>
                  <td class="mono">v{{ instance.source_version }}</td>
                  <td class="mono">{{ when(instance.next_run_at) }}</td>
                  <td class="mono">{{ when(instance.last_run_at) }}</td>
                </tr>
                <tr v-if="!runningInstances.length"><td colspan="4" class="empty">{{ t('No running instances.') }}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </template>

    <!-- ── Portfolio ── -->
    <template v-else-if="view === 'portfolio'">
      <div class="stat-row home-stats">
        <div v-for="account in accounts" :key="account.account_id" class="stat-card">
          <div class="stat-label">{{ account.name }}</div>
          <div class="stat-value">{{ money(account.market_value) }}</div>
          <div class="stat-note">{{ t('Cash') }} {{ money(account.cash) }} · {{ account.positions }} {{ t('positions') }}</div>
        </div>
        <div v-if="!accounts.length" class="stat-card">
          <div class="stat-label">{{ t('Paper equity') }}</div>
          <div class="stat-value">{{ money(overview?.totals?.equity) }}</div>
        </div>
      </div>

      <div class="card">
        <div class="detail-head">
          <h3>{{ t('Equity curve') }}</h3>
          <select v-model="selectedAccount" class="select-sm" @change="loadAccount(selectedAccount)">
            <option v-for="account in accounts" :key="account.account_id" :value="account.account_id">
              {{ account.name }}
            </option>
          </select>
        </div>
        <HomeChart v-if="equityChart" :options="equityChart" height="300px" />
        <div v-else class="placeholder"><p>{{ loading ? t('Loading…') : t('No equity snapshot yet') }}</p></div>
      </div>

      <div class="home-grid-2">
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('Positions') }}</h3>
            <router-link class="link-btn" to="/trading">{{ t('Trading') }} →</router-link>
          </div>
          <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Symbol') }}</th><th class="num">{{ t('Quantity') }}</th><th class="num">{{ t('Price') }}</th><th class="num">{{ t('Market value') }}</th></tr></thead>
              <tbody>
                <tr v-for="position in positions" :key="position.symbol">
                  <td class="mono">{{ position.symbol }}</td>
                  <td class="num">{{ position.shares }}</td>
                  <td class="num">{{ position.price ?? '—' }}</td>
                  <td class="num">{{ money(position.market_value) }}</td>
                </tr>
                <tr v-if="!positions.length"><td colspan="4" class="empty">{{ t('No positions.') }}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('Orders') }}</h3>
            <router-link class="link-btn" to="/trading?view=orders">{{ t('All orders') }} →</router-link>
          </div>
          <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Account') }}</th><th>{{ t('Symbol') }}</th><th>{{ t('Side') }}</th><th class="num">{{ t('Quantity') }}</th><th>{{ t('Status') }}</th></tr></thead>
              <tbody>
                <tr v-for="order in orders.slice(0, 12)" :key="order.order_id">
                  <td>{{ accountName(order.account_id) }}</td>
                  <td class="mono">{{ order.symbol }}</td>
                  <td><span class="badge" :class="order.side === 'buy' ? 'green' : 'red'">{{ t(order.side) }}</span></td>
                  <td class="num">{{ order.shares }}</td>
                  <td>{{ t(order.status) }}</td>
                </tr>
                <tr v-if="!orders.length"><td colspan="5" class="empty">{{ t('No orders yet.') }}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </template>

    <!-- ── Strategies ── -->
    <template v-else-if="view === 'strategies'">
      <div class="home-grid-2">
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('Strategies') }}</h3>
            <router-link class="link-btn" to="/strategies">{{ t('All strategies') }} →</router-link>
          </div>
          <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Name') }}</th><th>{{ t('Market') }}</th><th>{{ t('Universe') }}</th><th>{{ t('Engine') }}</th></tr></thead>
              <tbody>
                <tr v-for="strategy in strategies" :key="strategy.strategy_id">
                  <td>
                    <router-link :to="`/strategies?id=${strategy.strategy_id}`">{{ strategy.strategy_name }}</router-link>
                  </td>
                  <td>{{ marketName(strategy.market) }}</td>
                  <td>{{ strategy.universe }}</td>
                  <td>{{ strategy.engine }}</td>
                </tr>
                <tr v-if="!strategies.length"><td colspan="4" class="empty">{{ t('No strategies yet.') }}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('Recent backtest returns') }}</h3>
            <router-link class="link-btn" to="/strategies/results">{{ t('All results') }} →</router-link>
          </div>
          <HomeChart v-if="runChart" :options="runChart" />
          <div v-else class="placeholder"><p>{{ loading ? t('Loading…') : t('No backtest yet') }}</p></div>
        </div>
      </div>
      <div class="card">
        <div class="detail-head">
          <h3>{{ t('Running instances') }}</h3>
        </div>
        <div class="table-scroll">
          <table class="af">
            <thead><tr><th>{{ t('Instance') }}</th><th>{{ t('Version') }}</th><th>{{ t('Next run') }}</th><th>{{ t('Last run') }}</th></tr></thead>
            <tbody>
              <tr v-for="instance in runningInstances" :key="instance.instance_id">
                <td>{{ instance.name }}</td>
                <td class="mono">v{{ instance.source_version }}</td>
                <td class="mono">{{ when(instance.next_run_at) }}</td>
                <td class="mono">{{ when(instance.last_run_at) }}</td>
              </tr>
              <tr v-if="!runningInstances.length"><td colspan="4" class="empty">{{ t('No running instances.') }}</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>

    <!-- ── Factors ── -->
    <template v-else-if="view === 'factors'">
      <div class="home-grid-2">
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('IC distribution') }}</h3>
            <router-link class="link-btn" to="/factors">{{ t('Open factor library') }} →</router-link>
          </div>
          <HomeChart v-if="icChart" :options="icChart" height="300px" />
          <div v-else class="placeholder"><p>{{ loading ? t('Loading…') : t('No factor IC yet') }}</p></div>
        </div>
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('Top factors by IC') }}</h3>
          </div>
          <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Factor') }}</th><th class="num">{{ t('IC Mean') }}</th><th class="num">ICIR</th><th class="num">{{ t('Pos Ratio') }}</th></tr></thead>
              <tbody>
                <tr v-for="factor in topFactors" :key="factor.factor">
                  <td>
                    <router-link :to="{ path: '/factors', query: { factor: factor.factor } }">{{ factor.factor }}</router-link>
                  </td>
                  <td class="num" :class="(factor.ic_mean ?? 0) >= 0 ? 'pos' : 'neg'">{{ pct(factor.ic_mean) }}</td>
                  <td class="num">{{ factor.ic_ir?.toFixed?.(2) ?? '—' }}</td>
                  <td class="num">{{ factor.ic_positive_ratio != null ? (factor.ic_positive_ratio * 100).toFixed(1) + '%' : '—' }}</td>
                </tr>
                <tr v-if="!topFactors.length"><td colspan="4" class="empty">{{ t('No factor IC yet') }}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </template>

    <!-- ── Tasks and alerts ── -->
    <template v-else-if="view === 'jobs'">
      <div class="stat-row home-stats">
        <div class="stat-card">
          <div class="stat-label">{{ t('Running') }}</div>
          <div class="stat-value">{{ jobsStore.summary?.counts?.running || 0 }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('Queued') }}</div>
          <div class="stat-value">{{ jobsStore.summary?.counts?.queued || 0 }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('Failed (24h)') }}</div>
          <div class="stat-value">{{ jobsStore.summary?.counts?.failed_today || 0 }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('Workers') }}</div>
          <div class="stat-value">{{ jobsStore.workerCount }}</div>
        </div>
      </div>

      <div class="home-grid-2">
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('Failed jobs') }}</h3>
            <router-link class="link-btn" to="/tasks">{{ t('All tasks') }} →</router-link>
          </div>
          <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Type') }}</th><th>{{ t('Target') }}</th><th>{{ t('Status') }}</th><th>{{ t('Time') }}</th></tr></thead>
              <tbody>
                <tr v-for="job in failedJobs" :key="job.id">
                  <td>{{ job.job_type }}</td>
                  <td class="mono">{{ job.name || job.target || job.id }}</td>
                  <td><span class="badge red">{{ t(job.status) }}</span></td>
                  <td class="mono">{{ when(job.created_at) }}</td>
                </tr>
                <tr v-if="!failedJobs.length"><td colspan="4" class="empty">{{ t('No failed job.') }}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('Job mix') }}</h3>
          </div>
          <HomeChart v-if="jobMixChart" :options="jobMixChart" height="280px" />
          <div v-else class="placeholder"><p>{{ t('No job yet') }}</p></div>
        </div>
      </div>

      <div class="home-grid-2">
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('Notifications') }}</h3>
          </div>
          <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Kind') }}</th><th>{{ t('Title') }}</th><th>{{ t('Time') }}</th></tr></thead>
              <tbody>
                <tr v-for="note in notifications" :key="note.id">
                  <td><span class="badge gray">{{ t(note.kind || 'info') }}</span></td>
                  <td>{{ note.title }}</td>
                  <td class="mono">{{ when(note.created_at) }}</td>
                </tr>
                <tr v-if="!notifications.length"><td colspan="3" class="empty">{{ t('No unread notifications.') }}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
        <div class="card">
          <div class="detail-head">
            <h3>{{ t('Alerts') }}</h3>
            <router-link class="link-btn" to="/markets?panel=alerts">{{ t('All alerts') }} →</router-link>
          </div>
          <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Indicator') }}</th><th>{{ t('Symbol') }}</th><th>{{ t('Rule') }}</th><th>{{ t('Status') }}</th></tr></thead>
              <tbody>
                <tr v-for="alert in alerts" :key="alert.alert_id">
                  <td class="mono">{{ alert.indicator_key }}</td>
                  <td class="mono">{{ alert.symbol }}</td>
                  <td>{{ alertRule(alert) }}</td>
                  <td><span class="badge" :class="alert.status === 'running' ? 'green' : 'gray'">{{ t(alert.status || 'idle') }}</span></td>
                </tr>
                <tr v-if="!alerts.length"><td colspan="4" class="empty">{{ t('No alerts.') }}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.home-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(118px, 1fr)); }
.home-stats .stat-card { padding: 10px 12px; }
.home-grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 12px; margin-bottom: 12px; }
.detail-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 8px; }
.detail-head h3 { font-size: 13px; margin: 0; }
.link-btn { font-size: 11px; color: var(--primary); text-decoration: none; white-space: nowrap; }
.link-btn:hover { text-decoration: underline; }
.attention-list { display: flex; flex-direction: column; }
.attention-head { display: flex; gap: 8px; padding: 2px 0 4px; border-bottom: 1px solid var(--border); font-size: 9px; color: var(--text2); text-transform: uppercase; }
.attention-head span:first-child { width: 44px; }
.attention-head span:nth-child(2) { flex: 1; }
.attention-head span:nth-child(3) { flex: 2; }
.attention-head span:last-child { width: 70px; text-align: right; }
.attention-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 0;
  border-bottom: 1px solid var(--border);
  font-size: 11px;
}
.attention-row:last-child { border-bottom: none; }
.attention-row.clickable { cursor: pointer; }
.attention-row.clickable:hover { background: var(--hover); }
.workflow-card { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 8px 12px; margin-bottom: 12px; }
.workflow-title { font-size: 11px; font-weight: 600; color: var(--text2); margin-right: 4px; }
.workflow-step { font-size: 11px; color: var(--primary); text-decoration: none; }
.workflow-step:hover { text-decoration: underline; }
.workflow-arrow, .workflow-sep { font-size: 10px; color: var(--text2); }
.attention-title { font-weight: 600; white-space: nowrap; }
.attention-detail { color: var(--text2); flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.attention-time { color: var(--text2); font-size: 10px; white-space: nowrap; }
</style>
