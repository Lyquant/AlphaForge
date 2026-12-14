<script setup lang="ts">
import { computed } from 'vue'
import { t } from '../../i18n'
import type { TradeAccount } from '../../services/trading'

const props = defineProps<{
  fleet: any
  portfolio: any
  instances: any[]
  accounts: TradeAccount[]
  mode: 'paper' | 'live'
  loading: boolean
  busy: boolean
  runTick: () => void
  matchAll: () => void
  refresh: () => void
  openAccount: (id: string) => void
  openInstance: (inst: any) => void
  planInstance: (id: string) => void
  setInstanceStatus: (id: string, action: 'start' | 'pause' | 'stop') => void
}>()

const totals = computed(() => props.fleet?.totals || {})
const portfolioAccounts = computed(() =>
  (props.portfolio?.accounts || []).filter((account: any) => account.mode === props.mode),
)
const portfolioEquity = computed(() =>
  portfolioAccounts.value.reduce((sum: number, account: any) => sum + Number(account.equity || 0), 0),
)
const portfolioCash = computed(() =>
  portfolioAccounts.value.reduce((sum: number, account: any) => sum + Number(account.cash || 0), 0),
)
const portfolioMarketValue = computed(() =>
  portfolioAccounts.value.reduce((sum: number, account: any) => sum + Number(account.market_value || 0), 0),
)
const portfolioPositions = computed(() =>
  portfolioAccounts.value.reduce((sum: number, account: any) => sum + Number(account.positions || 0), 0),
)
const portfolioCurrency = computed(() => portfolioAccounts.value[0]?.currency || '')
const ALLOC_COLORS = ['#3b82f6', '#f59e0b', '#8b5cf6', '#10b981', '#ef4444', '#06b6d4']
const allocation = computed(() => {
  const total = portfolioEquity.value
  return [...portfolioAccounts.value]
    .sort((a: any, b: any) => Number(b.equity || 0) - Number(a.equity || 0))
    .map((account: any, index: number) => ({
      ...account,
      share: total > 0 ? (Number(account.equity || 0) / total) * 100 : 0,
      color: ALLOC_COLORS[index % ALLOC_COLORS.length],
    }))
})

function money(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return Math.round(Number(value)).toLocaleString()
}
const exceptions = computed(() => props.fleet?.exceptions || [])
const exceptionItems = computed(() => exceptions.value.reduce((sum: number, item: any) => sum + Number(item.count || 0), 0))
const recentPlans = computed(() => props.fleet?.recent_plans || [])
const recentActivity = computed(() => props.fleet?.recent_activity || [])
const fleetInstances = computed(() => props.fleet?.instances || props.instances.slice(0, 12))

const kpis = computed(() => [
  { key: 'accounts', label: t('Accounts'), value: totals.value.accounts ?? '—', tone: 'blue' },
  { key: 'running', label: t('Running instances'), value: totals.value.running_instances ?? '—', tone: 'green' },
  { key: 'due', label: t('Due now'), value: totals.value.due_instances ?? '—', tone: 'amber' },
  { key: 'approvals', label: t('Pending approvals'), value: totals.value.pending_approvals ?? '—', tone: 'amber' },
  { key: 'orders', label: t('Pending orders'), value: totals.value.pending_orders ?? '—', tone: 'blue' },
  { key: 'alerts', label: t('Unread alerts'), value: totals.value.unread_notifications ?? '—', tone: 'red' },
])

function accountName(row: any) {
  return row?.account_name || props.accounts.find(a => a.account_id === row?.account_id)?.name || '—'
}

function strategyName(row: any) {
  return row?.strategy_name || row?.source_id || '—'
}

function when(value: string | null | undefined) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

const statusClass = (status: string) =>
  status === 'running' ? 'green' : status === 'paused' ? 'amber' : 'gray'
</script>

<template>
  <div class="operations">
    <div class="ops-toolbar">
      <span class="sub">{{ t('Fleet status across every account and strategy instance') }}</span>
      <div class="row-actions">
        <button class="btn btn-sm" :disabled="busy" @click="props.refresh">{{ t('Refresh') }}</button>
        <template v-if="props.mode === 'paper'">
          <button class="btn btn-sm" :disabled="busy" @click="props.runTick">{{ t('Run tick') }}</button>
          <button class="btn btn-sm" :disabled="busy" @click="props.matchAll">{{ t('Match all') }}</button>
        </template>
      </div>
    </div>

    <div class="card portfolio-card">
      <div class="card-head">
        <h3>{{ t('Portfolio') }}</h3>
        <span class="sub">
          {{ props.mode === 'paper' ? t('Paper') : t('Live') }}
          · {{ t('{n} accounts', { n: portfolioAccounts.length }) }}
        </span>
      </div>
      <div class="portfolio-stats">
        <div>
          <span class="stat-label">{{ t('Equity') }}</span>
          <span class="stat-value-sm">{{ money(portfolioEquity) }} <span v-if="portfolioCurrency" class="sub">{{ portfolioCurrency }}</span></span>
        </div>
        <div>
          <span class="stat-label">{{ t('Cash') }}</span>
          <span class="stat-value-sm">{{ money(portfolioCash) }}</span>
        </div>
        <div>
          <span class="stat-label">{{ t('Market value') }}</span>
          <span class="stat-value-sm">{{ money(portfolioMarketValue) }}</span>
        </div>
        <div>
          <span class="stat-label">{{ t('Positions') }}</span>
          <span class="stat-value-sm">{{ portfolioPositions }}</span>
        </div>
      </div>
      <div v-if="allocation.length" class="alloc">
        <div v-for="row in allocation" :key="row.account_id" class="alloc-row">
          <button class="link-btn alloc-name" @click="props.openAccount(row.account_id)">{{ row.name }}</button>
          <div class="alloc-bar"><div :style="{ width: `${row.share}%`, background: row.color }"></div></div>
          <span class="alloc-pct">{{ row.share.toFixed(1) }}%</span>
          <span class="mono alloc-val">{{ money(row.equity) }}</span>
        </div>
      </div>
      <div v-else class="empty">{{ t('No accounts in this mode.') }}</div>
    </div>

    <div class="kpi-grid">
      <div v-for="item in kpis" :key="item.key" class="card stat-card" :class="`stat-${item.tone}`">
        <div class="stat-value">{{ item.value }}</div>
        <div class="stat-label">{{ item.label }}</div>
      </div>
    </div>

    <div class="ops-grid">
      <div class="card">
        <div class="card-head">
          <h3>{{ t('Exceptions') }}</h3>
          <span class="sub">{{ exceptions.length ? t('{types} exception types · {items} items', { types: exceptions.length, items: exceptionItems }) : t('Nothing needs attention') }}</span>
        </div>
        <div v-if="exceptions.length" class="exception-list">
          <RouterLink v-for="item in exceptions" :key="item.kind" :to="item.link" class="exception-row">
            <span class="badge" :class="item.severity === 'critical' ? 'red' : item.severity === 'warning' ? 'amber' : 'blue'">
              {{ item.count }}
            </span>
            <span class="exception-title">{{ t(item.title) }}</span>
            <span class="exception-arrow">→</span>
          </RouterLink>
        </div>
        <div v-else class="empty">{{ t('No exceptions.') }}</div>
      </div>

      <div class="card">
        <div class="card-head">
          <h3>{{ t('Recent plans') }}</h3>
          <RouterLink to="/trading?view=plans" class="link-btn">{{ t('View all') }}</RouterLink>
        </div>
        <div v-if="recentPlans.length" class="mini-list">
          <div v-for="plan in recentPlans" :key="plan.plan_id" class="mini-row">
            <span class="mono">{{ plan.plan_id.slice(0, 12) }}…</span>
            <span>{{ accountName(plan) }}</span>
            <span class="badge gray">{{ t(plan.status) }}</span>
            <span class="sub">{{ when(plan.created_at) }}</span>
          </div>
        </div>
        <div v-else class="empty">{{ t('No plans yet.') }}</div>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <h3>{{ t('Recent activity') }}</h3>
        <RouterLink to="/trading?view=audit" class="link-btn">{{ t('View all') }}</RouterLink>
      </div>
      <div v-if="recentActivity.length" class="mini-list">
        <div v-for="item in recentActivity" :key="item.id" class="activity-row">
          <span class="badge gray">{{ t(item.action) }}</span>
          <span class="mono">{{ item.symbol || '—' }}</span>
          <span class="sub">{{ item.instance_id || item.account_id || '—' }}</span>
          <span class="sub">{{ when(item.created_at) }}</span>
        </div>
      </div>
      <div v-else class="empty">{{ t('Nothing recorded yet.') }}</div>
    </div>

    <div class="card">
      <div class="card-head">
        <h3>{{ t('Running instances') }}</h3>
        <RouterLink to="/trading?view=instances" class="link-btn">{{ t('All instances') }}</RouterLink>
      </div>
      <div class="table-scroll">
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Instance') }}</th>
              <th>{{ t('Strategy') }}</th>
              <th>{{ t('Account') }}</th>
              <th>{{ t('Status') }}</th>
              <th>{{ t('Next run') }}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="inst in fleetInstances" :key="inst.instance_id">
              <td>
                <button class="link-btn mono" @click="props.openInstance(inst)">{{ inst.name }}</button>
                <span class="sub"> · v{{ inst.source_version }}</span>
              </td>
              <td>{{ strategyName(inst) }}</td>
              <td>
                <button v-if="inst.account_id && inst.account_name" class="link-btn" @click="props.openAccount(inst.account_id)">
                  {{ accountName(inst) }}
                </button>
                <span v-else class="badge amber">{{ t('Account missing') }}</span>
              </td>
              <td><span class="badge" :class="statusClass(inst.status)">{{ t(inst.status) }}</span></td>
              <td class="mono">{{ when(inst.next_run_at) }}</td>
              <td class="row-actions">
                <button v-if="inst.status !== 'running'" class="btn btn-xs" @click="props.setInstanceStatus(inst.instance_id, 'start')">{{ t('Start') }}</button>
                <button v-else class="btn btn-xs" @click="props.setInstanceStatus(inst.instance_id, 'pause')">{{ t('Pause') }}</button>
                <button v-if="inst.status === 'running' && inst.account_id && inst.account_name" class="btn btn-xs" @click="props.planInstance(inst.instance_id)">{{ t('Plan now') }}</button>
              </td>
            </tr>
            <tr v-if="!fleetInstances.length"><td colspan="6" class="empty">{{ t('No strategy instances yet.') }}</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.portfolio-card { margin-bottom: 10px; }
.portfolio-stats { display: flex; gap: 26px; flex-wrap: wrap; padding: 8px 0 10px; border-bottom: 1px solid var(--border); }
.portfolio-stats > div { display: flex; flex-direction: column; gap: 2px; }
.alloc { display: flex; flex-direction: column; gap: 5px; margin-top: 8px; }
.alloc-row { display: flex; align-items: center; gap: 8px; }
.alloc-name { width: 150px; text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.alloc-bar { flex: 1; height: 7px; border-radius: 4px; background: var(--bg); overflow: hidden; }
.alloc-bar > div { height: 100%; border-radius: 4px; }
.alloc-pct { width: 52px; text-align: right; font-size: 10px; color: var(--text2); }
.alloc-val { width: 90px; text-align: right; font-size: 10px; }
.operations { display: flex; flex-direction: column; gap: 12px; container-type: inline-size; }
.ops-toolbar { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.ops-title { margin: 0; font-size: 16px; }
.kpi-grid { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 10px; }
.ops-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; }
.card-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; }
.card-head h3 { margin: 0; font-size: 13px; }
.exception-list { display: flex; flex-direction: column; }
.exception-row { display: flex; align-items: center; gap: 8px; padding: 8px 4px; border-bottom: 1px solid var(--border); color: var(--text); text-decoration: none; }
.exception-row:last-child { border-bottom: none; }
.exception-title { flex: 1; font-size: 12px; }
.exception-arrow { color: var(--text2); }
.mini-list { display: flex; flex-direction: column; gap: 6px; }
.activity-row { display: grid; grid-template-columns: auto 1fr 1fr auto; gap: 8px; align-items: center; font-size: 11px; padding: 4px 0; border-bottom: 1px solid var(--border); }
.activity-row:last-child { border-bottom: none; }
.mini-row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto auto; gap: 8px; align-items: center; font-size: 12px; }
.mini-row > * { min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.link-btn { border: none; background: transparent; color: var(--primary); cursor: pointer; padding: 0; font-size: 12px; }
@container (max-width: 760px) {
  .kpi-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@media (max-width: 1000px) { .ops-grid { grid-template-columns: 1fr; } }
</style>
