<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from '../../i18n'
import { statusTone } from '../../utils/status'
import AsyncState from '../AsyncState.vue'

const props = defineProps<{
  plans: any[]
  portfolioPlans: any[]
  accounts: any[]
  accountName: string
  mode: 'paper' | 'live'
  busy: boolean
  accountActive: boolean
  pausedHint: string
  tabError: string
  expandedPlan: string
  planDetails: Record<string, { loading?: boolean; error?: string; rows?: any[] }>
  createPlan: () => void
  planProgress: (plan: any) => string
  togglePlan: (plan: any) => void
  approvePlan: (id: string) => void
  executePlan: (plan: any) => void
  cancelPlan: (id: string) => void
  planRows: (plan: any) => any[]
  createPortfolioPlan: () => void
  portfolioAction: (id: string, action: 'approve' | 'execute' | 'cancel') => void
  retry: () => void
}>()

const planAccount = ref('')
const visiblePlans = computed(() =>
  planAccount.value ? props.plans.filter((plan: any) => plan.account_id === planAccount.value) : props.plans,
)

function accountLabel(id: string) {
  return props.accounts.find((account: any) => account.account_id === id)?.name || id || '—'
}

const planMode = defineModel<string>('planMode', { required: true })
const portfolioName = defineModel<string>('portfolioName', { required: true })
const portfolioMode = defineModel<string>('portfolioMode', { required: true })
const portfolioAccounts = defineModel<string[]>('portfolioAccounts', { required: true })
</script>

<template>
          <div class="card plans-page">
          <AsyncState v-if="tabError" :error="tabError" :retry="retry" />
          <template v-else>
          <div class="detail-head">
            <div>
              <h3>{{ t('Rebalance plans') }}</h3>
              <span class="sub">{{ accountName || t('All accounts') }}</span>
            </div>
            <div class="row-actions">
              <select v-model="planAccount" class="select-sm">
                <option value="">{{ t('All accounts') }}</option>
                <option v-for="a in accounts" :key="a.account_id" :value="a.account_id">{{ a.name }}</option>
              </select>
              <template v-if="mode === 'paper'">
              <select v-model="planMode" class="select-sm">
                <option value="notify_only">{{ t('notify only') }}</option>
                <option value="paper">{{ t('paper execute') }}</option>
                <option value="paper_pending">{{ t('paper pending') }}</option>
              </select>
              <button v-if="accountActive" class="btn btn-sm" :disabled="busy" @click="createPlan">{{ t('Create plan') }}</button>
              </template>
            </div>
          </div>
          <div class="table-scroll">
          <table class="af table-actions">
            <thead><tr><th>{{ t('Plan') }}</th><th>{{ t('Account') }}</th><th>{{ t('Instance') }}</th><th>{{ t('Status') }}</th><th>{{ t('Mode') }}</th><th>{{ t('Date') }}</th><th class="num">{{ t('Orders') }}</th><th class="num">{{ t('Done') }}</th><th></th></tr></thead>
            <tbody>
              <template v-for="plan in visiblePlans" :key="plan.plan_id">
                <tr>
                  <td class="mono">{{ plan.plan_id }}</td>
                  <td>{{ accountLabel(plan.account_id) }}</td>
                  <td class="mono">{{ plan.instance_id || '—' }}</td>
                  <td><span class="badge" :class="statusTone(plan.status, 'plan')">{{ t(plan.status) }}</span></td>
                  <td>{{ t(plan.execution_mode) }}</td>
                  <td class="mono">{{ plan.trade_date }}</td>
                  <td class="num">{{ plan.order_count ?? (plan.orders || []).length }}</td>
                  <td class="num">
                    {{ planProgress(plan) }}
                    <span v-if="plan.filled_count || plan.skipped_count" class="mini">
                      {{ t('{filled} filled · {skipped} skipped', { filled: plan.filled_count ?? 0, skipped: plan.skipped_count ?? 0 }) }}
                    </span>
                  </td>
                  <td class="row-actions">
                    <button class="btn btn-xs" @click="togglePlan(plan)">{{ expandedPlan === plan.plan_id ? t('Hide') : t('Details') }}</button>
                    <button v-if="plan.status === 'planned'" class="btn btn-xs" :disabled="busy" @click="approvePlan(plan.plan_id)">{{ t('Approve') }}</button>
                    <button v-if="plan.status === 'approved'" class="btn btn-xs" :disabled="busy" @click="executePlan(plan)">{{ t('Execute') }}</button>
                    <button v-if="['planned','approved'].includes(plan.status)" class="btn btn-xs" :disabled="busy" @click="cancelPlan(plan.plan_id)">{{ t('Cancel') }}</button>
                  </td>
                </tr>
                <tr v-if="expandedPlan === plan.plan_id" class="plan-detail-row">
                  <td colspan="9">
                    <div class="sub plan-chain">{{ t('Account') }} {{ accountLabel(plan.account_id) }} · {{ t('Instance') }} {{ plan.instance_id || '—' }}</div>
                    <div v-if="planDetails[plan.plan_id]?.loading" class="sub">{{ t('Loading…') }}</div>
                    <div v-else-if="planDetails[plan.plan_id]?.error" class="async-inline error">
                      <span>{{ planDetails[plan.plan_id]?.error }}</span>
                    </div>
                    <table v-else class="af nested">
                      <thead><tr><th>{{ t('Symbol') }}</th><th>{{ t('Side') }}</th><th class="num">{{ t('Qty') }}</th><th class="num">{{ t('Ref price') }}</th><th>{{ t('Status') }}</th><th>{{ t('Detail') }}</th></tr></thead>
                      <tbody>
                        <tr v-for="row in planRows(plan)" :key="`${plan.plan_id}:${row.seq}`">
                          <td class="mono">{{ row.symbol }}</td>
                          <td>{{ t(row.side) }}</td>
                          <td class="num">{{ row.quantity }}</td>
                          <td class="num">{{ row.reference_price ? Number(row.reference_price).toFixed(2) : '—' }}</td>
                          <td><span class="badge" :class="statusTone(row.status, 'plan')">{{ t(row.status) }}</span></td>
                          <td class="mono detail-cell">{{ row.error || row.order_id || '—' }}</td>
                        </tr>
                        <tr v-if="!planRows(plan).length"><td colspan="6" class="empty">{{ t('No orders in this plan.') }}</td></tr>
                      </tbody>
                    </table>
                  </td>
                </tr>
              </template>
              <tr v-if="!plans.length"><td colspan="9" class="empty">{{ t('No plans yet.') }}</td></tr>
            </tbody>
          </table>
          </div>

          <h3 style="margin-top:14px">{{ t('Multi-account plans') }}</h3>
          <div class="row-actions" style="margin-bottom:8px; flex-wrap:wrap">
            <input v-model="portfolioName" class="param-input" style="max-width:200px" :placeholder="t('multi-account plan name')" />
            <select v-model="portfolioMode" class="select-sm">
              <option value="notify_only">{{ t('notify only') }}</option>
              <option value="paper">{{ t('paper execute') }}</option>
              <option value="paper_pending">{{ t('paper pending') }}</option>
            </select>
            <label v-for="a in accounts" :key="a.account_id" class="account-check">
              <input v-model="portfolioAccounts" type="checkbox" :value="a.account_id" />
              {{ a.name }}
            </label>
            <button class="btn btn-sm" :disabled="busy" @click="createPortfolioPlan">{{ t('Create multi-account plan') }}</button>
          </div>
          <div class="table-scroll">
          <table class="af table-actions">
            <thead><tr><th>{{ t('Name') }}</th><th>{{ t('Status') }}</th><th>{{ t('Mode') }}</th><th class="num">{{ t('Accounts') }}</th><th></th></tr></thead>
            <tbody>
              <tr v-for="p in portfolioPlans" :key="p.portfolio_plan_id">
                <td>{{ p.name }}</td>
                <td><span class="badge" :class="statusTone(p.status, 'plan')">{{ t(p.status) }}</span></td>
                <td>{{ t(p.execution_mode) }}</td>
                <td class="num">{{ p.leg_count ?? '—' }}</td>
                <td class="row-actions">
                  <button v-if="p.status === 'planned'" class="btn btn-xs" :disabled="busy" @click="portfolioAction(p.portfolio_plan_id, 'approve')">{{ t('Approve') }}</button>
                  <button v-if="p.status === 'approved'" class="btn btn-xs" :disabled="busy" @click="portfolioAction(p.portfolio_plan_id, 'execute')">{{ t('Execute') }}</button>
                  <button v-if="['planned','approved'].includes(p.status)" class="btn btn-xs" :disabled="busy" @click="portfolioAction(p.portfolio_plan_id, 'cancel')">{{ t('Cancel') }}</button>
                </td>
              </tr>
              <tr v-if="!portfolioPlans.length"><td colspan="5" class="empty">{{ t('No multi-account plans.') }}</td></tr>
            </tbody>
          </table>
          </div>
          </template>
        </div>
          
</template>

<style scoped>
.plans-page { padding: 14px; }
.plan-detail-row > td { background: var(--hover); padding: 8px 10px; }
.detail-cell { font-size: 10px; max-width: 28ch; overflow: hidden; text-overflow: ellipsis; }
.account-check { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; }
.plan-chain { margin-bottom: 4px; }
</style>
