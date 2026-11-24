<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watchEffect } from 'vue'
import { brokersApi } from '../services/brokers'
import type { BrokerRow } from '../services/brokers'
import { strategiesApi, strategyScriptsApi, tradingApi } from '../services/strategies'
import type { StrategyRow, TradeAccount } from '../services/strategies'
import type { ScriptRow } from '../services/indicators'
import { useMarketsStore } from '../stores/markets'
import { useSidebarStore } from '../stores/sidebar'
import { useToast } from '../stores/toast'

const { addToast } = useToast()
const sidebar = useSidebarStore()
const marketsStore = useMarketsStore()
const OWNER = 'trading'

const accounts = ref<TradeAccount[]>([])
const strategies = ref<StrategyRow[]>([])
const pythonStrategies = ref<ScriptRow[]>([])
const brokers = ref<BrokerRow[]>([])
const selectedId = ref('')
const snapshot = ref<any>(null)
const orders = ref<any[]>([])
const audit = ref<any[]>([])
const loading = ref(false)
const busy = ref(false)
const showForm = ref(false)

const form = ref({
  name: '',
  market: 'cn_a',
  initial_cash: 1_000_000,
  strategy_id: '',
  broker_id: '',
  max_order_value: 100_000,
  max_positions: 20,
})

const selected = computed(() => accounts.value.find(a => a.account_id === selectedId.value) || null)

async function load() {
  loading.value = true
  try {
    const [a, s, b, p] = await Promise.all([
      tradingApi.accounts() as unknown as Promise<{ accounts: TradeAccount[] }>,
      strategiesApi.list() as unknown as Promise<{ strategies: StrategyRow[] }>,
      brokersApi.list() as unknown as Promise<{ brokers: BrokerRow[] }>,
      strategyScriptsApi.list() as unknown as Promise<{ scripts: ScriptRow[] }>,
    ])
    accounts.value = a.accounts || []
    strategies.value = s.strategies || []
    pythonStrategies.value = (p.scripts || []).filter(row => row.status === 'active')
    brokers.value = (b.brokers || []).filter(row => row.status === 'active')
    if (!selectedId.value && accounts.value.length) selectedId.value = accounts.value[0].account_id
    if (selectedId.value) await openAccount(selectedId.value)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Failed to load accounts', 'error')
  } finally {
    loading.value = false
  }
}

async function openAccount(accountId: string) {
  selectedId.value = accountId
  try {
    const [snap, ord, aud] = await Promise.all([
      tradingApi.account(accountId) as unknown as Promise<any>,
      tradingApi.orders(accountId, 100) as unknown as Promise<{ orders: any[] }>,
      tradingApi.audit(accountId, 50) as unknown as Promise<{ audit: any[] }>,
    ])
    snapshot.value = snap
    orders.value = ord.orders || []
    audit.value = aud.audit || []
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not load the account', 'error')
  }
}

async function createAccount() {
  if (!form.value.name.trim()) {
    addToast('Give the account a name', 'error')
    return
  }
  busy.value = true
  try {
    const res: any = await tradingApi.createAccount(form.value)
    addToast('Account created', 'success')
    showForm.value = false
    selectedId.value = res.account.account_id
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not create the account', 'error')
  } finally {
    busy.value = false
  }
}

async function runStep() {
  if (!selectedId.value) return
  busy.value = true
  try {
    const res: any = await tradingApi.run(selectedId.value)
    addToast(`Rebalanced: ${res.orders.length} orders`, 'success')
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'The trading step failed', 'error')
  } finally {
    busy.value = false
  }
}

async function setStatus(status: string) {
  if (!selectedId.value) return
  try {
    await tradingApi.updateAccount(selectedId.value, { status })
    addToast(`Account ${status}`, 'success')
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not update the account', 'error')
  }
}

async function removeAccount() {
  if (!selectedId.value) return
  if (!window.confirm('Delete this account and its history?')) return
  try {
    await tradingApi.removeAccount(selectedId.value)
    addToast('Account deleted', 'success')
    selectedId.value = ''
    snapshot.value = null
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not delete the account', 'error')
  }
}

function brokerName(id: string) {
  if (!id) return '—'
  return brokers.value.find(b => b.broker_id === id)?.name || id
}

function strategyName(id: string) {
  if (!id) return '—'
  if (id.startsWith('python:')) {
    const key = id.slice('python:'.length)
    return pythonStrategies.value.find(s => s.script_key === key)?.name || key
  }
  return strategies.value.find(s => s.strategy_id === id)?.strategy_name || id
}

function money(value: number | undefined) {
  return value === undefined || value === null ? '—' : Math.round(value).toLocaleString()
}

watchEffect(() => {
  sidebar.publish({
    owner: OWNER,
    title: 'Accounts',
    active: selectedId.value,
    onSelect: (key: string) => { void openAccount(key) },
    items: accounts.value.map(account => ({
      key: account.account_id,
      label: account.name,
      hint: account.status === 'active' ? account.mode : account.status,
    })),
  })
})

onMounted(async () => {
  await marketsStore.load()
  await load()
})
onUnmounted(() => sidebar.clear(OWNER))
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Trading</h2>
        <span class="sub">Paper execution against the latest bar · per-order caps, position limits, audit trail</span>
      </div>
      <div class="header-actions">
        <span class="badge amber">paper mode only</span>
        <button class="btn btn-primary btn-sm" @click="showForm = !showForm">New account</button>
      </div>
    </div>

    <div v-if="showForm" class="card form-bar">
      <div class="run-fields">
        <div class="field">
          <label>Name</label>
          <input v-model="form.name" class="param-input" placeholder="csi300 momentum" />
        </div>
        <div class="field">
          <label>Strategy</label>
          <select v-model="form.strategy_id" class="select-sm wide">
            <option value="">— none —</option>
            <option v-for="s in strategies" :key="s.strategy_id" :value="s.strategy_id">
              {{ s.strategy_name }}
            </option>
            <optgroup v-if="pythonStrategies.length" label="Python strategies">
              <option
                v-for="s in pythonStrategies"
                :key="`python:${s.script_key}`"
                :value="`python:${s.script_key}`"
              >
                {{ s.name }}
              </option>
            </optgroup>
          </select>
        </div>
        <div class="field">
          <label>Market</label>
          <select v-model="form.market" class="select-sm wide">
            <option v-for="m in marketsStore.markets" :key="m.market" :value="m.market">
              {{ m.label }}
            </option>
          </select>
        </div>
        <div class="field">
          <label>Broker</label>
          <select v-model="form.broker_id" class="select-sm wide">
            <option value="">— default —</option>
            <option v-for="b in brokers" :key="b.broker_id" :value="b.broker_id">{{ b.name }}</option>
          </select>
        </div>
        <div class="field">
          <label>Initial cash</label>
          <input v-model.number="form.initial_cash" class="param-input" type="number" step="100000" />
        </div>
        <div class="field">
          <label>Max order value</label>
          <input v-model.number="form.max_order_value" class="param-input" type="number" step="10000" />
        </div>
        <div class="field">
          <label>Max positions</label>
          <input v-model.number="form.max_positions" class="param-input" type="number" min="1" />
        </div>
        <button class="btn btn-primary btn-sm" :disabled="busy" @click="createAccount">Create</button>
      </div>
      <div class="sub" style="margin-top:6px">
        Paper accounts fill at the close of the latest trade date with the strategy's cost model.
        No order leaves the system.
      </div>
    </div>

    <div class="trading-layout">
      <div class="card account-detail">
        <template v-if="snapshot">
          <div class="detail-head">
            <div>
              <h3>{{ snapshot.account.name }}</h3>
              <span class="sub">
                {{ snapshot.account.mode }} · {{ snapshot.account.status }} ·
                broker {{ brokerName(snapshot.account.broker_id) }} ·
                strategy {{ strategyName(snapshot.account.strategy_id) }}
              </span>
            </div>
            <div class="row-actions">
              <button class="btn btn-primary btn-sm" :disabled="busy || snapshot.account.status !== 'active'" @click="runStep">
                {{ busy ? 'Running…' : 'Rebalance now' }}
              </button>
              <button
                class="btn btn-sm"
                @click="setStatus(snapshot.account.status === 'active' ? 'paused' : 'active')"
              >{{ snapshot.account.status === 'active' ? 'Pause' : 'Resume' }}</button>
              <button class="btn btn-sm btn-danger" @click="removeAccount">Delete</button>
            </div>
          </div>

          <div class="stat-row">
            <div><span class="stat-label">Equity</span><span class="stat-value-sm">{{ money(snapshot.equity) }}</span></div>
            <div><span class="stat-label">Cash</span><span class="stat-value-sm">{{ money(snapshot.account.cash) }}</span></div>
            <div><span class="stat-label">Market value</span><span class="stat-value-sm">{{ money(snapshot.market_value) }}</span></div>
            <div><span class="stat-label">Positions</span><span class="stat-value-sm">{{ snapshot.positions.length }} / {{ snapshot.account.max_positions }}</span></div>
            <div><span class="stat-label">As of</span><span class="stat-value-sm mono">{{ snapshot.trade_date }}</span></div>
          </div>

          <h3 style="margin-top:14px">Positions</h3>
          <table class="af">
            <thead><tr><th>Instrument</th><th class="num">Shares</th><th class="num">Avg cost</th><th class="num">Price</th><th class="num">Value</th><th class="num">P&L</th></tr></thead>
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
                <td colspan="6" class="empty">No positions. Run a rebalance to open them.</td>
              </tr>
            </tbody>
          </table>
        </template>
        <div v-else class="placeholder"><p>Select an account, or create one.</p></div>
      </div>
    </div>

    <div v-if="snapshot" class="two-col">
      <div class="card">
        <h3>Orders</h3>
        <table class="af">
          <thead><tr><th>Date</th><th>Instrument</th><th>Side</th><th class="num">Shares</th><th class="num">Price</th><th class="num">Cost</th><th>Status</th></tr></thead>
          <tbody>
            <tr v-for="o in orders.slice(0, 40)" :key="o.order_id">
              <td class="mono">{{ String(o.trade_date).slice(0, 10) }}</td>
              <td class="mono">{{ o.symbol }}</td>
              <td><span class="badge" :class="o.side === 'buy' ? 'green' : 'red'">{{ o.side }}</span></td>
              <td class="num">{{ o.shares }}</td>
              <td class="num">{{ o.filled_price?.toFixed(2) }}</td>
              <td class="num">{{ o.cost?.toFixed(2) }}</td>
              <td><span class="badge" :class="o.status === 'filled' ? 'blue' : 'gray'">{{ o.status }}</span></td>
            </tr>
            <tr v-if="!orders.length">
              <td colspan="7" class="empty">No orders yet.</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Audit trail</h3>
        <table class="af">
          <thead><tr><th>Time</th><th>Action</th><th>Instrument</th><th>Detail</th></tr></thead>
          <tbody>
            <tr v-for="a in audit.slice(0, 40)" :key="a.id">
              <td class="mono">{{ String(a.created_at).slice(0, 19) }}</td>
              <td>{{ a.action }}</td>
              <td class="mono">{{ a.symbol || '—' }}</td>
              <td class="mono detail-cell">{{ JSON.stringify(a.detail) }}</td>
            </tr>
            <tr v-if="!audit.length">
              <td colspan="4" class="empty">Nothing recorded yet.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.form-bar { padding: 12px; margin-bottom: 12px; }
.run-fields { display: flex; gap: 10px; align-items: flex-end; flex-wrap: wrap; }
.field { min-width: 130px; }
.field label { display: block; font-size: 10px; color: var(--text2); margin-bottom: 2px; }
.param-input {
  width: 100%;
  padding: 4px 6px;
  border: 1px solid var(--border);
  border-radius: 5px;
  font-size: 12px;
  color: var(--text);
  outline: none;
}
.select-sm.wide { width: 100%; }
.trading-layout { margin-bottom: 12px; }
.account-detail { padding: 14px; }
.row-actions { display: flex; gap: 6px; }
.stat-row {
  display: flex;
  gap: 22px;
  flex-wrap: wrap;
  padding: 10px 0;
  border-top: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
}
.stat-label { display: block; font-size: 9px; text-transform: uppercase; color: var(--text2); }
.stat-value-sm { font-size: 15px; font-weight: 600; font-family: var(--mono); }
.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
@media (max-width: 1100px) { .two-col { grid-template-columns: 1fr; } }
.pos { color: var(--green); }
.neg { color: var(--red); }
.detail-cell { font-size: 10px; max-width: 28ch; overflow: hidden; text-overflow: ellipsis; }
</style>
