<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { strategiesApi } from '../services/strategies'
import { factorPoolsApi } from '../services/factorPools'
import { backtestApi } from '../services/backtest'
import { tradingApi } from '../services/trading'
import { jobsApi } from '../services/jobs'
import { useMarketsStore } from '../stores/markets'
import type { StrategyBody, StrategyInstance, StrategyRow, ValidateResult } from '../services/strategies'
import type { TradeAccount } from '../services/trading'
import { useToast } from '../stores/toast'
import { t } from '../i18n'
import PythonStrategiesPanel from '../components/strategies/PythonStrategiesPanel.vue'
import AsyncState from '../components/AsyncState.vue'
import StrategyBrowser from '../components/strategies/StrategyBrowser.vue'
import StrategyFormPanel from '../components/strategies/StrategyFormPanel.vue'
import StrategyInstancesTab from '../components/strategies/StrategyInstancesTab.vue'
import StrategyOverview from '../components/strategies/StrategyOverview.vue'
import StrategySourceTab from '../components/strategies/StrategySourceTab.vue'
import StrategyVersionsTab from '../components/strategies/StrategyVersionsTab.vue'
import StrategyLogsTab from '../components/strategies/StrategyLogsTab.vue'
import StrategyBacktestsTab from '../components/strategies/StrategyBacktestsTab.vue'

const CodeEditor = defineAsyncComponent(() => import('../components/CodeEditor.vue'))

const CODE_SAMPLE = `def initialize(context):
    g.universe = ["600000.SH", "600001.SH"]
    context.set_universe(g.universe)
    context.subscribe(frequency="1d", fields=["close", "high", "low", "volume"])
    context.use_indicator("macd", {"fast": 12, "slow": 26, "signal": 9})
    context.set_warmup(60)

def handle_data(context, data):
    for symbol in g.universe:
        macd = get_indicator("macd", symbol)
        if len(macd) == 0:
            continue
        histogram = float(macd["macd"].iloc[-1])
        order_target_percent(symbol, 0.5 if histogram > 0 else 0.0, reason="macd_hist")
`

const { addToast } = useToast()
const route = useRoute()
const router = useRouter()
const marketsStore = useMarketsStore()
const formCurrency = computed(
  () => marketsStore.market(form.value.market)?.currency || 'CNY'
)

const rows = ref<StrategyRow[]>([])
const strategyTotal = ref(0)
const loading = ref(false)
const browseMode = ref(false)
const browseQuery = ref('')
const browseMarket = ref('')
const browseEngine = ref('')
const browsePage = ref(1)
const browsePageSize = ref(25)
const browseTotal = ref(0)
const browseRows = ref<StrategyRow[]>([])
const browseLoading = ref(false)
let browseTimer: number | undefined
const loadError = ref('')
const saving = ref(false)
const selected = ref<StrategyRow | null>(null)
const showForm = ref(false)
const editing = ref<string | null>(null)

const form = ref<StrategyBody>(blank())
const formDirty = ref(false)
let suppressDirty = false
let selectSeq = 0

watch(
  form,
  () => {
    if (!suppressDirty && showForm.value) formDirty.value = true
  },
  { deep: true }
)

function cancelForm() {
  if (formDirty.value && !window.confirm(t('Discard unsaved changes?'))) return
  formDirty.value = false
  showForm.value = false
}

const preview = ref<any>(null)
const previewing = ref(false)
const paramsText = ref('{}')
const validation = ref<ValidateResult | null>(null)
const expressionValidation = ref<any>(null)
const validating = ref(false)
const validatedCode = ref('')
const validatedParams = ref('')
const manifestStale = computed(
  () =>
    !!validation.value?.valid &&
    (form.value.code !== validatedCode.value || paramsText.value !== validatedParams.value)
)
const manifestView = computed(() =>
  validation.value?.valid && validation.value?.manifest && !manifestStale.value
    ? validation.value.manifest
    : null
)
const accounts = ref<TradeAccount[]>([])
const viewingVersion = ref<any>(null)
const templates = ref<any[]>([])
const templateKey = ref('')
const versionsList = ref<any[]>([])
const logsList = ref<any[]>([])
const contractDoc = ref<any>(null)
const showContract = ref(false)
type DetailTab = 'overview' | 'code' | 'instances' | 'backtest' | 'logs'
const DETAIL_TABS: DetailTab[] = ['overview', 'code', 'instances', 'backtest', 'logs']
function tabFromRoute(): DetailTab {
  const raw = String(route.query.tab || '')
  if (raw === 'versions') return 'code'
  return DETAIL_TABS.includes(raw as DetailTab) ? (raw as DetailTab) : 'overview'
}
const detailTab = ref<DetailTab>(tabFromRoute())
const backtestRuns = ref<any[]>([])
const instanceRows = ref<StrategyInstance[]>([])
const instanceForm = ref({
  name: '',
  execution_mode: 'paper',
  account_id: '',
  source_version: null as number | null,
  status: 'stopped',
  schedule_time: '18:30',
})

async function loadInstances() {
  if (!selected.value) return
  try {
    const [res] = await Promise.all([
      strategiesApi.instances(selected.value.strategy_id),
      loadAccounts(),
    ])
    instanceRows.value = (res as any).instances || []
    detailTab.value = 'instances'
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load instances'), 'error')
  }
}

async function loadAccounts() {
  try {
    const res: any = await tradingApi.accounts()
    accounts.value = res.accounts || []
  } catch (e: any) {
    accounts.value = []
    addToast(e?.response?.data?.detail || t('Could not load accounts'), 'error')
  }
}

async function createInstance() {
  if (!selected.value || !instanceForm.value.name.trim()) {
    addToast(t('Give the instance a name'), 'error')
    return
  }
  if (instanceForm.value.execution_mode === 'paper' && !instanceForm.value.account_id.trim()) {
    addToast(t('Paper instances need an account. Pick one (create an account in Trading).'), 'error')
    return
  }
  try {
    const created: any = await strategiesApi.createInstance(selected.value.strategy_id, {
      name: instanceForm.value.name,
      execution_mode: instanceForm.value.execution_mode,
      account_id: instanceForm.value.account_id,
      source_version: instanceForm.value.source_version,
      status: instanceForm.value.status,
      config: { schedule_time: instanceForm.value.schedule_time },
      market: selected.value.market,
      universe: selected.value.universe,
      interval: selected.value.interval,
    })
    addToast(t('Instance deployed'), 'success')
    instanceForm.value.name = ''
    const instanceId = created?.instance?.instance_id || ''
    if (instanceId) {
      await router.push({
        path: '/trading',
        query: { view: 'instances', instance: instanceId, mode: instanceForm.value.execution_mode === 'paper' ? 'paper' : 'paper' },
      })
      return
    }
    await loadInstances()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not deploy the instance'), 'error')
  }
}

async function setInstanceStatus(instanceId: string, action: 'start' | 'pause' | 'stop') {
  if (action === 'start') {
    const instance = instanceRows.value.find(row => row.instance_id === instanceId)
    if (instance?.execution_mode === 'paper' && !instance.account_id) {
      addToast(t('Start this paper instance with an account first.'), 'error')
      return
    }
  }
  try {
    await strategiesApi[`${action}Instance`](instanceId)
    await loadInstances()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not update the instance'), 'error')
  }
}

async function setInstanceAccount(instance: StrategyInstance, event: Event) {
  const target = event.target as HTMLSelectElement | null
  const accountId = target?.value || ''
  try {
    await strategiesApi.updateInstance(instance.instance_id, { account_id: accountId })
    addToast(t('Account updated'), 'success')
    await loadInstances()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not update the instance'), 'error')
  }
}

async function removeInstance(instanceId: string) {
  if (!window.confirm(t('Delete this instance?'))) return
  try {
    await strategiesApi.deleteInstance(instanceId)
    await loadInstances()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the instance'), 'error')
  }
}

function openTradingInstance(instance: StrategyInstance) {
  void router.push({ path: '/trading', query: { view: 'instances', instance: instance.instance_id, mode: 'paper' } })
}

async function backtestInstance(instance: StrategyInstance) {
  try {
    await backtestApi.run({ instance_id: instance.instance_id, name: instance.name })
    addToast(t('Backtest queued'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not queue the backtest'), 'error')
  }
}

async function planInstance(instance: StrategyInstance) {
  try {
    const res: any = await tradingApi.planInstance(instance.instance_id)
    addToast(res?.skipped || t('Plan submitted'), res?.skipped ? 'info' : 'success')
    await loadInstances()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not run the plan'), 'error')
  }
}

async function loadTemplates() {
  try {
    const res: any = await strategiesApi.templates()
    templates.value = res.templates || []
  } catch {
    templates.value = []
  }
}

function applyTemplate() {
  const item = templates.value.find(tpl => tpl.key === templateKey.value)
  if (!item) return
  form.value.code = item.code
  form.value.params = { ...(item.params || {}) }
  paramsText.value = JSON.stringify(item.params || {}, null, 2)
  validation.value = null
  expressionValidation.value = null
  validatedCode.value = ''
  validatedParams.value = ''
  addToast(t('Template applied: {name}', { name: item.name }), 'success')
}

async function loadVersions() {
  if (!selected.value) return
  try {
    const res: any = await strategiesApi.versions(selected.value.strategy_id)
    versionsList.value = res.versions || []
    if (!instanceForm.value.source_version && versionsList.value.length) {
      instanceForm.value.source_version = versionsList.value[0].version
    }
    detailTab.value = 'code'
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load versions'), 'error')
  }
}

async function restoreVersion(version: number) {
  if (!selected.value) return
  if (!window.confirm(t('Restore version {version}?', { version }))) return
  try {
    await strategiesApi.restoreVersion(selected.value.strategy_id, version)
    viewingVersion.value = null
    await load()
    await loadVersions()
    addToast(t('Restored v{version}', { version }), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not restore the version'), 'error')
  }
}

async function loadVersion(version: number, sync = true) {
  if (!selected.value) return
  try {
    const res: any = await strategiesApi.version(selected.value.strategy_id, version)
    viewingVersion.value = res.version || { version }
    if (sync) {
      void router.replace({ query: { ...route.query, tab: 'code', version: String(version) } })
    }
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load the version'), 'error')
  }
}

function viewVersion(version: any) {
  void loadVersion(Number(version.version))
}

function closeVersion() {
  viewingVersion.value = null
  const query = { ...route.query }
  delete query.version
  void router.replace({ query })
}

async function loadLogs() {
  if (!selected.value) return
  try {
    const res: any = await strategiesApi.logs(selected.value.strategy_id)
    logsList.value = res.logs || []
    detailTab.value = 'logs'
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load logs'), 'error')
  }
}

async function loadBacktestRuns() {
  if (!selected.value) return
  try {
    const res: any = await backtestApi.runs(10, selected.value.strategy_id)
    backtestRuns.value = res.runs || []
  } catch {
    backtestRuns.value = []
  }
}

/** Fill the overview dashboard without switching the active tab. */
async function loadOverview(id = selectedId.value) {
  if (!id) return
  const [inst, vers, logs, runs] = await Promise.allSettled([
    strategiesApi.instances(id),
    strategiesApi.versions(id),
    strategiesApi.logs(id),
    backtestApi.runs(6, id),
  ])
  if (selectedId.value !== id) return
  if (inst.status === 'fulfilled') instanceRows.value = (inst.value as any).instances || []
  if (vers.status === 'fulfilled') {
    versionsList.value = (vers.value as any).versions || []
    if (!instanceForm.value.source_version && versionsList.value.length) {
      instanceForm.value.source_version = versionsList.value[0].version
    }
  }
  if (logs.status === 'fulfilled') logsList.value = (logs.value as any).logs || []
  if (runs.status === 'fulfilled') backtestRuns.value = (runs.value as any).runs || []
}

watch(detailTab, () => {
  reloadActiveTab()
})

async function loadContract() {
  try {
    contractDoc.value = await strategiesApi.contract()
    showContract.value = true
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load the contract'), 'error')
  }
}

function runBacktest(strategyId: string) {
  void router.push({ path: '/strategies/results', query: { strategy: strategyId } })
}

function scheduleLabel(manifest: any): string {
  const schedules = manifest?.schedules || []
  return schedules.length ? schedules.map((s: any) => t(s.kind)).join(', ') : 'handle_data'
}

function blank(): StrategyBody {
  return {
    name: '',
    expression: '$close / Ref($close, 20) - 1',
    description: '',
    market: 'cn_a',
    universe: marketsStore.defaultUniverse(marketsStore.defaultMarket),
    interval: '1d',
    direction: 'higher_is_long',
    rebalance: 'weekly',
    selection: { mode: 'top_n', top_n: 20, quantile: 0.2 },
    weighting: 'equal',
    constraints: { max_weight: 0.1, max_holdings: 50, min_amount: 0, max_sector_weight: 1, skip_limit_moved: true },
    cost_model: { commission_bps: 2.5, min_commission: 5, stamp_duty_bps: 5, slippage_bps: 10 },
    engine: 'expression',
    code: CODE_SAMPLE,
    factor_pool_id: '',
    factor_pool_version: 0,
    params: { lookback: 60 },
  }
}

const selectedId = computed(() => selected.value?.strategy_id || '')
const latestRun = computed(() => backtestRuns.value[0] || null)
const latestMetrics = computed<Record<string, any>>(() => latestRun.value?.metrics || {})
const runningInstances = computed(() => instanceRows.value.filter((row) => row.status === 'running').length)
const latestVersion = computed(() => versionsList.value[0]?.version ?? null)

async function fetchFull(row: StrategyRow): Promise<StrategyRow> {
  if (row.code !== undefined) return row
  try {
    const res: any = await strategiesApi.get(row.strategy_id)
    return res.strategy || row
  } catch {
    return row
  }
}

async function load() {
  loading.value = true
  loadError.value = ''
  const token = selectSeq
  try {
    const res = (await strategiesApi.list()) as any
    rows.value = res.strategies || []
    strategyTotal.value = Number(res.total || rows.value.length)
    if (selected.value) {
      selected.value = rows.value.find(r => r.strategy_id === selectedId.value) || null
      if (selected.value) {
        const full = await fetchFull(selected.value)
        if (token === selectSeq) {
          selected.value = full
          await loadOverview(full.strategy_id)
        }
      }
    }
    const queryId = String(route.query.id || '')
    const queryKnown = rows.value.some(r => r.strategy_id === queryId)
    if (!selected.value && !showForm.value && !queryKnown) {
      browseMode.value = true
      if (!browseRows.value.length) await loadBrowse()
    }
  } catch (e: any) {
    loadError.value = e?.response?.data?.detail || t('Failed to load strategies')
  } finally {
    loading.value = false
  }
}

async function loadBrowse() {
  browseLoading.value = true
  try {
    const res: any = await strategiesApi.list({
      q: browseQuery.value,
      market: browseMarket.value,
      engine: browseEngine.value,
      limit: browsePageSize.value,
      offset: (browsePage.value - 1) * browsePageSize.value,
    })
    browseRows.value = res.strategies || []
    browseTotal.value = Number(res.total || browseRows.value.length)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Failed to load strategies'), 'error')
  } finally {
    browseLoading.value = false
  }
}

function openBrowse() {
  if (showForm.value && formDirty.value && !window.confirm(t('Discard unsaved changes?'))) return
  showForm.value = false
  formDirty.value = false
  selected.value = null
  browseMode.value = true
  browsePage.value = 1
  void loadBrowse()
  const query: Record<string, any> = { ...route.query }
  delete query.id
  delete query.instance
  delete query.tab
  delete query.version
  void router.replace({ query })
}

function onBrowseSearch() {
  if (browseTimer) window.clearTimeout(browseTimer)
  browseTimer = window.setTimeout(() => {
    browsePage.value = 1
    void loadBrowse()
  }, 250)
}

function browseSelect(row: StrategyRow) {
  browseMode.value = false
  void selectStrategy(row.strategy_id)
}

function changeBrowsePage(page: number) {
  browsePage.value = page
  void loadBrowse()
}

function changeBrowseSize(size: number) {
  browsePageSize.value = size
  browsePage.value = 1
  void loadBrowse()
}

async function hydratePool(poolId: string) {
  try {
    const res: any = await factorPoolsApi.get(poolId)
    const pool = res.pool
    if (!pool || form.value.factor_pool_id !== poolId) return
    form.value.market = pool.market
    form.value.universe = pool.universe
    form.value.interval = pool.interval
    form.value.factor_pool_version = pool.current_version
  } catch {
    // The form shows the pool selector; the user can pick another pool.
  }
}

function startCreate() {
  if (showForm.value && formDirty.value && !window.confirm(t('Discard unsaved changes?'))) return
  browseMode.value = false
  suppressDirty = true
  editing.value = null
  form.value = blank()
  const expression = String(route.query.expression || '')
  const factor = String(route.query.factor || '')
  const pool = String(route.query.pool || '')
  const market = String(route.query.market || '')
  const universe = String(route.query.universe || '')
  const interval = String(route.query.interval || '')
  if (expression) form.value.expression = expression
  if (factor) form.value.factor_name = factor
  if (market) form.value.market = market
  if (universe) form.value.universe = universe
  if (interval) form.value.interval = interval
  if (pool) {
    form.value.engine = 'pool'
    form.value.factor_pool_id = pool
    void hydratePool(pool)
  }
  paramsText.value = JSON.stringify(form.value.params, null, 2)
  validation.value = null
  expressionValidation.value = null
  validatedCode.value = ''
  validatedParams.value = ''
  showForm.value = true
  preview.value = null
  nextTick(() => {
    suppressDirty = false
    formDirty.value = false
  })
}

function onMarketChange(event: Event) {
  const target = event.target as HTMLSelectElement | null
  const market = target?.value || form.value.market
  form.value.market = market
  form.value.universe = marketsStore.defaultUniverse(market)
  const intervals = marketsStore.intervalsFor(market)
  if (!intervals.includes(form.value.interval || '')) {
    form.value.interval = intervals[0] || '1d'
  }
  if (form.value.engine === 'code') {
    validation.value = null
    validatedCode.value = ''
    validatedParams.value = ''
  }
}

async function startEdit(row: StrategyRow) {
  browseMode.value = false
  suppressDirty = true
  const full = await fetchFull(row)
  editing.value = full.strategy_id
  form.value = {
    name: full.strategy_name,
    expression: full.expression,
    description: full.description,
    market: full.market,
    universe: full.universe,
    interval: full.interval,
    direction: full.direction,
    rebalance: full.rebalance,
    selection: { ...full.selection },
    weighting: full.weighting,
    constraints: { ...full.constraints },
    cost_model: { ...full.cost_model },
    engine: full.engine || 'expression',
    code: full.code || CODE_SAMPLE,
    factor_pool_id: full.factor_pool_id || '',
    factor_pool_version: full.factor_pool_version || 0,
    params: { ...(full.params || {}) },
  }
  paramsText.value = JSON.stringify(full.params || {}, null, 2)
  validation.value =
    full.engine === 'code' && full.manifest
      ? {
          valid: true,
          manifest: full.manifest as any,
          errors: [],
          warnings: (full.manifest as any).warnings || [],
          code_hash: full.code_hash,
        }
      : null
  validatedCode.value = form.value.code
  validatedParams.value = paramsText.value
  showForm.value = true
  preview.value = null
  nextTick(() => {
    suppressDirty = false
    formDirty.value = false
  })
}

function setEngine(engine: 'expression' | 'code' | 'pool') {
  form.value.engine = engine
  validation.value = null
  expressionValidation.value = null
  validatedCode.value = ''
  validatedParams.value = ''
}

function parseParams(): Record<string, unknown> | null {
  try {
    const value = JSON.parse(paramsText.value || '{}')
    if (value === null || typeof value !== 'object' || Array.isArray(value)) {
      addToast(t('Params must be a JSON object'), 'error')
      return null
    }
    return value as Record<string, unknown>
  } catch {
    addToast(t('Params is not valid JSON'), 'error')
    return null
  }
}

async function validateExpression() {
  expressionValidation.value = null
  try {
    expressionValidation.value = await strategiesApi.validateExpression(form.value.expression)
  } catch (e: any) {
    expressionValidation.value = { valid: false, errors: [{ message: e?.response?.data?.detail || t('Could not validate the expression') }] }
  }
}

async function validateCode() {
  if (!form.value.code.trim()) {
    addToast(t('Write some strategy code first'), 'error')
    return
  }
  const params = parseParams()
  if (params === null) return
  validating.value = true
  try {
    validation.value = (await strategiesApi.validate({
      code: form.value.code,
      market: form.value.market,
      interval: form.value.interval,
      params,
    })) as any as ValidateResult
    if (validation.value.valid) {
      validatedCode.value = form.value.code
      validatedParams.value = paramsText.value
      addToast(t('Code compiles'), 'success')
    }
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Validation failed'), 'error')
  } finally {
    validating.value = false
  }
}

async function save() {
  if (!form.value.name.trim()) {
    addToast(t('Give the strategy a name'), 'error')
    return
  }
  if (form.value.engine === 'code') {
    const params = parseParams()
    if (params === null) return
    form.value.params = params
    try {
      validation.value = (await strategiesApi.validate({
        code: form.value.code,
        market: form.value.market,
        interval: form.value.interval,
        params,
      })) as any as ValidateResult
    } catch (e: any) {
      addToast(e?.response?.data?.detail || t('Validation failed'), 'error')
      return
    }
    if (!validation.value.valid) {
      addToast(t('Fix the code errors before saving'), 'error')
      return
    }
    validatedCode.value = form.value.code
    validatedParams.value = paramsText.value
  }
  saving.value = true
  try {
    const res: any = editing.value
      ? await strategiesApi.update(editing.value, form.value)
      : await strategiesApi.create(form.value)
    const row: StrategyRow = res.strategy
    addToast(editing.value ? t('Strategy updated') : t('Strategy created'), 'success')
    formDirty.value = false
    showForm.value = false
    browseMode.value = false
    await load()
    resetDetail()
    selected.value = rows.value.find(r => r.strategy_id === row.strategy_id) || null
    if (selected.value) selected.value = await fetchFull(selected.value)
    syncSelection(row.strategy_id)
    await loadOverview(row.strategy_id)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the strategy'), 'error')
  } finally {
    saving.value = false
  }
}

async function remove(row: StrategyRow) {
  let instanceCount = 0
  let versionCount = 0
  let running = 0
  let countsKnown = true
  try {
    const [instRes, verRes] = await Promise.all([
      strategiesApi.instances(row.strategy_id),
      strategiesApi.versions(row.strategy_id, 500),
    ])
    const instanceList = ((instRes as any).instances || []) as StrategyInstance[]
    instanceCount = instanceList.length
    running = instanceList.filter(item => item.status === 'running').length
    versionCount = ((verRes as any).versions || []).length
  } catch {
    countsKnown = false
  }
  if (running) {
    addToast(
      t('This strategy has {n} running instance(s). Stop them before deleting.', { n: running }),
      'error'
    )
    return
  }
  const message = countsKnown
    ? t(
        'Delete strategy "{name}"? {instances} instance(s) will be deleted with it; {versions} source version(s) remain in history.',
        { name: row.strategy_name, instances: instanceCount, versions: versionCount }
      )
    : t('Delete strategy "{name}"?', { name: row.strategy_name })
  if (!window.confirm(message)) return
  try {
    await strategiesApi.remove(row.strategy_id)
    if (selected.value?.strategy_id === row.strategy_id) selected.value = null
    if (String(route.query.id || '') === row.strategy_id) void router.replace({ query: {} })
    addToast(t('Strategy deleted'), 'success')
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the strategy'), 'error')
  }
}

async function runPreview() {
  if (!selected.value) return
  const id = selected.value.strategy_id
  previewing.value = true
  try {
    const result = (await strategiesApi.preview(id, { top: 100 })) as any
    if (selected.value?.strategy_id !== id) return
    if (result?.job_id) {
      const payload = await waitForPreview(id, String(result.job_id))
      if (selected.value?.strategy_id !== id) return
      preview.value = payload
    } else {
      preview.value = result
    }
    detailTab.value = 'overview'
  } catch (e: any) {
    if (selected.value?.strategy_id === id) preview.value = null
    addToast(e?.response?.data?.detail || e?.message || t('Could not evaluate the strategy'), 'error')
  } finally {
    previewing.value = false
  }
}

async function waitForPreview(id: string, jobId: string): Promise<any> {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    const job: any = await jobsApi.get(jobId)
    if (job.status === 'completed') return job.result || {}
    if (job.status === 'failed' || job.status === 'cancelled') {
      throw new Error(job.error || t('Preview was cancelled'))
    }
    await new Promise(resolve => window.setTimeout(resolve, 1000))
    if (selected.value?.strategy_id !== id) throw new Error(t('Preview was cancelled'))
  }
  throw new Error(t('Preview timed out'))
}

function reloadActiveTab() {
  if (detailTab.value === 'instances') return loadInstances()
  if (detailTab.value === 'logs') return loadLogs()
  if (detailTab.value === 'backtest') return loadBacktestRuns()
  return Promise.resolve()
}

function resetDetail() {
  detailTab.value = 'overview'
  instanceRows.value = []
  versionsList.value = []
  logsList.value = []
  backtestRuns.value = []
  preview.value = null
  validation.value = null
  viewingVersion.value = null
}

function syncSelection(id: string) {
  const query: Record<string, any> = { ...route.query, id }
  delete query.instance
  delete query.view
  delete query.tab
  delete query.version
  if (String(route.query.id || '') !== id) void router.push({ query })
}

async function selectStrategy(key: string) {
  if (showForm.value && formDirty.value && !window.confirm(t('Discard unsaved changes?'))) return
  const row = rows.value.find(r => r.strategy_id === key)
  if (!row) {
    addToast(t('Strategy not found'), 'warning')
    return
  }
  const token = ++selectSeq
  browseMode.value = false
  resetDetail()
  formDirty.value = false
  selected.value = row
  document.title = `${row.strategy_name || row.strategy_id} · AlphaForge`
  showForm.value = false
  const nextTab = String(route.query.id || '') === key ? tabFromRoute() : 'overview'
  syncSelection(key)
  detailTab.value = nextTab
  const full = await fetchFull(row)
  if (token !== selectSeq) return
  selected.value = full
  await loadOverview(key)
}

function pct(value: number | undefined) {
  return value === undefined || value === null ? '—' : (value * 100).toFixed(2) + '%'
}

function num(value: unknown, digits = 2) {
  return value === undefined || value === null ? '—' : Number(value).toFixed(digits)
}


watch(detailTab, tab => {
  if (!selectedId.value || String(route.query.tab || '') === tab) return
  void router.replace({ query: { ...route.query, tab } })
})
watch(
  () => route.query.tab,
  value => {
    const raw = String(value || '')
    if (!selectedId.value) return
    const tab = (raw === 'versions' ? 'code' : DETAIL_TABS.includes(raw as DetailTab) ? raw : 'overview') as DetailTab
    if (tab !== detailTab.value) detailTab.value = tab
  },
)

onMounted(async () => {
  await marketsStore.load()
  await Promise.all([loadTemplates(), loadAccounts()])
  await load()
  if (String(route.query.view || '') === 'new') startCreate()
  const id = String(route.query.id || '')
  if (id) {
    await selectStrategy(id)
    if (selectedId.value === id && route.query.instance) detailTab.value = 'instances'
    const version = Number(route.query.version || 0)
    if (selectedId.value === id && version) {
      detailTab.value = 'code'
      await loadVersion(version, false)
    }
  }
})
watch(
  () => route.query.view,
  value => {
    if (String(value || '') === 'new') startCreate()
  },
)
watch(
  () => route.query.id,
  (value) => {
    const id = String(value || '')
    if (id && id !== selectedId.value) void selectStrategy(id)
  },
)
watch(
  () => route.query.instance,
  (value) => {
    if (value) detailTab.value = 'instances'
  },
)
watch(
  () => route.query.version,
  (value) => {
    const version = Number(value || 0)
    if (!version || !selectedId.value) {
      viewingVersion.value = null
      return
    }
    detailTab.value = 'code'
    if (viewingVersion.value?.version !== version) void loadVersion(version, false)
  },
)
onBeforeRouteLeave(() => {
  if (showForm.value && formDirty.value && !window.confirm(t('Discard unsaved changes?'))) {
    return false
  }
  return true
})
</script>

<template>
  <div>
    <div class="page-header">
      <div v-if="selected">
        <button class="back-link" @click="openBrowse">{{ t('← Back to strategy library') }}</button>
        <h2>{{ selected.strategy_name }}</h2>
        <span class="sub">{{ selected.description || t('No description') }}</span>
      </div>
      <div v-else-if="showForm">
        <h2>{{ editing ? t('Edit strategy') : t('New strategy') }}</h2>
        <span class="sub">{{ t('Define once, save versions, deploy instances, then backtest or paper trade') }}</span>
      </div>
      <div v-else>
        <h2>{{ t('Strategy library') }}</h2>
        <span class="sub">{{ t('{n} strategies', { n: browseTotal }) }}</span>
      </div>
      <div class="header-actions">
        <template v-if="selected">
          <button class="btn btn-sm" :disabled="previewing" @click="runPreview">
            {{ previewing ? t('Evaluating…') : t('Preview holdings') }}
          </button>
          <button class="btn btn-sm" @click="runBacktest(selected.strategy_id)">{{ t('Run backtest') }}</button>
          <button class="btn btn-sm" @click="startEdit(selected)">{{ t('Edit') }}</button>
          <button class="btn btn-sm btn-danger" @click="remove(selected)">{{ t('Delete') }}</button>
        </template>
        <PythonStrategiesPanel v-if="!selected" />
        <button v-if="!selected && !showForm" class="btn btn-sm btn-primary" @click="startCreate">+ {{ t('New strategy') }}</button>
      </div>
    </div>

    <div class="strategy-layout">
      <div class="card strategy-side">
        <StrategyFormPanel
          v-if="showForm"
          :form="form"
          :templates="templates"
          :validation="validation"
          :validating="validating"
          :manifest-stale="manifestStale"
          :manifest-view="manifestView"
          :saving="saving"
          :editing="editing"
          :form-currency="formCurrency"
          :markets="marketsStore.markets"
          :universes="marketsStore.universesFor(form.market)"
          :set-engine="setEngine"
          :on-market-change="onMarketChange"
          :apply-template="applyTemplate"
          :load-contract="loadContract"
          :validate-code="validateCode"
          :validate-expression="validateExpression"
          :expression-validation="expressionValidation"
          :save="save"
          :cancel="cancelForm"
          v-model:template-key="templateKey"
          v-model:params-text="paramsText"
        />

        <template v-else-if="selected">
          <StrategyOverview
            v-if="detailTab === 'overview'"
            :strategy="selected"
            :latest-run="latestRun"
            :latest-metrics="latestMetrics"
            :running-instances="runningInstances"
            :instances="instanceRows"
            :latest-version="latestVersion"
            :versions="versionsList"
            :logs="logsList"
            :runs="backtestRuns"
            :preview="preview"
            :previewing="previewing"
            @edit="startEdit(selected)"
            @delete="remove(selected)"
            @preview="runPreview"
            @tab="detailTab = $event as any"
          />

          <StrategySourceTab
            v-else-if="detailTab === 'code'"
            :strategy="selected"
            @contract="loadContract"
          />

          <StrategyVersionsTab
            v-if="detailTab === 'code'"
            :versions="versionsList"
            :viewing-version="viewingVersion"
            @view="viewVersion"
            @restore="restoreVersion"
            @close="closeVersion"
          />

          <StrategyLogsTab v-if="detailTab === 'logs'" :logs="logsList" />

          <StrategyInstancesTab
            v-if="detailTab === 'instances'"
            :instance-form="instanceForm"
            :accounts="accounts"
            :instances="instanceRows"
            :versions="versionsList"
            :focus-instance="String(route.query.instance || '')"
            :create-instance="createInstance"
            :backtest="backtestInstance"
            :open-trading="openTradingInstance"
          />

          <StrategyBacktestsTab v-if="detailTab === 'backtest'" :runs="backtestRuns" />

          <template v-if="showContract && contractDoc">
            <div class="form-title">{{ t('Authoring contract') }}</div>
            <pre class="contract mono">{{ JSON.stringify(contractDoc, null, 2) }}</pre>
          </template>
        </template>

        <StrategyBrowser
          v-else
          v-model:query="browseQuery"
          v-model:market="browseMarket"
          v-model:engine="browseEngine"
          :rows="browseRows"
          :total="browseTotal"
          :page="browsePage"
          :page-size="browsePageSize"
          :loading="browseLoading"
          :error="loadError"
          :markets="marketsStore.markets"
          @search="onBrowseSearch"
          @select="browseSelect"
          @page="changeBrowsePage"
          @page-size="changeBrowseSize"
          @update:market="loadBrowse"
          @update:engine="loadBrowse"
        />
      </div>
    </div>


  </div>
</template>

<style scoped>
.strategy-layout { display: block; }
.back-link { border: none; background: transparent; color: var(--text2); font-size: 11px; padding: 0; margin-bottom: 2px; cursor: pointer; }
.back-link:hover { color: var(--primary); }
.strategy-side { padding: 14px; max-width: none; }
.overview-stats {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}
.overview-stats .stat-card { padding: 10px 12px; }
.overview-grid { display: grid; grid-template-columns: minmax(0, 2fr) minmax(280px, 1fr); gap: 12px; align-items: start; }
.overview-main, .overview-side { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.overview-card { padding: 12px; }
.overview-card h4 { font-size: 13px; margin: 0; }
.spec-grid.compact { grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); }
.mini-list { display: flex; flex-direction: column; gap: 6px; }
.mini-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 6px 0; border-bottom: 1px solid var(--border); }
.mini-row:last-child { border-bottom: none; }
.mini-name { font-size: 11px; flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mini-meta { font-size: 10px; color: var(--text2); }
.empty-inline { font-size: 11px; color: var(--text2); padding: 6px 0; }
@media (max-width: 1100px) { .overview-grid { grid-template-columns: 1fr; } }
@media (max-width: 700px) { .overview-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.instance-list { display: flex; flex-direction: column; gap: 6px; }
.instance-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
}
.instance-meta { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
.instance-name { font-weight: 500; font-size: 12px; }
.instance-highlight {
  border-color: var(--primary);
  background: rgba(59, 130, 246, 0.08);
}
.instance-next { font-size: 10px; color: var(--text2); }
.inst-account { max-width: 150px; font-size: 10px; }
.inst-actions { flex-wrap: nowrap; }
.sub-label { font-size: 10px; color: var(--text2); opacity: 0.75; max-width: 30ch; overflow: hidden; text-overflow: ellipsis; }
.field { margin-bottom: 8px; flex: 1; }
.field label { display: block; font-size: 10px; color: var(--text2); margin-bottom: 2px; }
.field-row { display: flex; gap: 8px; }
.form-title {
  font-size: 9px;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text2);
  margin: 12px 0 6px;
}
.spec-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  gap: 8px 14px;
  margin: 0 0 12px;
}
.spec-grid dt { font-size: 9px; text-transform: uppercase; color: var(--text2); }
.spec-grid dd { margin: 2px 0 0; font-size: 12px; }
.engine-switch {
  display: inline-flex;
  border: 1px solid var(--border);
  border-radius: 6px;
  overflow: hidden;
  margin: 2px 0 12px;
}
.engine-btn {
  padding: 5px 12px;
  font-size: 11px;
  background: var(--card);
  color: var(--text2);
  border: none;
  cursor: pointer;
}
.engine-btn + .engine-btn { border-left: 1px solid var(--border); }
.engine-btn.active { background: var(--selected-bg); color: var(--primary); font-weight: 600; }
.code-actions { margin: 4px 0 8px; }
.form-error {
  color: var(--red);
  font-size: 11px;
  font-family: var(--mono);
  background: #fef2f2;
  border: 1px solid #fecaca;
  border-radius: 6px;
  padding: 6px 8px;
  margin-bottom: 10px;
  white-space: pre-wrap;
}
.form-warning { color: var(--amber); font-size: 10px; margin-top: 6px; }
.manifest-card {
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--hover);
  padding: 8px 10px;
  margin-bottom: 12px;
}
.manifest-card .spec-grid { margin-bottom: 0; }
.contract {
  max-height: 360px;
  overflow: auto;
  background: var(--hover);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 8px 10px;
  font-size: 10px;
  white-space: pre-wrap;
}
</style>
