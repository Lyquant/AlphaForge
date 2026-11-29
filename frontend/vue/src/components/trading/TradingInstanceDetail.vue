<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { t } from '../../i18n'
import { tradingApi } from '../../services/trading'
import PerformanceChart from '../charts/PerformanceChart.vue'

const props = defineProps<{
  instance: any
  accounts: any[]
  sourceName: string
  approvePlan: (planId: string) => Promise<void>
  executePlan: (plan: any) => Promise<void>
}>()
const emit = defineEmits<{ close: [] }>()
const router = useRouter()

const tab = ref<'overview' | 'plans' | 'orders' | 'positions' | 'activity'>('overview')
const plans = ref<any[]>([])
const orders = ref<any[]>([])
const audit = ref<any[]>([])
const positions = ref<any[]>([])
const equityPoints = ref<any[]>([])
const loading = ref(false)
const error = ref('')
const actionBusy = ref(false)

const account = computed(() =>
  props.accounts.find(item => item.account_id === props.instance?.account_id)
  || props.accounts.find(item => item.instance_id === props.instance?.instance_id)
  || null,
)
const accountId = computed(() => String(account.value?.account_id || props.instance?.account_id || ''))

async function load() {
  const id = String(props.instance?.instance_id || '')
  if (!id) return
  loading.value = true
  error.value = ''
  const equityAccountId = accountId.value
  const equityRequest = equityAccountId
    ? (tradingApi.equity(equityAccountId) as unknown as Promise<any>)
    : Promise.resolve({ points: [] })
  const [planRes, orderRes, auditRes, positionRes, equityRes] = await Promise.allSettled([
    tradingApi.plans('', id) as unknown as Promise<any>,
    tradingApi.orders('', 500, id) as unknown as Promise<any>,
    tradingApi.audit('', 200, id) as unknown as Promise<any>,
    tradingApi.strategyPositions(id) as unknown as Promise<any>,
    equityRequest,
  ])
  if (planRes.status === 'fulfilled') plans.value = planRes.value.plans || []
  if (orderRes.status === 'fulfilled') orders.value = orderRes.value.orders || []
  if (auditRes.status === 'fulfilled') audit.value = auditRes.value.audit || []
  if (positionRes.status === 'fulfilled') positions.value = positionRes.value.positions || []
  if (equityRes.status === 'fulfilled') {
    equityPoints.value = (equityRes.value.points || []).filter(
      (point: any) => String(point.instance_id || '') === id,
    )
  }
  if ([planRes, orderRes, auditRes, positionRes, equityRes].every(item => item.status === 'rejected')) {
    error.value = t('Could not load this instance')
  }
  loading.value = false
}

function when(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value).slice(0, 19).replace('T', ' ') : date.toLocaleString()
}

const equitySeries = computed(() => {
  let peak = -Infinity
  return equityPoints.value.map((point: any) => {
    const equity = Number(point.equity) || 0
    peak = Math.max(peak, equity)
    return {
      trade_date: point.trade_date,
      equity,
      drawdown: peak > 0 ? equity / peak - 1 : 0,
    }
  })
})

const equityMetrics = computed(() => {
  const points = equitySeries.value
  if (!points.length) return null
  const first = points[0].equity
  const last = points[points.length - 1].equity
  return {
    equity: last,
    pnl: last - first,
    totalReturn: first ? last / first - 1 : null,
    maxDrawdown: Math.min(...points.map(point => point.drawdown)),
  }
})

function money(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return Math.round(Number(value)).toLocaleString()
}

function pct(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return `${(Number(value) * 100).toFixed(2)}%`
}

function openSource() {
  if (!props.instance?.source_id) return
  void router.push({
    path: '/strategies',
    query: { id: props.instance.source_id, tab: 'instances', instance: props.instance.instance_id },
  })
}

async function approve(plan: any) {
  if (actionBusy.value) return
  actionBusy.value = true
  try {
    await props.approvePlan(plan.plan_id)
    await load()
  } finally {
    actionBusy.value = false
  }
}

async function execute(plan: any) {
  if (actionBusy.value) return
  actionBusy.value = true
  try {
    await props.executePlan(plan)
    await load()
  } finally {
    actionBusy.value = false
  }
}

function accountLabel(id: string) {
  return props.accounts.find((item: any) => item.account_id === id)?.name || account.value?.name || id || '—'
}

onMounted(load)
watch(() => props.instance?.instance_id, load)
</script>

<template>
  <div class="instance-detail">
    <div class="card">
      <div class="detail-head">
        <div>
          <button class="back-link" @click="emit('close')">← {{ t('Back to instances') }}</button>
          <h3>{{ instance.name }}</h3>
          <span class="sub">
            {{ sourceName }} · v{{ instance.source_version }} ·
            {{ instance.execution_mode }} · {{ t(instance.status) }}
          </span>
        </div>
        <div class="row-actions">
          <span class="badge" :class="instance.status === 'running' ? 'green' : instance.status === 'paused' ? 'amber' : 'gray'">{{ t(instance.status) }}</span>
          <button class="btn btn-sm" @click="openSource">{{ t('Open strategy source') }}</button>
        </div>
      </div>

      <div class="stat-row instance-stats">
        <div class="stat-card"><div class="stat-value">{{ accountLabel(instance.account_id) }}</div><div class="stat-label">{{ t('Account') }}</div></div>
        <div class="stat-card"><div class="stat-value">{{ plans.length }}</div><div class="stat-label">{{ t('Plans') }}</div></div>
        <div class="stat-card"><div class="stat-value">{{ orders.length }}</div><div class="stat-label">{{ t('Orders') }}</div></div>
        <div class="stat-card"><div class="stat-value">{{ positions.length }}</div><div class="stat-label">{{ t('Positions') }}</div></div>
        <div class="stat-card"><div class="stat-value mono">{{ when(instance.next_run_at) }}</div><div class="stat-label">{{ t('Next run') }}</div></div>
        <div class="stat-card"><div class="stat-value mono">{{ when(instance.last_run_at) }}</div><div class="stat-label">{{ t('Last run') }}</div></div>
      </div>

      <div class="card instance-equity">
        <div class="detail-head">
          <div>
            <h3>{{ t('Equity curve') }}</h3>
            <span class="sub">{{ t('Account {name}', { name: accountLabel(instance.account_id) }) }}</span>
          </div>
          <div v-if="equityMetrics" class="row-actions instance-equity-values">
            <span><span class="stat-label">{{ t('P&L') }}</span><b :class="equityMetrics.pnl >= 0 ? 'pos' : 'neg'">{{ money(equityMetrics.pnl) }}</b></span>
            <span><span class="stat-label">{{ t('Total return') }}</span><b :class="(equityMetrics.totalReturn ?? 0) >= 0 ? 'pos' : 'neg'">{{ pct(equityMetrics.totalReturn) }}</b></span>
            <span><span class="stat-label">{{ t('Max drawdown') }}</span><b>{{ pct(equityMetrics.maxDrawdown) }}</b></span>
          </div>
        </div>
        <PerformanceChart
          v-if="equityPoints.length"
          :points="equityPoints"
          :height="250"
        />
        <div v-else class="empty">{{ t('No equity snapshots for this instance yet.') }}</div>
      </div>

      <div class="tab-bar">
        <button v-for="item in [
          { key: 'overview', label: 'Overview' },
          { key: 'plans', label: 'Plans' },
          { key: 'orders', label: 'Orders' },
          { key: 'positions', label: 'Positions' },
          { key: 'activity', label: 'Activity' },
        ]" :key="item.key" class="tab-btn" :class="{ active: tab === item.key }" @click="tab = item.key as any">
          {{ t(item.label) }}
        </button>
      </div>

      <div v-if="loading" class="placeholder"><p>{{ t('Loading…') }}</p></div>
      <div v-else-if="error" class="form-warning">{{ error }}</div>

      <template v-else>
        <div v-if="tab === 'overview'" class="overview-grid">
          <div><span class="stat-label">{{ t('Instance') }}</span><div class="mono">{{ instance.instance_id }}</div></div>
          <div><span class="stat-label">{{ t('Source') }}</span><div>{{ sourceName }}</div></div>
          <div><span class="stat-label">{{ t('Market') }}</span><div class="mono">{{ instance.market }} · {{ instance.universe }} · {{ instance.interval }}</div></div>
          <div><span class="stat-label">{{ t('Mode') }}</span><div>{{ t(instance.execution_mode) }}</div></div>
          <div><span class="stat-label">{{ t('Account') }}</span><div>{{ account ? account.name : t('Account missing') }}</div></div>
          <div><span class="stat-label">{{ t('Schedule') }}</span><div class="mono">{{ instance.config?.schedule_time || '18:30' }}</div></div>
        </div>

        <div v-else-if="tab === 'plans'" class="table-scroll">
          <table class="af">
            <thead><tr><th>{{ t('Plan') }}</th><th>{{ t('Status') }}</th><th>{{ t('Mode') }}</th><th>{{ t('Date') }}</th><th class="num">{{ t('Orders') }}</th><th class="num">{{ t('Done') }}</th><th></th></tr></thead>
            <tbody>
              <tr v-for="plan in plans" :key="plan.plan_id">
                <td class="mono">{{ plan.plan_id }}</td>
                <td><span class="badge gray">{{ t(plan.status) }}</span></td>
                <td>{{ t(plan.execution_mode) }}</td>
                <td class="mono">{{ plan.trade_date }}</td>
                <td class="num">{{ plan.order_count ?? 0 }}</td>
                <td class="num">{{ plan.done_count ?? 0 }}</td>
                <td class="row-actions">
                  <button
                    v-if="plan.status === 'planned'"
                    class="btn btn-xs"
                    :disabled="actionBusy"
                    @click="approve(plan)"
                  >{{ t('Approve') }}</button>
                  <button
                    v-else-if="plan.status === 'approved'"
                    class="btn btn-xs btn-primary"
                    :disabled="actionBusy"
                    @click="execute(plan)"
                  >{{ t('Execute') }}</button>
                </td>
              </tr>
              <tr v-if="!plans.length"><td colspan="7" class="empty">{{ t('No plans yet.') }}</td></tr>
            </tbody>
          </table>
        </div>

        <div v-else-if="tab === 'orders'" class="table-scroll">
          <table class="af">
            <thead><tr><th>{{ t('Date') }}</th><th>{{ t('Instrument') }}</th><th>{{ t('Side') }}</th><th class="num">{{ t('Shares') }}</th><th class="num">{{ t('Filled') }}</th><th class="num">{{ t('Price') }}</th><th>{{ t('Status') }}</th></tr></thead>
            <tbody>
              <tr v-for="order in orders" :key="order.order_id">
                <td class="mono">{{ order.trade_date }}</td>
                <td class="mono">{{ order.symbol }}</td>
                <td>{{ t(order.side) }}</td>
                <td class="num">{{ order.shares }}</td>
                <td class="num">{{ order.filled_quantity || order.shares }}</td>
                <td class="num">{{ (order.avg_fill_price || order.filled_price)?.toFixed?.(2) ?? '—' }}</td>
                <td><span class="badge gray">{{ t(order.status) }}</span></td>
              </tr>
              <tr v-if="!orders.length"><td colspan="7" class="empty">{{ t('No orders yet.') }}</td></tr>
            </tbody>
          </table>
        </div>

        <div v-else-if="tab === 'positions'" class="table-scroll">
          <table class="af">
            <thead><tr><th>{{ t('Instrument') }}</th><th class="num">{{ t('Shares') }}</th><th class="num">{{ t('Avg cost') }}</th></tr></thead>
            <tbody>
              <tr v-for="position in positions" :key="position.symbol">
                <td class="mono">{{ position.symbol }}</td>
                <td class="num">{{ position.shares }}</td>
                <td class="num">{{ position.avg_cost?.toFixed?.(2) ?? '—' }}</td>
              </tr>
              <tr v-if="!positions.length"><td colspan="3" class="empty">{{ t('No positions yet.') }}</td></tr>
            </tbody>
          </table>
        </div>

        <div v-else class="table-scroll">
          <table class="af">
            <thead><tr><th>{{ t('Time') }}</th><th>{{ t('Action') }}</th><th>{{ t('Instrument') }}</th><th>{{ t('Detail') }}</th></tr></thead>
            <tbody>
              <tr v-for="item in audit" :key="item.id">
                <td class="mono">{{ when(item.created_at) }}</td>
                <td>{{ t(item.action) }}</td>
                <td class="mono">{{ item.symbol || '—' }}</td>
                <td class="detail-cell">{{ JSON.stringify(item.detail) }}</td>
              </tr>
              <tr v-if="!audit.length"><td colspan="4" class="empty">{{ t('Nothing recorded yet.') }}</td></tr>
            </tbody>
          </table>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.instance-equity { margin-bottom: 12px; padding: 12px; }
.instance-equity .detail-head { margin-bottom: 6px; }
.instance-equity-values { gap: 16px; }
.instance-equity-values > span { display: flex; flex-direction: column; gap: 1px; }
.instance-equity-values b { font-size: 13px; }
.back-link { border: none; background: transparent; color: var(--text2); font-size: 11px; padding: 0; margin-bottom: 2px; cursor: pointer; }
.back-link:hover { color: var(--primary); }
.instance-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px; margin: 10px 0 12px; }
.instance-stats .stat-card { padding: 10px 12px; }
.overview-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px 18px; margin-top: 10px; }
.detail-cell { max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 11px; }
</style>
