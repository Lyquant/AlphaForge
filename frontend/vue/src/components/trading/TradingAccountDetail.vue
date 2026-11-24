<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { t } from '../../i18n'
import AsyncState from '../AsyncState.vue'

const props = defineProps<{
  snapshot: any
  accounts: any[]
  loading: boolean
  detailLoading: boolean
  detailError: string
  loadError: string
  busy: boolean
  accountActive: boolean
  pausedHint: string
  tabs: readonly { key: string; label: string }[]
  equity: any[]
  reservations: any[]
  tabErrors: Record<string, string>
  marketLabel: (market: string) => string
  currencyLabel: (market: string) => string
  brokerName: (id: string) => string
  instanceName: (id: string) => string
  strategyName: (id: string) => string
  priceSourceLabel: (source: string) => string
  formatTime: (value: any) => string
  money: (value: number | null | undefined) => string
  pct: (value: number | null | undefined) => string
  runStep: () => void
  matchOrders: () => void
  startEdit: () => void
  setStatus: (status: string) => void
  removeAccount: () => void
  adjustCash: (sign: 1 | -1) => void
  downloadStatement: () => void
  addReservation: () => void
  removeReservation: (id: string) => void
  retryExtras: () => void
  retryDetail: () => void
}>()

const emit = defineEmits<{ 'new-account': [] }>()
const tab = defineModel<string>('tab', { required: true })
const cashAmount = defineModel<number>('cashAmount', { required: true })
const cashNote = defineModel<string>('cashNote', { required: true })
const reservationForm = defineModel<any>('reservationForm', { required: true })

const chartEl = ref<HTMLElement | null>(null)
let chart: echarts.ECharts | null = null
const equityView = ref<any[]>([])

watch(
  () => props.equity,
  value => { equityView.value = value || [] },
  { immediate: true, deep: true }
)

async function renderEquity() {
  await nextTick()
  if (!chartEl.value || !props.equity.length) return
  if (!chart || chart.getDom() !== chartEl.value) {
    chart?.dispose()
    chart = echarts.init(chartEl.value)
  }
  const points = props.equity
  chart.setOption({
    grid: { left: 60, right: 20, top: 20, bottom: 30 },
    tooltip: { trigger: 'axis' },
    xAxis: {
      type: 'category',
      data: points.map(point => String(point.trade_date).slice(0, 10)),
      axisLabel: { fontSize: 10 },
    },
    yAxis: { type: 'value', scale: true, axisLabel: { fontSize: 10 } },
    series: [{
      name: t('Equity'),
      type: 'line',
      showSymbol: points.length <= 3,
      symbolSize: 6,
      smooth: true,
      data: points.map(point => Number(point.equity)),
      lineStyle: { color: '#3b82f6', width: 1.6 },
      areaStyle: { color: 'rgba(59,130,246,0.08)' },
    }],
  })
  chart.resize()
}

watch(tab, value => { if (value === 'equity') void renderEquity() })
watch(() => props.equity, () => { if (tab.value === 'equity') void renderEquity() }, { deep: true })
onMounted(() => { if (tab.value === 'equity') void renderEquity() })
onUnmounted(() => { chart?.dispose(); chart = null })
</script>

<template>
<div class="trading-layout">
      <div class="card account-detail">
        <template v-if="snapshot">
          <div class="detail-head">
            <div>
              <h3>{{ snapshot.account.name }}</h3>
              <span class="sub">
                {{ t(snapshot.account.mode) }} · {{ t(snapshot.account.status) }} ·
                {{ marketLabel(snapshot.account.market) }}
                <template v-if="currencyLabel(snapshot.account.market)">({{ currencyLabel(snapshot.account.market) }})</template>
                · {{ t('broker') }} {{ brokerName(snapshot.account.broker_id) }}
              </span>
              <span class="sub identity-line">
                {{ t('instance') }} {{ instanceName(snapshot.account.instance_id) }} ·
                {{ t('strategy') }} {{ strategyName(snapshot.account.strategy_id) }}
              </span>
            </div>
            <div class="row-actions">
              <button class="btn btn-primary btn-sm" :disabled="busy || !accountActive" :title="accountActive ? t('Manual override: fills at the latest realtime quote when a feed is enabled, otherwise at the latest close. The scheduled runtime submits orders that fill at the next open, like the backtest.') : pausedHint" @click="runStep">
                {{ busy ? t('Running…') : t('Rebalance at close') }}
              </button>
              <button class="btn btn-sm" :disabled="busy || !accountActive" :title="accountActive ? '' : pausedHint" @click="matchOrders">{{ t('Match pending') }}</button>
              <button class="btn btn-sm" :disabled="busy" @click="startEdit">{{ t('Edit') }}</button>
              <button
                class="btn btn-sm"
                @click="setStatus(snapshot.account.status === 'active' ? 'paused' : 'active')"
              >{{ snapshot.account.status === 'active' ? t('Pause') : t('Resume') }}</button>
              <button class="btn btn-sm btn-danger" @click="removeAccount">{{ t('Delete') }}</button>
            </div>
          </div>

          <div v-if="!accountActive" class="notice warn">{{ pausedHint }}</div>
          <div class="sub execution-hint">
            {{ t('The scheduled paper runtime plans on rebalance dates and fills at the next open, like the backtest. The manual actions above are for catch-up and debugging.') }}
          </div>

          <div class="stat-row stat-strip">
            <div><span class="stat-label">{{ t('Equity') }}</span><span class="stat-value-sm">{{ money(snapshot.equity) }}</span></div>
            <div><span class="stat-label">{{ t('Cash') }}</span><span class="stat-value-sm">{{ money(snapshot.account.cash) }}</span></div>
            <div><span class="stat-label">{{ t('Market value') }}</span><span class="stat-value-sm">{{ money(snapshot.market_value) }}</span></div>
            <div><span class="stat-label">{{ t('Positions') }}</span><span class="stat-value-sm">{{ snapshot.positions.length }} / {{ snapshot.account.max_positions }}</span></div>
            <div><span class="stat-label">{{ t('Price source') }}</span><span class="stat-value-sm">{{ priceSourceLabel(snapshot.price_source) }}</span></div>
            <div><span class="stat-label">{{ t('As of') }}</span><span class="stat-value-sm mono">{{ formatTime(snapshot.as_of || snapshot.trade_date) }}</span></div>
            <div><span class="stat-label">{{ t('Realized P&L') }}</span><span class="stat-value-sm" :class="(snapshot.realized_pnl || 0) >= 0 ? 'pos' : 'neg'">{{ money(snapshot.realized_pnl) }}</span></div>
            <div><span class="stat-label">{{ t('Unrealized P&L') }}</span><span class="stat-value-sm" :class="(snapshot.unrealized_pnl || 0) >= 0 ? 'pos' : 'neg'">{{ money(snapshot.unrealized_pnl) }}</span></div>
            <div><span class="stat-label">{{ t('Total return') }}</span><span class="stat-value-sm" :class="(snapshot.return_pct || 0) >= 0 ? 'pos' : 'neg'">{{ pct(snapshot.return_pct) }}</span></div>
          </div>

          <div class="row-actions" style="margin:6px 0 10px">
            <span class="sub">{{ t('Amount') }}</span>
            <input v-model.number="cashAmount" class="param-input" style="max-width:120px" type="number" min="0" :placeholder="t('cash amount')" />
            <input v-model="cashNote" class="param-input" style="max-width:180px" :placeholder="t('note (optional)')" />
            <button class="btn btn-xs" :disabled="busy || !cashAmount" @click="adjustCash(1)">{{ t('Deposit') }}</button>
            <button class="btn btn-xs" :disabled="busy || !cashAmount" @click="adjustCash(-1)">{{ t('Withdraw') }}</button>
            <button class="btn btn-xs" @click="downloadStatement">{{ t('Export statement') }}</button>
          </div>

          <div class="tab-bar">
            <button
              v-for="item in tabs"
              :key="item.key"
              class="tab-btn"
              :class="{ active: tab === item.key }"
              @click="tab = item.key"
            >{{ t(item.label) }}</button>
          </div>

          <template v-if="tab === 'positions'">
          <h3 style="margin-top:14px">{{ t('Positions') }}</h3>
          <div class="table-scroll">
          <table class="af">
            <thead><tr><th>{{ t('Instrument') }}</th><th class="num">{{ t('Shares') }}</th><th class="num">{{ t('Avg cost') }}</th><th class="num">{{ t('Price') }}</th><th class="num">{{ t('Value') }}</th><th class="num">{{ t('P&L') }}</th></tr></thead>
            <tbody>
              <tr v-for="p in snapshot.positions" :key="`${p.market}:${p.symbol}`">
                <td class="mono">{{ p.symbol }}</td>
                <td class="num">{{ p.shares }}</td>
                <td class="num">{{ p.avg_cost?.toFixed(2) }}</td>
                <td class="num">{{ p.price ? p.price.toFixed(2) : '—' }}</td>
                <td class="num">{{ money(p.market_value) }}</td>
                <td class="num" :class="p.unrealized_pnl >= 0 ? 'pos' : 'neg'">{{ money(p.unrealized_pnl) }}</td>
              </tr>
              <tr v-if="!snapshot.positions.length">
                <td colspan="6" class="empty">{{ t('No positions. Run a rebalance to open them.') }}</td>
              </tr>
            </tbody>
          </table>
          </div>
          </template>

          <template v-else-if="tab === 'equity'">
          <AsyncState v-if="tabErrors.equity" :error="tabErrors.equity" :retry="retryExtras" />
          <template v-else>
          <h3 style="margin-top:14px">{{ t('Equity snapshots') }}</h3>
          <div ref="chartEl" class="equity-chart"></div>
          <div class="table-scroll">
          <table class="af">
            <thead><tr><th>{{ t('Date') }}</th><th class="num">{{ t('Equity') }}</th><th class="num">{{ t('Cash') }}</th><th class="num">{{ t('Market value') }}</th></tr></thead>
            <tbody>
              <tr v-for="point in equityView" :key="point.trade_date">
                <td class="mono">{{ point.trade_date }}</td>
                <td class="num">{{ money(point.equity) }}</td>
                <td class="num">{{ money(point.cash) }}</td>
                <td class="num">{{ money(point.market_value) }}</td>
              </tr>
              <tr v-if="!equityView.length"><td colspan="4" class="empty">{{ t('No snapshots yet.') }}</td></tr>
            </tbody>
          </table>
          </div>
          </template>
          </template>

          <template v-else-if="tab === 'reservations'">
          <AsyncState v-if="tabErrors.reservations" :error="tabErrors.reservations" :retry="retryExtras" />
          <template v-else>
          <h3 style="margin-top:14px">{{ t('Manual reservations') }}</h3>
          <div class="row-actions" style="margin-bottom:8px">
            <input v-model="reservationForm.symbol" class="param-input mono" style="max-width:140px" placeholder="600000.SH" />
            <input v-model.number="reservationForm.quantity" class="param-input" style="max-width:110px" type="number" min="0" :placeholder="t('shares')" />
            <button class="btn btn-sm" :disabled="busy" @click="addReservation">{{ t('Reserve') }}</button>
          </div>
          <div class="table-scroll">
          <table class="af">
            <thead><tr><th>{{ t('Symbol') }}</th><th class="num">{{ t('Reserved') }}</th><th>{{ t('Note') }}</th><th></th></tr></thead>
            <tbody>
              <tr v-for="item in reservations" :key="item.reservation_id">
                <td class="mono">{{ item.symbol }}</td>
                <td class="num">{{ item.reserved_qty }}</td>
                <td>{{ item.note || '—' }}</td>
                <td><button class="btn btn-xs" :disabled="busy" @click="removeReservation(item.reservation_id)">{{ t('Remove') }}</button></td>
              </tr>
              <tr v-if="!reservations.length"><td colspan="4" class="empty">{{ t('No reservations.') }}</td></tr>
            </tbody>
          </table>
          </div>
          </template>
          </template>

        </template>
        <AsyncState v-else-if="detailError" :error="detailError" :retry="retryDetail" />
        <AsyncState v-else-if="detailLoading" loading />
        <div v-else-if="!loading && !loadError" class="placeholder">
          <template v-if="!accounts.length">
            <p>{{ t('No accounts yet. Create a paper account to start.') }}</p>
            <button class="btn btn-primary btn-sm" @click="emit('new-account')">{{ t('New account') }}</button>
          </template>
          <p v-else>{{ t('Select an account, or create one.') }}</p>
        </div>
      </div>
    </div>
</template>

<style scoped>
.trading-layout { margin-bottom: 12px; }
.account-detail { padding: 14px; }
.identity-line { display: block; margin-top: 2px; }
.stat-strip { gap: 22px; padding: 10px 0; border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); flex-wrap: wrap; }
.stat-strip .stat-value-sm { font-size: 15px; font-family: var(--mono); }
.pos { color: var(--green); }
.neg { color: var(--red); }
.notice { padding: 8px 10px; border-radius: 6px; font-size: 12px; margin: 8px 0; }
.notice.warn { background: #fffbeb; color: #92400e; border: 1px solid #fde68a; }
.equity-chart { height: 280px; width: 100%; margin: 8px 0 12px; }
@media (max-width: 720px) {
  .detail-head { flex-wrap: wrap; gap: 8px; }
  .row-actions { flex-wrap: wrap; }
}
</style>
