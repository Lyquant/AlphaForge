<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { brokersApi } from '../services/brokers'
import type { BrokerRow } from '../services/brokers'
import AsyncState from '../components/AsyncState.vue'
import { t } from '../i18n'
import TradingPlansPage from '../components/trading/TradingPlansPage.vue'
import TradingLedgerPage from '../components/trading/TradingLedgerPage.vue'
import TradingAccountDetail from '../components/trading/TradingAccountDetail.vue'
import TradingOperations from '../components/trading/TradingOperations.vue'
import TradingInstanceDetail from '../components/trading/TradingInstanceDetail.vue'
import TradingBrowser from '../components/trading/TradingBrowser.vue'
import TradingModeBar from '../components/trading/TradingModeBar.vue'
import WorkbenchLayout from '../components/WorkbenchLayout.vue'
import { strategiesApi, strategyScriptsApi } from '../services/strategies'
import { marketsApi } from '../services/markets'
import { tradingApi } from '../services/trading'
import { jobsApi } from '../services/jobs'
import type { StrategyRow } from '../services/strategies'
import type { ScriptRow } from '../services/indicators'
import type { RebalancePlan, TradeAccount, TradeOrder } from '../services/trading'
import { useMarketsStore } from '../stores/markets'
import { useToast } from '../stores/toast'
import { useLastEntity } from '../composables'

const { addToast } = useToast()
const route = useRoute()
const router = useRouter()
const marketsStore = useMarketsStore()

const accounts = ref<TradeAccount[]>([])
const strategies = ref<StrategyRow[]>([])
const instances = ref<any[]>([])
const pythonStrategies = ref<ScriptRow[]>([])
const brokers = ref<BrokerRow[]>([])
const quoteFeeds = ref<{ feed_id: string; name: string; market: string; provider: string }[]>([])
const selectedId = ref('')
const { last: lastAccount, remember: rememberAccount, clear: clearLastAccount } = useLastEntity('account')
const { last: lastInstance, remember: rememberInstance, clear: clearLastInstance } = useLastEntity('instance')
let suppressInstanceAutoSelect = false
let selectingInstance = false
const snapshot = ref<any>(null)
const orders = ref<TradeOrder[]>([])
const audit = ref<any[]>([])
const equity = ref<any[]>([])
const plansList = ref<RebalancePlan[]>([])
const reservationsList = ref<any[]>([])
const portfolioPlans = ref<any[]>([])
const fleet = ref<any>(null)
const portfolio = ref<any>(null)
const portfolioName = ref('')
const portfolioAccounts = ref<string[]>([])
const portfolioMode = ref('paper_pending')
const manualOrder = ref({
  symbol: '600000.SH',
  side: 'buy',
  shares: 100,
  order_type: 'market',
  limit_price: null as number | null,
  stop_price: null as number | null,
})
const orderDetail = ref<any>(null)
const TRADING_VIEWS = ['operations', 'instances', 'orders', 'plans', 'audit', 'accounts']
const view = computed(() => {
  const raw = String(route.query.view || '')
  return TRADING_VIEWS.includes(raw) ? raw : 'operations'
})
const showWorkbench = computed(() => ['operations', 'instances', 'accounts'].includes(view.value))
const VIEW_SUBTITLES: Record<string, string> = {
  operations: 'Fleet status, exceptions and recent activity',
  instances: 'Strategy instances and their plans, orders and positions',
  orders: 'Cross-instance order blotter',
  plans: 'Cross-instance rebalance approval queue',
  audit: 'Audit ledger across accounts and instances',
  accounts: 'Paper accounts, cash, limits and statements',
}
const viewSubtitle = computed(() => VIEW_SUBTITLES[view.value] || '')
const mode = computed<'paper' | 'live'>(() => (String(route.query.mode || '') === 'live' ? 'live' : 'paper'))
const modeAccounts = computed(() => accounts.value.filter(account => account.mode === mode.value))
const modeAccountIds = computed(() => new Set(modeAccounts.value.map(account => account.account_id)))
const knownAccountIds = computed(() => new Set(accounts.value.map(account => account.account_id)))
const modeInstances = computed(() =>
  instances.value.filter(instance => {
    if (!instance.account_id || !knownAccountIds.value.has(instance.account_id)) {
      return mode.value === 'paper'
    }
    return modeAccountIds.value.has(instance.account_id)
  }),
)
const modeOrders = computed(() => orders.value.filter(order => modeAccountIds.value.has(order.account_id)))
const modeAudit = computed(() => audit.value.filter(row => modeAccountIds.value.has(row.account_id)))
const modePlans = computed(() => plansList.value.filter(plan => modeAccountIds.value.has(plan.account_id)))
const modePortfolioPlans = computed(() => (mode.value === 'paper' ? portfolioPlans.value : []))
const selectedInstanceId = computed(() => String(route.query.instance || ''))
const selectedInstance = computed(() => modeInstances.value.find(item => item.instance_id === selectedInstanceId.value) || null)
const ledgerAccount = ref('')
const cashAmount = ref(0)
const cashNote = ref('')
const orderStatus = ref(String(route.query.status || ''))
const filteredOrders = computed(() =>
  orderStatus.value ? modeOrders.value.filter(order => order.status === orderStatus.value) : modeOrders.value,
)
type AccountTab = 'positions' | 'equity' | 'reservations'
const ACCOUNT_TABS: AccountTab[] = ['positions', 'equity', 'reservations']
function tabFromRoute(): AccountTab {
  const raw = String(route.query.tab || '')
  return ACCOUNT_TABS.includes(raw as AccountTab) ? (raw as AccountTab) : 'positions'
}
const tab = ref<AccountTab>(tabFromRoute())
let tabAutoDone = false
const tabs = [
  { key: 'positions', label: 'Positions' },
  { key: 'equity', label: 'Equity' },
  { key: 'reservations', label: 'Reservations' },
] as const

const planMode = ref('paper_pending')
const reservationForm = ref({ symbol: '600000.SH', quantity: 0 })
const loading = ref(true)
const fleetLoading = ref(false)
const selectionLoading = ref(false)
const detailLoading = ref(false)
const detailError = ref('')
const extrasLoading = ref(false)
const tabErrors = ref<Record<string, string>>({})
const loadError = ref('')
const busy = ref(false)
const showForm = ref(false)
const editing = ref(false)
const expandedPlan = ref('')
const planDetails = ref<Record<string, { loading?: boolean; error?: string; rows?: any[] }>>({})

const form = ref({
  name: '',
  market: 'cn_a',
  initial_cash: 1_000_000,
  strategy_id: '',
  instance_id: '',
  connection_id: '',
  quote_feed_id: '',
  max_order_value: 100_000,
  max_positions: 20,
})
const editForm = ref({
  name: '',
  market: 'cn_a',
  cash: 0,
  strategy_id: '',
  instance_id: '',
  connection_id: '',
  quote_feed_id: '',
  max_order_value: 100_000,
  max_positions: 20,
})

function feedsFor(market: string) {
  return quoteFeeds.value.filter(f => f.market === market)
}

function environmentLabel(value: string) {
  const key = `environment.${value}`
  const label = t(key)
  return label === key ? value : label
}

function brokersFor(market: string) {
  return brokers.value.filter(
    b => b.status === 'active' && (b.environment === 'paper' || !b.market || b.market === market)
  )
}

const selected = computed(() => modeAccounts.value.find(a => a.account_id === selectedId.value) || null)
const selectedConnection = computed(() =>
  brokers.value.find(b => b.broker_id === form.value.connection_id) || null
)
const accountActive = computed(() => selected.value?.status === 'active')
const pausedHint = computed(() =>
  selected.value && selected.value.status !== 'active'
    ? t('Match, plan and execute are disabled while the account is {status}.', {
        status: t(selected.value.status),
      })
    : ''
)
const tradeableMarkets = computed(() => marketsStore.markets.filter(m => m.status !== 'planned'))
const equityView = computed(() => [...equity.value].reverse().slice(0, 100))
let preferredAccount = ''

function marketSpec(key: string) {
  return marketsStore.market(key)
}

function marketLabel(key: string) {
  return t(marketSpec(key)?.label || key || '—')
}

function currencyLabel(key: string) {
  return marketSpec(key)?.currency || ''
}

function priceSourceLabel(source: string | undefined) {
  if (source === 'quote') return t('Realtime quote')
  if (source === 'close') return t('Latest close')
  return t('Stored price')
}

function instanceName(id: string) {
  if (!id) return '—'
  return instances.value.find(item => item.instance_id === id)?.name || id
}

function strategyName(id: string) {
  if (!id) return '—'
  if (id.startsWith('python:')) {
    const key = id.slice('python:'.length)
    return pythonStrategies.value.find(s => s.script_key === key)?.name || key
  }
  return strategies.value.find(s => s.strategy_id === id)?.strategy_name || id
}

function money(value: number | undefined | null) {
  return value === undefined || value === null ? '—' : Math.round(value).toLocaleString()
}

function pct(value: number | null | undefined) {
  return value == null ? '—' : `${(value * 100).toFixed(2)}%`
}

function formatTime(value: string | number | null | undefined) {
  if (value === null || value === undefined || value === '') return '—'
  const text = String(value)
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return text
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return text
  return date.toLocaleString(undefined, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatDate(value: string | null | undefined) {
  return value ? String(value).slice(0, 10) : '—'
}

function onInstanceChange(target: 'form' | 'edit') {
  const model = target === 'form' ? form.value : editForm.value
  const instance = instances.value.find(item => item.instance_id === model.instance_id)
  if (instance) {
    model.market = instance.market
    model.strategy_id = instance.source_id
  }
}

function onStrategyChange(target: 'form' | 'edit') {
  const model = target === 'form' ? form.value : editForm.value
  const strategy = strategies.value.find(item => item.strategy_id === model.strategy_id)
  if (strategy) {
    model.market = strategy.market
    const instance = instances.value.find(item => item.instance_id === model.instance_id)
    if (instance && instance.source_id !== model.strategy_id) model.instance_id = ''
  }
}

function startEdit() {
  const account = snapshot.value?.account
  if (!account) return
  editForm.value = {
    name: account.name,
    market: account.market || 'cn_a',
    cash: Number(account.cash || 0),
    strategy_id: account.strategy_id || '',
    instance_id: account.instance_id || '',
    connection_id: account.connection_id || account.broker_id || '',
    quote_feed_id: (account as any).quote_feed_id || '',
    max_order_value: Number(account.max_order_value || 0),
    max_positions: Number(account.max_positions || 1),
  }
  editing.value = true
}

async function saveEdit() {
  if (!selectedId.value || busy.value) return
  busy.value = true
  try {
    await tradingApi.updateAccount(selectedId.value, { ...editForm.value })
    addToast(t('Account updated'), 'success')
    editing.value = false
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not update the account'), 'error')
  } finally {
    busy.value = false
  }
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const [a, s, b, inst, py, feeds] = await Promise.all([
      tradingApi.accounts() as unknown as Promise<{ accounts: TradeAccount[] }>,
      strategiesApi.list() as unknown as Promise<{ strategies: StrategyRow[] }>,
      brokersApi.list() as unknown as Promise<{ brokers: BrokerRow[] }>,
      strategiesApi.instances('', { limit: 500 }) as unknown as Promise<{ instances: any[] }>,
      strategyScriptsApi.list() as unknown as Promise<{ scripts: ScriptRow[] }>,
      marketsApi.feeds() as unknown as Promise<{ feeds: any[] }>,
    ])
    accounts.value = a.accounts || []
    strategies.value = s.strategies || []
    pythonStrategies.value = (py.scripts || []).filter(row => row.status === 'active')
    brokers.value = (b.brokers || []).filter(row => row.status === 'active')
    quoteFeeds.value = feeds.feeds || []
    instances.value = inst.instances || []
    if (view.value !== 'accounts') {
      selectedId.value = ''
      snapshot.value = null
      orders.value = []
      audit.value = []
      planDetails.value = {}
    }
  } catch (e: any) {
    loadError.value = e?.response?.data?.detail || t('Failed to load accounts')
  } finally {
    try {
      await applyView(true)
    } finally {
      loading.value = false
    }
  }
}

function onAccountHeaderChange(event: Event) {
  selectAccountHeader((event.target as HTMLSelectElement).value)
}

function selectAccountHeader(id: string) {
  if (id) {
    void openAccount(id)
    return
  }
  selectedId.value = ''
  snapshot.value = null
  orders.value = []
  audit.value = []
  const query = { ...route.query }
  delete query.account
  delete query.tab
  void router.replace({ query })
}

function startNewAccount() {
  showForm.value = true
  editing.value = false
  selectedId.value = ''
  snapshot.value = null
  const query: Record<string, any> = { ...route.query, view: 'accounts' }
  delete query.account
  void router.replace({ query })
}

async function loadLedger() {
  try {
    const [o, a] = await Promise.all([
      tradingApi.orders(ledgerAccount.value, 300) as unknown as Promise<{ orders: TradeOrder[] }>,
      tradingApi.audit(ledgerAccount.value, 300) as unknown as Promise<{ audit: any[] }>,
    ])
    orders.value = o.orders || []
    audit.value = a.audit || []
    if (orderDetail.value && !orders.value.some(item => item.order_id === orderDetail.value.order.order_id)) {
      orderDetail.value = null
    }
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load the account'), 'error')
  }
}

function setMode(next: string) {
  if (next !== 'paper' && next !== 'live') return
  if (next === mode.value) return
  void router.replace({ query: { ...route.query, mode: next } })
}

async function loadFleet() {
  fleetLoading.value = true
  try {
    const [fleetRes, portfolioRes] = await Promise.allSettled([
      tradingApi.fleet(mode.value),
      tradingApi.overview(),
    ])
    if (fleetRes.status === 'fulfilled') fleet.value = fleetRes.value
    if (portfolioRes.status === 'fulfilled') portfolio.value = portfolioRes.value
  } finally {
    fleetLoading.value = false
  }
}

async function loadPlans() {
  try {
    const [p, pp] = await Promise.all([
      tradingApi.plans('') as unknown as Promise<{ plans: RebalancePlan[] }>,
      tradingApi.portfolioPlans() as unknown as Promise<any>,
    ])
    plansList.value = p.plans || []
    portfolioPlans.value = pp.plans || []
    tabErrors.value = { ...tabErrors.value, plans: '' }
  } catch (e: any) {
    tabErrors.value = {
      ...tabErrors.value,
      plans: e?.response?.data?.detail || t('Could not load the plans'),
    }
  }
}

async function syncSelection(force = false) {
  selectionLoading.value = true
  try {
    if (view.value === 'accounts') {
      if (showForm.value) return
      if (!modeAccounts.value.length) {
        selectedId.value = ''
        snapshot.value = null
        orders.value = []
        audit.value = []
        planDetails.value = {}
        return
      }
      const wanted = preferredAccount || selectedId.value || lastAccount.value
      const target = wanted && modeAccounts.value.some(item => item.account_id === wanted)
        ? wanted
        : modeAccounts.value[0].account_id
      if (target && (force || selectedId.value !== target || !snapshot.value)) {
        await openAccount(target)
      }
      return
    }
    if (view.value !== 'instances' || suppressInstanceAutoSelect) return
    const current = String(route.query.instance || '')
    if (current && modeInstances.value.some(item => item.instance_id === current)) return
    if (!modeInstances.value.length || selectingInstance) return
    const candidate = [lastInstance.value, current, modeInstances.value[0]?.instance_id].find(
      id => id && modeInstances.value.some(item => item.instance_id === id),
    )
    if (!candidate || candidate === current) return
    rememberInstance(candidate)
    selectingInstance = true
    try {
      await router.replace({ query: { ...route.query, view: 'instances', instance: candidate } })
    } finally {
      selectingInstance = false
    }
  } finally {
    selectionLoading.value = false
  }
}

async function applyView(force = false) {
  if (view.value === 'orders' || view.value === 'audit') await loadLedger()
  else if (view.value === 'plans') await loadPlans()
  else if (view.value === 'operations') await loadFleet()
  else if (view.value === 'instances') {
    await Promise.all([loadFleet(), syncSelection()])
  } else if (view.value === 'accounts') {
    await syncSelection(force)
  }
}

watch(view, (next, prev) => {
  if (next === 'instances' && prev !== 'instances') suppressInstanceAutoSelect = false
  void applyView()
})
watch(
  () => [view.value, modeInstances.value.length, String(route.query.instance || '')].join('|'),
  () => {
    if (view.value !== 'instances' || suppressInstanceAutoSelect) return
    void syncSelection()
  },
)
watch(ledgerAccount, () => {
  if (view.value === 'orders' || view.value === 'audit') void loadLedger()
})
watch(
  () => route.query.status,
  (value) => { orderStatus.value = String(value || '') },
)
watch(tab, value => {
  if (!selectedId.value || String(route.query.tab || '') === value) return
  void router.replace({ query: { ...route.query, tab: value } })
})
watch(
  () => route.query.tab,
  value => {
    if (!selectedId.value) return
    const raw = String(value || '')
    const next = (ACCOUNT_TABS.includes(raw as AccountTab) ? raw : 'positions') as AccountTab
    if (tab.value !== next) tab.value = next
  },
)
watch(equity, value => {
  if (tabAutoDone || !value.length) return
  tabAutoDone = true
  if (!String(route.query.tab || '') && value.length >= 2) tab.value = 'equity'
})

async function openAccount(accountId: string) {
  selectedId.value = accountId
  rememberAccount(accountId)
  tabAutoDone = false
  equity.value = []
  busy.value = false
  expandedPlan.value = ''
  planDetails.value = {}
  editing.value = false
  detailLoading.value = true
  detailError.value = ''
  try {
    await router.replace({ query: { ...route.query, view: 'accounts', account: accountId } })
  } catch {
    detailLoading.value = false
    return
  }
  await loadDetail(accountId)
}

async function loadDetail(accountId: string) {
  detailLoading.value = true
  detailError.value = ''
  snapshot.value = null
  try {
    const [snap, ord, aud] = await Promise.all([
      tradingApi.account(accountId) as unknown as Promise<any>,
      tradingApi.orders(accountId, 500) as unknown as Promise<{ orders: TradeOrder[] }>,
      tradingApi.audit(accountId, 200) as unknown as Promise<{ audit: any[] }>,
    ])
    snapshot.value = snap
    orders.value = ord.orders || []
    audit.value = aud.audit || []
    await loadExtras(accountId)
  } catch (e: any) {
    detailError.value = e?.response?.data?.detail || t('Could not load the account')
  } finally {
    detailLoading.value = false
  }
}

async function loadExtras(accountId: string) {
  extrasLoading.value = true
  const errors: Record<string, string> = {}
  const requests: Array<[string, Promise<any>]> = [
    ['equity', tradingApi.equity(accountId) as unknown as Promise<any>],
    ['plans', tradingApi.plans(accountId) as unknown as Promise<any>],
    ['reservations', tradingApi.reservations(accountId) as unknown as Promise<any>],
    ['portfolio_plans', tradingApi.portfolioPlans() as unknown as Promise<any>],
  ]
  const results = await Promise.allSettled(requests.map(item => item[1]))
  results.forEach((result, index) => {
    const key = requests[index][0]
    if (result.status === 'rejected') {
      const errorKey = key === 'portfolio_plans' ? 'plans' : key
      const detail = result.reason?.response?.data?.detail
      errors[errorKey] =
        detail || t('Could not load the {tab} data.', { tab: t(errorKey) })
      return
    }
    const value: any = result.value
    if (key === 'equity') equity.value = value.points || []
    else if (key === 'plans') plansList.value = value.plans || []
    else if (key === 'reservations') reservationsList.value = value.reservations || []
    else if (key === 'portfolio_plans') portfolioPlans.value = value.plans || []
  })
  tabErrors.value = errors
  extrasLoading.value = false
}

function retryExtras() {
  if (selectedId.value) void loadExtras(selectedId.value)
}

function matchSummary(res: any): { text: string; type: 'success' | 'warning' | 'info' } {
  const filled = res?.filled?.length || 0
  const skipped: any[] = res?.skipped || []
  const expired: string[] = res?.expired || []
  const parts: string[] = []
  if (filled) parts.push(t('{n} filled', { n: filled }))
  if (skipped.length) {
    const reasons = [...new Set(skipped.map(item => item.reason).filter(Boolean))]
    parts.push(
      t('{n} skipped ({reasons})', {
        n: skipped.length,
        reasons: reasons.map(reason => t(String(reason))).join(', '),
      })
    )
  }
  if (expired.length) parts.push(t('{n} expired', { n: expired.length }))
  if (!parts.length) return { text: t('No pending orders to match'), type: 'info' }
  return {
    text: parts.join(' · '),
    type: skipped.length || expired.length ? 'warning' : 'success',
  }
}

function planProgress(plan: RebalancePlan) {
  const total = plan.order_count ?? (plan.orders || []).length
  if (plan.done_count !== undefined) return `${plan.done_count}/${total}`
  const rows = plan.order_rows || []
  const done = rows.filter((row: any) => row.status !== 'planned').length
  return `${done}/${total || rows.length}`
}

function planRows(plan: RebalancePlan): any[] {
  return planDetails.value[plan.plan_id]?.rows ?? plan.order_rows ?? []
}

async function togglePlan(plan: RebalancePlan) {
  if (expandedPlan.value === plan.plan_id) {
    expandedPlan.value = ''
    return
  }
  expandedPlan.value = plan.plan_id
  if (planDetails.value[plan.plan_id]) return
  planDetails.value = { ...planDetails.value, [plan.plan_id]: { loading: true } }
  try {
    const res: any = await tradingApi.plan(plan.plan_id)
    planDetails.value = {
      ...planDetails.value,
      [plan.plan_id]: { rows: res.plan?.order_rows || [] },
    }
  } catch (e: any) {
    planDetails.value = {
      ...planDetails.value,
      [plan.plan_id]: {
        error: e?.response?.data?.detail || t('Could not load plan details'),
      },
    }
  }
}

async function createPlan() {
  if (!selectedId.value) return
  if (!accountActive.value) {
    addToast(pausedHint.value || t('Resume the account before planning'), 'warning')
    return
  }
  if (busy.value) return
  busy.value = true
  try {
    const res: any = await tradingApi.createPlan({
      account_id: selectedId.value,
      execution_mode: planMode.value,
    })
    const count = res.plan?.order_count ?? (res.plan?.orders || []).length
    addToast(t('Plan created: {n} orders', { n: count }), count ? 'success' : 'info')
    await loadExtras(selectedId.value)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not create the plan'), 'error')
  } finally {
    busy.value = false
  }
}

async function approvePlan(planId: string) {
  if (busy.value) return
  busy.value = true
  try {
    await tradingApi.approvePlan(planId)
    addToast(t('Plan approved'), 'success')
    if (view.value === 'plans') await loadPlans()
    else if (selectedId.value) await loadExtras(selectedId.value)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not approve the plan'), 'error')
  } finally {
    busy.value = false
  }
}

async function executePlan(plan: RebalancePlan) {
  if (busy.value) return
  const owner = accounts.value.find(a => a.account_id === plan.account_id)
  if (owner && owner.status !== 'active') {
    addToast(
      t('Account {name} is {status}; resume it before executing.', {
        name: owner.name,
        status: t(owner.status),
      }),
      'warning'
    )
    return
  }
  const total = plan.order_count ?? (plan.orders || []).length
  const message = t('Execute plan {id} ({mode}, {n} orders)?', {
    id: plan.plan_id,
    mode: t(plan.execution_mode),
    n: total,
  })
  if (!window.confirm(message)) return
  busy.value = true
  try {
    const raw: any = await tradingApi.executePlan(plan.plan_id)
    const res: any = raw?.job_id ? await waitForJob(String(raw.job_id)) : raw
    if (res.submitted) {
      addToast(
        t('Plan executed: {n} orders submitted for matching', { n: res.submitted.length }),
        'success'
      )
    } else if (res.executed) {
      let detail = res
      try {
        detail = ((await tradingApi.plan(plan.plan_id)) as unknown as { plan: any }).plan
      } catch {
        /* use the execute response */
      }
      const rows: any[] = detail.order_rows || []
      const filled = rows.length
        ? rows.filter(row => row.status === 'filled').length
        : res.step?.orders?.length ?? 0
      const skipped = rows.length
        ? rows.filter(row => row.status === 'skipped').length
        : 0
      addToast(t('Plan executed: {filled} filled, {skipped} skipped', { filled, skipped }), skipped ? 'warning' : 'success')
    } else {
      addToast(
        t('Plan executed: {n} orders recorded (notify only)', {
          n: res.orders?.length ?? total,
        }),
        'success'
      )
    }
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not execute the plan'), 'error')
  } finally {
    busy.value = false
  }
}

async function cancelPlan(planId: string) {
  if (busy.value) return
  if (!window.confirm(t('Cancel plan {id}?', { id: planId }))) return
  busy.value = true
  try {
    await tradingApi.cancelPlan(planId)
    addToast(t('Plan cancelled'), 'success')
    if (view.value === 'plans') await loadPlans()
    else if (selectedId.value) await loadExtras(selectedId.value)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not cancel the plan'), 'error')
  } finally {
    busy.value = false
  }
}

async function addReservation() {
  if (!selectedId.value || !reservationForm.value.symbol || busy.value) return
  busy.value = true
  try {
    await tradingApi.upsertReservation({
      account_id: selectedId.value,
      symbol: reservationForm.value.symbol,
      quantity: Number(reservationForm.value.quantity) || 0,
    })
    addToast(t('Reservation saved'), 'success')
    await loadExtras(selectedId.value)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the reservation'), 'error')
  } finally {
    busy.value = false
  }
}

async function removeReservation(id: string) {
  if (busy.value) return
  busy.value = true
  try {
    await tradingApi.removeReservation(id)
    if (selectedId.value) await loadExtras(selectedId.value)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not remove the reservation'), 'error')
  } finally {
    busy.value = false
  }
}

async function createPortfolioPlan() {
  if (busy.value) return
  if (!portfolioName.value.trim() || !portfolioAccounts.value.length) {
    addToast(t('Name the plan and select accounts'), 'error')
    return
  }
  busy.value = true
  try {
    await tradingApi.createPortfolioPlan({
      name: portfolioName.value,
      account_ids: portfolioAccounts.value,
      execution_mode: portfolioMode.value,
    })
    addToast(t('Portfolio plan created'), 'success')
    portfolioName.value = ''
    portfolioAccounts.value = []
    if (selectedId.value) await loadExtras(selectedId.value)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not create the portfolio plan'), 'error')
  } finally {
    busy.value = false
  }
}

async function portfolioAction(planId: string, action: 'approve' | 'execute' | 'cancel') {
  if (busy.value) return
  if (action === 'execute' && !window.confirm(t('Execute this portfolio plan on every leg account?'))) {
    return
  }
  busy.value = true
  try {
    const api = {
      approve: tradingApi.approvePortfolioPlan,
      execute: tradingApi.executePortfolioPlan,
      cancel: tradingApi.cancelPortfolioPlan,
    }[action]
    await api(planId)
    const done = {
      approve: 'Portfolio plan approved',
      execute: 'Portfolio plan executed',
      cancel: 'Portfolio plan cancelled',
    }[action]
    addToast(t(done), 'success')
    await load()
  } catch (e: any) {
    addToast(
      e?.response?.data?.detail ||
        t('Could not {action} the portfolio plan', { action: t(action) }),
      'error'
    )
  } finally {
    busy.value = false
  }
}

async function createAccount() {
  if (busy.value) return
  if (!form.value.name.trim()) {
    addToast(t('Give the account a name'), 'error')
    return
  }
  const instance = instances.value.find(item => item.instance_id === form.value.instance_id)
  if (instance && form.value.strategy_id && instance.source_id !== form.value.strategy_id) {
    addToast(t('The strategy does not match the selected instance'), 'error')
    return
  }
  busy.value = true
  try {
    const res: any = await tradingApi.createAccount(form.value)
    addToast(t('Account created'), 'success')
    showForm.value = false
    selectedId.value = res.account.account_id
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not create the account'), 'error')
  } finally {
    busy.value = false
  }
}

async function waitForJob(jobId: string): Promise<any> {
  for (let attempt = 0; attempt < 180; attempt += 1) {
    const job: any = await jobsApi.get(jobId)
    if (job.status === 'completed') return job.result || {}
    if (job.status === 'failed' || job.status === 'cancelled') {
      throw new Error(job.error || t('The trading job failed'))
    }
    await new Promise(resolve => window.setTimeout(resolve, 1000))
  }
  throw new Error(t('The trading job timed out'))
}

async function reconcileAccount() {
  if (!selectedId.value) return
  try {
    const res: any = await tradingApi.reconcile(selectedId.value, true)
    addToast(
      res.differences?.length
        ? t('Reconciled {n} difference(s)', { n: res.differences.length })
        : t('Reconciled: no differences'),
      res.differences?.length ? 'warning' : 'success',
    )
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not reconcile the account'), 'error')
  }
}

async function syncFills() {
  if (!selectedId.value) return
  try {
    const res: any = await tradingApi.syncFills(selectedId.value)
    addToast(t('Imported {n} fill(s)', { n: res.fills || 0 }), 'success')
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not sync fills'), 'error')
  }
}

async function adjustCash(sign: 1 | -1) {
  const amount = Number(cashAmount.value) * sign
  if (!selectedId.value || !amount) return
  busy.value = true
  try {
    await tradingApi.adjustCash(selectedId.value, amount, cashNote.value)
    cashAmount.value = 0
    cashNote.value = ''
    await loadDetail(selectedId.value)
    addToast(t('Cash adjusted: {amount}', { amount: amount.toFixed(2) }), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not adjust cash'), 'error')
  } finally {
    busy.value = false
  }
}

async function downloadStatement() {
  if (!selectedId.value) return
  try {
    const response: any = await tradingApi.statement(selectedId.value)
    const blob = response instanceof Blob ? response : new Blob([response])
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `${selectedId.value}-statement.csv`
    link.click()
    URL.revokeObjectURL(url)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not export the statement'), 'error')
  }
}

async function runStep() {
  if (!selectedId.value || busy.value) return
  if (!accountActive.value) {
    addToast(pausedHint.value || t('Resume the account before rebalancing'), 'warning')
    return
  }
  const name = snapshot.value?.account?.name || selectedId.value
  if (
    !window.confirm(
      t('Rebalance {name} now at the latest price? Paper orders are placed immediately.', {
        name,
      })
    )
  ) {
    return
  }
  busy.value = true
  try {
    const res: any = await tradingApi.run(selectedId.value)
    const result = res?.job_id ? await waitForJob(String(res.job_id)) : res
    const count = result.orders?.length || 0
    addToast(
      count ? t('Rebalanced: {n} orders', { n: count }) : t('Rebalance finished: no orders'),
      count ? 'success' : 'info'
    )
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || e?.message || t('The trading step failed'), 'error')
  } finally {
    busy.value = false
  }
}

async function matchOrders() {
  if (!selectedId.value || busy.value) return
  if (!accountActive.value) {
    addToast(pausedHint.value || t('Resume the account before matching'), 'warning')
    return
  }
  const openOrderId = orderDetail.value?.order?.order_id || ''
  busy.value = true
  try {
    const res: any = await tradingApi.matchAccount(selectedId.value)
    const result = res?.job_id ? await waitForJob(String(res.job_id)) : res
    const summary = matchSummary(result)
    addToast(summary.text, summary.type)
    await load()
    if (openOrderId) await openOrderDetail(openOrderId)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || e?.message || t('Could not match pending orders'), 'error')
  } finally {
    busy.value = false
  }
}

async function submitOrder() {
  if (!selectedId.value || !manualOrder.value.symbol.trim() || busy.value) return
  if (!accountActive.value) {
    addToast(pausedHint.value || t('Resume the account before submitting orders'), 'warning')
    return
  }
  busy.value = true
  try {
    await tradingApi.submitOrder(selectedId.value, {
      ...manualOrder.value,
      limit_price: manualOrder.value.order_type === 'limit' ? manualOrder.value.limit_price : null,
    })
    addToast(t('Pending order submitted'), 'success')
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not submit the order'), 'error')
  } finally {
    busy.value = false
  }
}

async function openOrderDetail(orderId: string) {
  try {
    orderDetail.value = await tradingApi.orderDetail(orderId)
    await nextTick()
    document.querySelector('.order-detail')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load the order'), 'error')
  }
}

async function refreshOrderDetail(orderId: string) {
  if (orderDetail.value?.order?.order_id === orderId) {
    await openOrderDetail(orderId)
  }
}

async function cancelOrder(orderId: string) {
  if (busy.value) return
  if (!window.confirm(t('Cancel order {id}?', { id: orderId }))) return
  busy.value = true
  try {
    await tradingApi.cancelOrder(orderId)
    addToast(t('Order cancelled'), 'success')
    if (selectedId.value) await openAccount(selectedId.value)
    await refreshOrderDetail(orderId)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not cancel the order'), 'error')
  } finally {
    busy.value = false
  }
}

async function setStatus(status: string) {
  if (!selectedId.value) return
  try {
    await tradingApi.updateAccount(selectedId.value, { status })
    addToast(t('Account {status}', { status: t(status) }), 'success')
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not update the account'), 'error')
  }
}

async function removeAccount() {
  if (!selectedId.value) return
  if (!window.confirm(t('Delete this account and its history?'))) return
  try {
    await tradingApi.removeAccount(selectedId.value)
    addToast(t('Account deleted'), 'success')
    selectedId.value = ''
    snapshot.value = null
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the account'), 'error')
  }
}

function brokerName(id: string) {
  if (!id) return '—'
  return brokers.value.find(b => b.broker_id === id)?.name || id
}


function orderReferencePrice(order: TradeOrder) {
  const price = order.stop_price ?? order.limit_price ?? order.price
  return price === null || price === undefined ? '—' : Number(price).toFixed(2)
}

function waitingText(order: TradeOrder) {
  const waiting = order.waiting
  if (!waiting) return t('Waiting for the next bar')
  if (!waiting.next_bar_date) return t('Waiting for the next bar')
  if (waiting.stop_price !== null && waiting.stop_price !== undefined) {
    return t('Fills at the {date} open after the stop is triggered', {
      date: waiting.next_bar_date,
    })
  }
  if (waiting.limit_price !== null && waiting.limit_price !== undefined) {
    return t('Fills at the {date} open if the limit is reached', {
      date: waiting.next_bar_date,
    })
  }
  return t('Fills at the {date} open', { date: waiting.next_bar_date })
}


onMounted(async () => {
  await marketsStore.load()
  preferredAccount = String(route.query.account || '')
  await load()
  preferredAccount = ''
})
watch(
  () => route.query.account,
  (value) => {
    const id = String(value || '')
    if (id && id !== selectedId.value && modeAccounts.value.some(a => a.account_id === id)) {
      void openAccount(id)
    }
  },
)
watch(mode, () => {
  selectedId.value = ''
  snapshot.value = null
  orders.value = []
  audit.value = []
  planDetails.value = {}
  suppressInstanceAutoSelect = false
  void load()
})

async function runFleetTick() {
  if (busy.value) return
  busy.value = true
  try {
    const res: any = await tradingApi.runtimeTick()
    const result = res?.job_id ? await waitForJob(String(res.job_id)) : res
    const planned = result?.plans?.length || 0
    addToast(t('Trading tick completed: {n} plans', { n: planned }), 'success')
    await loadFleet()
    if (view.value === 'plans') await loadPlans()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || e?.message || t('The trading job failed'), 'error')
  } finally {
    busy.value = false
  }
}

async function matchAllOrders() {
  if (busy.value) return
  busy.value = true
  try {
    const res: any = await tradingApi.matchAll()
    const result = res?.job_id ? await waitForJob(String(res.job_id)) : res
    const summary = matchSummary(result)
    addToast(summary.text, summary.type)
    await loadFleet()
    if (view.value === 'orders') await loadLedger()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || e?.message || t('Could not match pending orders'), 'error')
  } finally {
    busy.value = false
  }
}

async function setFleetInstanceStatus(id: string, action: 'start' | 'pause' | 'stop') {
  if (busy.value) return
  busy.value = true
  try {
    const call =
      action === 'start'
        ? strategiesApi.startInstance
        : action === 'pause'
          ? strategiesApi.pauseInstance
          : strategiesApi.stopInstance
    await call(id)
    addToast(t('Instance is now {status}', { status: t(action === 'start' ? 'running' : action === 'pause' ? 'paused' : 'stopped') }), 'success')
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not update the instance'), 'error')
  } finally {
    busy.value = false
  }
}

async function planFleetInstance(id: string) {
  if (busy.value) return
  busy.value = true
  try {
    const res: any = await tradingApi.planInstance(id)
    if (res?.job_id) await waitForJob(String(res.job_id))
    addToast(res?.skipped ? t('Plan skipped: {reason}', { reason: res.skipped }) : t('Plan created'), res?.skipped ? 'info' : 'success')
    await loadFleet()
    if (view.value === 'plans') await loadPlans()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not create the plan'), 'error')
  } finally {
    busy.value = false
  }
}

function openFleetInstance(inst: any) {
  rememberInstance(inst.instance_id)
  void router.push({ query: { ...route.query, view: 'instances', instance: inst.instance_id } })
}

function closeInstance() {
  clearLastInstance()
  suppressInstanceAutoSelect = true
  const query = { ...route.query }
  delete query.instance
  void router.replace({ query })
}
</script>

<template>
  <div>
    <div v-if="!showWorkbench" class="page-toolbar">
      <TradingModeBar
        :mode="mode"
        :view="view"
        :accounts="modeAccounts"
        :selected-id="selectedId"
        @mode="setMode"
        @account="selectAccountHeader"
        @new-account="startNewAccount"
      />
    </div>

    <AsyncState v-if="!showWorkbench && loading && !snapshot" loading />
    <AsyncState v-else-if="!showWorkbench && loadError && !snapshot" :error="loadError" :retry="load" />

    <WorkbenchLayout
      v-if="showWorkbench"
      browser-label="Accounts & instances"
      flush
    >
      <template #toolbar>
        <TradingModeBar
          :mode="mode"
          :view="view"
          :accounts="modeAccounts"
          :selected-id="selectedId"
          @mode="setMode"
          @account="selectAccountHeader"
          @new-account="startNewAccount"
        />
      </template>

      <template #browser>
        <TradingBrowser
          :accounts="modeAccounts"
          :instances="modeInstances"
          :selected-account="selectedId"
          :selected-instance="selectedInstanceId"
          :mode="mode"
          @account="openAccount"
          @instance="openFleetInstance"
        />
      </template>

      <template #canvas>
        <div v-if="mode === 'live'" class="notice warn">
          {{ t('Live trading is not available: no broker adapter is installed. Paper accounts and the paper runtime remain fully usable.') }}
        </div>

        <AsyncState
          v-if="
            (loading && view !== 'accounts' && !selectedInstance)
              || (fleetLoading && !fleet && (view === 'operations' || (view === 'instances' && !selectedInstance)))
              || (view === 'instances' && selectionLoading && !selectedInstance)
          "
          loading
        />
        <AsyncState v-else-if="loadError && !snapshot" :error="loadError" :retry="load" />

        <div v-if="showForm" class="card form-bar">
          <div class="run-fields">
            <div class="field">
              <label>{{ t('Name') }}</label>
              <input v-model="form.name" class="param-input" :placeholder="t('csi300 momentum')" />
            </div>
            <div class="field">
              <label>{{ t('Strategy') }}</label>
              <select v-model="form.strategy_id" class="select-sm wide" @change="onStrategyChange('form')">
                <option value="">{{ t('— none —') }}</option>
                <option v-for="s in strategies" :key="s.strategy_id" :value="s.strategy_id">
                  {{ s.strategy_name }} · {{ marketLabel(s.market) }}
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
              <label>{{ t('Instance') }}</label>
              <select v-model="form.instance_id" class="select-sm wide" @change="onInstanceChange('form')">
                <option value="">{{ t('— none —') }}</option>
                <option
                  v-for="i in instances"
                  :key="i.instance_id"
                  :value="i.instance_id"
                  :disabled="!!i.account_id && i.account_id !== selectedId"
                >
                  {{ i.name }} (v{{ i.source_version }}){{ i.account_id && i.account_id !== selectedId ? ` · ${t('already attached')}` : '' }}
                </option>
              </select>
            </div>
            <div class="field">
              <label>{{ t('Market') }}</label>
              <select v-model="form.market" class="select-sm wide" @change="form.quote_feed_id = ''">
                <option v-for="m in tradeableMarkets" :key="m.market" :value="m.market">
                  {{ m.label }} · {{ m.currency }}
                </option>
              </select>
            </div>
            <div class="field">
              <label>{{ t('Broker connection') }}</label>
              <select v-model="form.connection_id" class="select-sm wide">
                <option value="">{{ t('— internal paper —') }}</option>
                <option v-for="b in brokersFor(form.market)" :key="b.broker_id" :value="b.broker_id">
                  {{ b.name }} · {{ environmentLabel(b.environment) }}{{ b.trading_ok ? '' : ' · ' + t('not tradable') }}
                </option>
              </select>
            </div>
            <div class="field">
              <label>{{ t('Quote feed') }}</label>
              <select v-model="form.quote_feed_id" class="select-sm wide">
                <option value="">{{ t('— market default —') }}</option>
                <option v-for="f in feedsFor(form.market)" :key="f.feed_id" :value="f.feed_id">
                  {{ f.name }} · {{ f.provider }}
                </option>
              </select>
            </div>
            <div class="field">
              <label>{{ t('Initial cash') }}</label>
              <input v-model.number="form.initial_cash" class="param-input" type="number" step="100000" />
            </div>
            <div class="field">
              <label>{{ t('Max order value') }}</label>
              <input v-model.number="form.max_order_value" class="param-input" type="number" step="10000" />
            </div>
            <div class="field">
              <label>{{ t('Max positions') }}</label>
              <input v-model.number="form.max_positions" class="param-input" type="number" min="1" />
            </div>
            <button class="btn btn-primary btn-sm" :disabled="busy" @click="createAccount">{{ t('Create') }}</button>
          </div>
          <div v-if="selectedConnection && selectedConnection.environment !== 'paper'" class="notice warn" style="margin-top:6px">
            {{ t('This demo/live account is configured but not executable until an adapter is installed and the environment is verified. Its local cash stays at 0.') }}
          </div>
          <div v-else class="sub" style="margin-top:6px">
            {{ t("Paper accounts fill at the close of the latest trade date with the strategy's cost model. No order leaves the system.") }}
          </div>
        </div>

        <div v-if="editing" class="card form-bar">
          <div class="run-fields">
            <div class="field">
              <label>{{ t('Name') }}</label>
              <input v-model="editForm.name" class="param-input" />
            </div>
            <div class="field">
              <label>{{ t('Strategy') }}</label>
              <select v-model="editForm.strategy_id" class="select-sm wide" @change="onStrategyChange('edit')">
                <option value="">{{ t('— none —') }}</option>
                <option v-for="s in strategies" :key="s.strategy_id" :value="s.strategy_id">
                  {{ s.strategy_name }} · {{ marketLabel(s.market) }}
                </option>
              </select>
            </div>
            <div class="field">
              <label>{{ t('Instance') }}</label>
              <select v-model="editForm.instance_id" class="select-sm wide" @change="onInstanceChange('edit')">
                <option value="">{{ t('— none —') }}</option>
                <option
                  v-for="i in instances"
                  :key="i.instance_id"
                  :value="i.instance_id"
                  :disabled="!!i.account_id && i.account_id !== selectedId"
                >
                  {{ i.name }} (v{{ i.source_version }}){{ i.account_id && i.account_id !== selectedId ? ` · ${t('already attached')}` : '' }}
                </option>
              </select>
            </div>
            <div class="field">
              <label>{{ t('Market') }}</label>
              <select v-model="editForm.market" class="select-sm wide" @change="editForm.quote_feed_id = ''">
                <option v-for="m in tradeableMarkets" :key="m.market" :value="m.market">
                  {{ m.label }} · {{ m.currency }}
                </option>
              </select>
            </div>
            <div class="field">
              <label>{{ t('Broker connection') }}</label>
              <select v-model="editForm.connection_id" class="select-sm wide">
                <option value="">{{ t('— internal paper —') }}</option>
                <option v-for="b in brokersFor(editForm.market)" :key="b.broker_id" :value="b.broker_id">
                  {{ b.name }} · {{ environmentLabel(b.environment) }}{{ b.trading_ok ? '' : ' · ' + t('not tradable') }}
                </option>
              </select>
            </div>
            <div class="field">
              <label>{{ t('Quote feed') }}</label>
              <select v-model="editForm.quote_feed_id" class="select-sm wide">
                <option value="">{{ t('— market default —') }}</option>
                <option v-for="f in feedsFor(editForm.market)" :key="f.feed_id" :value="f.feed_id">
                  {{ f.name }} · {{ f.provider }}
                </option>
              </select>
            </div>
            <div class="field">
              <label>{{ t('Cash') }}</label>
              <input v-model.number="editForm.cash" class="param-input" type="number" step="1000" />
            </div>
            <div class="field">
              <label>{{ t('Max order value') }}</label>
              <input v-model.number="editForm.max_order_value" class="param-input" type="number" step="10000" />
            </div>
            <div class="field">
              <label>{{ t('Max positions') }}</label>
              <input v-model.number="editForm.max_positions" class="param-input" type="number" min="1" />
            </div>
            <button class="btn btn-primary btn-sm" :disabled="busy" @click="saveEdit">{{ t('Save') }}</button>
            <button class="btn btn-sm" :disabled="busy" @click="editing = false">{{ t('Cancel') }}</button>
          </div>
          <div class="sub" style="margin-top:6px">
            {{ t('Changing the market, strategy or instance is rejected when they disagree.') }}
          </div>
        </div>
        <TradingOperations
          v-if="view === 'operations' && !loading && !loadError && (!fleetLoading || fleet)"
          :fleet="fleet"
          :portfolio="portfolio"
          :instances="modeInstances"
          :accounts="modeAccounts"
          :mode="mode"
          :loading="loading"
          :busy="busy"
          :run-tick="runFleetTick"
          :match-all="matchAllOrders"
          :refresh="load"
          :open-account="openAccount"
          :open-instance="openFleetInstance"
          :plan-instance="planFleetInstance"
          :set-instance-status="setFleetInstanceStatus"
        />

        <TradingInstanceDetail
          v-else-if="view === 'instances' && selectedInstance"
          :instance="selectedInstance"
          :accounts="modeAccounts"
          :source-name="strategyName(selectedInstance.source_id)"
          :approve-plan="approvePlan"
          :execute-plan="executePlan"
          @close="closeInstance"
        />

        <div v-else-if="view === 'instances' && !loading && !fleetLoading && !selectionLoading" class="card trading-canvas-empty">
          <h3>{{ t('Select an instance') }}</h3>
          <p class="sub">{{ t('Pick an instance from the browser to see its plans, orders, positions and activity.') }}</p>
        </div>

        <TradingAccountDetail
          v-if="view === 'accounts' && !showForm && !loadError"
          :snapshot="snapshot"
          :accounts="modeAccounts"
          :loading="loading || selectionLoading"
          :detail-loading="detailLoading"
          :detail-error="detailError"
          :load-error="loadError"
          :busy="busy"
          :account-active="accountActive"
          :paused-hint="pausedHint"
          :tabs="tabs"
          :equity="equity"
          :reservations="reservationsList"
          :tab-errors="tabErrors"
          :market-label="marketLabel"
          :currency-label="currencyLabel"
          :broker-name="brokerName"
          :instance-name="instanceName"
          :strategy-name="strategyName"
          :price-source-label="priceSourceLabel"
          :format-time="formatTime"
          :money="money"
          :pct="pct"
          :run-step="runStep"
          :match-orders="matchOrders"
          :reconcile-account="reconcileAccount"
          :sync-fills="syncFills"
          :start-edit="startEdit"
          :set-status="setStatus"
          :remove-account="removeAccount"
          :adjust-cash="adjustCash"
          :download-statement="downloadStatement"
          :add-reservation="addReservation"
          :remove-reservation="removeReservation"
          :retry-extras="retryExtras"
          :retry-detail="() => selectedId && loadDetail(selectedId)"
          v-model:tab="tab"
          v-model:cash-amount="cashAmount"
          v-model:cash-note="cashNote"
          v-model:reservation-form="reservationForm"
          @new-account="showForm = true"
        />
      </template>
    </WorkbenchLayout>

    <TradingPlansPage
      v-if="view === 'plans'"
      :plans="modePlans"
      :portfolio-plans="modePortfolioPlans"
      :accounts="modeAccounts"
      :mode="mode"
      :account-name="snapshot?.account?.name || ''"
      :busy="busy"
      :account-active="accountActive"
      :paused-hint="pausedHint"
      :tab-error="tabErrors.plans || ''"
      :expanded-plan="expandedPlan"
      :plan-details="planDetails"
      :create-plan="createPlan"
      :plan-progress="planProgress"
      :toggle-plan="togglePlan"
      :approve-plan="approvePlan"
      :execute-plan="executePlan"
      :cancel-plan="cancelPlan"
      :plan-rows="planRows"
      :create-portfolio-plan="createPortfolioPlan"
      :portfolio-action="portfolioAction"
      :retry="retryExtras"
      v-model:plan-mode="planMode"
      v-model:portfolio-name="portfolioName"
      v-model:portfolio-mode="portfolioMode"
      v-model:portfolio-accounts="portfolioAccounts"
    />

    <TradingLedgerPage
      v-if="view === 'orders' || view === 'audit'"
      :view="view"
      :accounts="modeAccounts"
      :orders="modeOrders"
      :filtered-orders="filteredOrders"
      :audit="modeAudit"
      :order-detail="orderDetail"
      :account-name="snapshot?.account?.name || ''"
      :busy="busy"
      :account-active="accountActive"
      :paused-hint="pausedHint"
      :submit-order="submitOrder"
      :open-order-detail="openOrderDetail"
      @close-order="orderDetail = null"
      :cancel-order="cancelOrder"
      :order-reference-price="orderReferencePrice"
      :waiting-text="waitingText"
      :format-date="formatDate"
      :format-time="formatTime"
      v-model:ledger-account="ledgerAccount"
      v-model:order-status="orderStatus"
      v-model:manual-order="manualOrder"
    />
  </div>
</template>

<style scoped>
.form-bar { padding: 12px; margin-bottom: 12px; }
.run-fields { display: flex; gap: 10px; align-items: flex-end; flex-wrap: wrap; }
.field { min-width: 130px; }
.field label { display: block; font-size: 10px; color: var(--text2); margin-bottom: 2px; }
.trading-layout { margin-bottom: 12px; }
.trading-canvas-empty { padding: 28px 20px; text-align: center; }
.trading-context { display: flex; flex-direction: column; gap: 5px; }
.account-detail { padding: 14px; }
.identity-line { display: block; margin-top: 2px; }
.stat-strip {
  gap: 22px;
  padding: 10px 0;
  border-top: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
  flex-wrap: wrap;
}
.stat-strip .stat-value-sm { font-size: 15px; font-family: var(--mono); }
.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
@media (max-width: 1100px) { .two-col { grid-template-columns: 1fr; } }
.pos { color: var(--green); }
.neg { color: var(--red); }
.detail-cell { font-size: 10px; max-width: 28ch; overflow: hidden; text-overflow: ellipsis; }
.notice { padding: 8px 10px; border-radius: 6px; font-size: 12px; margin: 8px 0; }
.notice.warn { background: #fffbeb; color: #92400e; border: 1px solid #fde68a; }
.plan-detail-row > td { background: var(--hover); padding: 8px 10px; }
.nested { margin: 4px 0; }
.wait-cell { font-size: 10px; max-width: 220px; white-space: normal; color: var(--text2); }
.mini { font-size: 9px; color: var(--text2); display: block; }
.async-inline { font-size: 12px; padding: 6px 0; }
.async-inline.error { color: var(--red); }
@media (max-width: 720px) {
  .run-fields .field { min-width: 100%; }
  .detail-head { flex-wrap: wrap; gap: 8px; }
  .row-actions { flex-wrap: wrap; }
}
.plans-page { padding: 14px; }
</style>
<style scoped>
.account-check { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; color: var(--text2); }
.equity-chart { height: 280px; width: 100%; margin: 8px 0 12px; }
.order-row { cursor: pointer; }
.order-row:hover { background: var(--hover); }
.order-detail { margin-top: 12px; border-top: 1px solid var(--border); padding-top: 10px; }
.plans-page { padding: 14px; }
</style>
