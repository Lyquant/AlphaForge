<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { t } from '../../i18n'
import { tradingApi } from '../../services/trading'

const props = defineProps<{
  instance: any
  accounts: any[]
  sourceName: string
}>()
const emit = defineEmits<{ close: [] }>()
const router = useRouter()

const tab = ref<'overview' | 'plans' | 'orders' | 'positions' | 'activity'>('overview')
const plans = ref<any[]>([])
const orders = ref<any[]>([])
const audit = ref<any[]>([])
const positions = ref<any[]>([])
const loading = ref(false)
const error = ref('')

const account = computed(() =>
  props.accounts.find(item => item.account_id === props.instance?.account_id) || null,
)

async function load() {
  const id = String(props.instance?.instance_id || '')
  if (!id) return
  loading.value = true
  error.value = ''
  const [planRes, orderRes, auditRes, positionRes] = await Promise.allSettled([
    tradingApi.plans('', id) as unknown as Promise<any>,
    tradingApi.orders('', 500, id) as unknown as Promise<any>,
    tradingApi.audit('', 200, id) as unknown as Promise<any>,
    tradingApi.strategyPositions(id) as unknown as Promise<any>,
  ])
  if (planRes.status === 'fulfilled') plans.value = planRes.value.plans || []
  if (orderRes.status === 'fulfilled') orders.value = orderRes.value.orders || []
  if (auditRes.status === 'fulfilled') audit.value = auditRes.value.audit || []
  if (positionRes.status === 'fulfilled') positions.value = positionRes.value.positions || []
  if ([planRes, orderRes, auditRes, positionRes].every(item => item.status === 'rejected')) {
    error.value = t('Could not load this instance')
  }
  loading.value = false
}

function when(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value).slice(0, 19).replace('T', ' ') : date.toLocaleString()
}

function openSource() {
  if (!props.instance?.source_id) return
  void router.push({
    path: '/strategies',
    query: { id: props.instance.source_id, tab: 'instances', instance: props.instance.instance_id },
  })
}

function accountLabel(id: string) {
  return props.accounts.find((item: any) => item.account_id === id)?.name || id || '—'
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
            <thead><tr><th>{{ t('Plan') }}</th><th>{{ t('Status') }}</th><th>{{ t('Mode') }}</th><th>{{ t('Date') }}</th><th class="num">{{ t('Orders') }}</th><th class="num">{{ t('Done') }}</th></tr></thead>
            <tbody>
              <tr v-for="plan in plans" :key="plan.plan_id">
                <td class="mono">{{ plan.plan_id }}</td>
                <td><span class="badge gray">{{ t(plan.status) }}</span></td>
                <td>{{ t(plan.execution_mode) }}</td>
                <td class="mono">{{ plan.trade_date }}</td>
                <td class="num">{{ plan.order_count ?? 0 }}</td>
                <td class="num">{{ plan.done_count ?? 0 }}</td>
              </tr>
              <tr v-if="!plans.length"><td colspan="6" class="empty">{{ t('No plans yet.') }}</td></tr>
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
.back-link { border: none; background: transparent; color: var(--text2); font-size: 11px; padding: 0; margin-bottom: 2px; cursor: pointer; }
.back-link:hover { color: var(--primary); }
.instance-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px; margin: 10px 0 12px; }
.instance-stats .stat-card { padding: 10px 12px; }
.overview-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px 18px; margin-top: 10px; }
.detail-cell { max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 11px; }
</style>
