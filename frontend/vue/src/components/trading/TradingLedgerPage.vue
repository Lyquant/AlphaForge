<script setup lang="ts">
import { t } from '../../i18n'
import { statusTone } from '../../utils/status'

const props = defineProps<{
  view: 'orders' | 'audit'
  accounts: any[]
  orders: any[]
  filteredOrders: any[]
  audit: any[]
  orderDetail: any
  accountName: string
  busy: boolean
  accountActive: boolean
  pausedHint: string
  submitOrder: () => void
  openOrderDetail: (id: string) => void
  cancelOrder: (id: string) => void
  orderReferencePrice: (order: any) => string
  waitingText: (order: any) => string
  formatDate: (value: string | null | undefined) => string
  formatTime: (value: string | number | null | undefined) => string
}>()

const emit = defineEmits<{ 'close-order': [] }>()
const ledgerAccount = defineModel<string>('ledgerAccount', { required: true })
const orderStatus = defineModel<string>('orderStatus', { required: true })
const manualOrder = defineModel<any>('manualOrder', { required: true })

function accountLabel(id: string) {
  return props.accounts.find(a => a.account_id === id)?.name || id || '—'
}

function filledShares(order: any) {
  const filled = Number(order?.filled_quantity || 0)
  if (filled > 0) return filled
  return order?.status === 'filled' ? Number(order?.shares || 0) : 0
}

function fillPrice(order: any) {
  return order?.avg_fill_price ?? order?.filled_price ?? null
}

function isLegacyFill(order: any) {
  return order?.status === 'filled' && !(order?.filled_quantity > 0)
}

function actionLabel(action: string) {
  const label = t(action || '')
  return label === action ? String(action || '—').replace(/_/g, ' ') : label
}

function auditDetail(detail: any) {
  if (!detail || typeof detail !== 'object') return '—'
  const parts = Object.entries(detail)
    .filter(([, value]) => value !== null && value !== undefined && value !== '')
    .map(([key, value]) => `${key}: ${typeof value === 'object' ? JSON.stringify(value) : String(value)}`)
  return parts.length ? parts.join(' · ') : '—'
}
</script>

<template>
    <div v-if="view === 'orders' || view === 'audit'" class="ledger-page">
      <div v-if="view === 'orders'" id="section-orders" class="card">
        <div class="detail-head">
          <div>
            <h3>{{ t('Orders') }}</h3>
            <span class="sub">{{ accountName || t('No account selected for manual orders') }}</span>
          </div>
          <div class="row-actions">
            <select v-model="ledgerAccount" class="select-sm">
              <option value="">{{ t('All accounts') }}</option>
              <option v-for="a in accounts" :key="a.account_id" :value="a.account_id">{{ a.name }}</option>
            </select>
            <select v-model="orderStatus" class="select-sm">
              <option value="">{{ t('All statuses') }}</option>
              <option v-for="status in ['pending','partial','filled','cancelled','skipped']" :key="status" :value="status">{{ t(status) }}</option>
            </select>
          </div>
        </div>
        <div class="row-actions" style="margin-bottom:8px; flex-wrap:wrap">
          <input v-model="manualOrder.symbol" class="param-input mono" style="max-width:130px" placeholder="600000.SH" />
          <select v-model="manualOrder.side" class="select-sm">
            <option value="buy">{{ t('buy') }}</option>
            <option value="sell">{{ t('sell') }}</option>
          </select>
          <input v-model.number="manualOrder.shares" class="param-input" style="max-width:100px" type="number" min="1" />
          <select v-model="manualOrder.order_type" class="select-sm">
            <option value="market">{{ t('market') }}</option>
            <option value="limit">{{ t('limit') }}</option>
            <option value="stop">{{ t('stop') }}</option>
            <option value="stop_limit">{{ t('stop limit') }}</option>
          </select>
          <input v-if="['stop','stop_limit'].includes(manualOrder.order_type)" v-model.number="manualOrder.stop_price" class="param-input" style="max-width:100px" type="number" step="0.01" :placeholder="t('stop price')" />
          <input v-if="['limit','stop_limit'].includes(manualOrder.order_type)" v-model.number="manualOrder.limit_price" class="param-input" style="max-width:100px" type="number" step="0.01" :placeholder="t('limit')" />
          <button class="btn btn-sm" :disabled="busy || !accountActive" :title="accountActive ? '' : pausedHint" @click="submitOrder">{{ t('Submit pending') }}</button>
        </div>
        <div class="table-scroll">
        <table class="af table-actions">
          <thead><tr><th>{{ t('Date') }}</th><th>{{ t('Account') }}</th><th>{{ t('Instance') }}</th><th>{{ t('Instrument') }}</th><th>{{ t('Side') }}</th><th class="num">{{ t('Shares') }}</th><th class="num">{{ t('Filled') }}</th><th class="num">{{ t('Price') }}</th><th class="num">{{ t('Fees') }}</th><th>{{ t('Status') }}</th><th>{{ t('Waiting') }}</th><th></th></tr></thead>
          <tbody>
            <tr v-for="o in filteredOrders" :key="o.order_id" class="order-row" @click="openOrderDetail(o.order_id)">
              <td class="mono">{{ formatDate(o.trade_date) }}</td>
              <td>{{ accountLabel(o.account_id) }}</td>
              <td class="mono">{{ o.instance_id || '—' }}</td>
              <td class="mono">{{ o.symbol }}</td>
              <td><span class="badge" :class="o.side === 'buy' ? 'green' : 'red'">{{ t(o.side) }}</span></td>
              <td class="num">{{ o.shares }}</td>
              <td class="num">{{ filledShares(o) || '—' }}</td>
              <td class="num">
                <template v-if="['pending','partial'].includes(o.status)">
                  {{ orderReferencePrice(o) }}
                  <span v-if="o.limit_price !== null && o.limit_price !== undefined" class="mini">{{ t('limit') }}</span>
                </template>
                <template v-else>{{ fillPrice(o)?.toFixed?.(2) ?? '—' }}</template>
              </td>
              <td class="num">{{ o.cost?.toFixed(2) ?? '—' }}</td>
              <td><span class="badge" :class="statusTone(o.status, 'order')">{{ t(o.status) }}</span></td>
              <td class="wait-cell">
                <template v-if="['pending','partial'].includes(o.status)">
                  <span>{{ waitingText(o) }}</span>
                  <span v-if="o.waiting?.expires_on" class="mini">{{ t('expires {date}', { date: o.waiting.expires_on }) }}</span>
                </template>
                <span v-else>—</span>
              </td>
              <td><button v-if="['pending','partial'].includes(o.status)" class="btn btn-xs" :disabled="busy" @click.stop="cancelOrder(o.order_id)">{{ t('Cancel') }}</button></td>
            </tr>
            <tr v-if="!filteredOrders.length">
              <td colspan="12" class="empty">{{ t('No orders match this filter.') }}</td>
            </tr>
          </tbody>
        </table>
        </div>

        <div v-if="orderDetail" class="order-detail">
          <div class="detail-head">
            <div>
              <h3>{{ t('Order') }} {{ orderDetail.order.order_id }}</h3>
              <span class="sub">{{ orderDetail.order.symbol }} · {{ t(orderDetail.order.side) }} · {{ t(orderDetail.order.status) }}</span>
            </div>
            <button class="btn btn-xs" @click="emit('close-order')">{{ t('Close') }}</button>
          </div>
          <dl class="spec-grid">
            <div><dt>{{ t('Type') }}</dt><dd>{{ t(orderDetail.order.order_type) }}</dd></div>
            <div><dt>{{ t('Shares') }}</dt><dd>{{ orderDetail.order.shares }}</dd></div>
            <div><dt>{{ t('Filled') }}</dt><dd>{{ filledShares(orderDetail.order) }}</dd></div>
            <div><dt>{{ t('Avg price') }}</dt><dd>{{ fillPrice(orderDetail.order)?.toFixed?.(2) ?? '—' }}</dd></div>
            <div><dt>{{ t('Limit') }}</dt><dd>{{ orderDetail.order.limit_price ?? '—' }}</dd></div>
            <div><dt>{{ t('Fees') }}</dt><dd>{{ orderDetail.order.cost?.toFixed?.(2) ?? '—' }}</dd></div>
            <div><dt>{{ t('Ref price') }}</dt><dd>{{ orderDetail.order.price?.toFixed?.(2) ?? '—' }}</dd></div>
            <div><dt>{{ t('Intent') }}</dt><dd class="mono">{{ orderDetail.intent?.intent_id || '—' }}</dd></div>
            <div><dt>{{ t('Source') }}</dt><dd>{{ orderDetail.intent?.source ? t(orderDetail.intent.source) : '—' }}</dd></div>
            <div><dt>{{ t('Reason') }}</dt><dd>{{ t(orderDetail.intent?.reason || orderDetail.order.reason || '—') }}</dd></div>
            <div v-if="orderDetail.order.waiting"><dt>{{ t('Waiting') }}</dt><dd>{{ waitingText(orderDetail.order) }}</dd></div>
            <div v-if="orderDetail.order.waiting?.expires_on"><dt>{{ t('Expires') }}</dt><dd>{{ orderDetail.order.waiting.expires_on }}</dd></div>
          </dl>
          <div class="table-scroll">
          <table class="af">
            <thead><tr><th>{{ t('Fill') }}</th><th class="num">{{ t('Qty') }}</th><th class="num">{{ t('Price') }}</th><th class="num">{{ t('Fee') }}</th><th>{{ t('Time') }}</th></tr></thead>
            <tbody>
              <tr v-for="fill in orderDetail.fills" :key="fill.fill_id">
                <td class="mono">{{ fill.fill_id }}</td>
                <td class="num">{{ fill.quantity }}</td>
                <td class="num">{{ fill.price?.toFixed?.(2) }}</td>
                <td class="num">{{ fill.fee?.toFixed?.(2) }}</td>
                <td class="mono">{{ formatTime(fill.filled_at) }}</td>
              </tr>
              <tr v-if="!orderDetail.fills.length"><td colspan="5" class="empty">{{ isLegacyFill(orderDetail.order) ? t('Legacy filled order: no individual fill rows; the order records {qty} shares at {price}.', { qty: filledShares(orderDetail.order), price: fillPrice(orderDetail.order)?.toFixed?.(2) ?? '—' }) : t('No fills yet.') }}</td></tr>
            </tbody>
          </table>
          </div>
        </div>
      </div>

      <div v-if="view === 'audit'" class="card">
        <div class="detail-head">
          <h3>{{ t('Activity') }}</h3>
          <select v-model="ledgerAccount" class="select-sm">
            <option value="">{{ t('All accounts') }}</option>
            <option v-for="a in accounts" :key="a.account_id" :value="a.account_id">{{ a.name }}</option>
          </select>
        </div>
        <div class="table-scroll">
        <table class="af">
          <thead><tr><th>{{ t('Time') }}</th><th>{{ t('Account') }}</th><th>{{ t('Instance') }}</th><th>{{ t('Action') }}</th><th>{{ t('Instrument') }}</th><th>{{ t('Detail') }}</th></tr></thead>
          <tbody>
            <tr v-for="a in audit" :key="a.id">
              <td class="mono">{{ formatTime(a.created_at) }}</td>
              <td>{{ accountLabel(a.account_id) }}</td>
              <td class="mono">{{ a.instance_id || '—' }}</td>
              <td>{{ actionLabel(a.action) }}</td>
              <td class="mono">{{ a.symbol || '—' }}</td>
              <td class="detail-cell" :title="JSON.stringify(a.detail)">{{ auditDetail(a.detail) }}</td>
            </tr>
            <tr v-if="!audit.length">
              <td colspan="6" class="empty">{{ t('Nothing recorded yet.') }}</td>
            </tr>
          </tbody>
        </table>
        </div>
      </div>
    </div>

</template>

<style scoped>
.ledger-page { display: flex; flex-direction: column; gap: 12px; }
.order-row { cursor: pointer; }
.order-row:hover { background: var(--hover); }
.order-detail { margin-top: 12px; border-top: 1px solid var(--border); padding-top: 10px; }
.wait-cell { font-size: 10px; max-width: 220px; white-space: normal; color: var(--text2); }
.mini { font-size: 9px; color: var(--text2); display: block; }
.detail-cell { font-size: 10px; max-width: 28ch; overflow: hidden; text-overflow: ellipsis; }
.spec-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 8px 16px; margin: 10px 0; }
.spec-grid dt { font-size: 10px; color: var(--text2); }
.spec-grid dd { margin: 2px 0 0; font-size: 12px; }
</style>
