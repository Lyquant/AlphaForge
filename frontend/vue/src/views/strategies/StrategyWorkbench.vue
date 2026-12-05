<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { debounce, onRealtime, realtimeConnected } from '../../composables/useRealtime'
import { setTabDirty } from '../../composables/useTabGuard'
import { strategiesApi } from '../../services/strategies'
import { factorPoolsApi } from '../../services/factorPools'
import { backtestApi } from '../../services/backtest'
import { tradingApi } from '../../services/trading'
import { jobsApi } from '../../services/jobs'
import { useMarketsStore } from '../../stores/markets'
import type {
  StrategyBody,
  StrategyInstance,
  StrategyRow,
  ValidateResult,
} from '../../services/strategies'
import type { TradeAccount } from '../../services/trading'
import { useToast } from '../../stores/toast'
import { t } from '../../i18n'
import { DRAFT_TAB_ID, useStrategyTabsStore } from '../../stores/strategyTabs'
import StrategyFormPanel from '../../components/strategies/StrategyFormPanel.vue'
import StrategyInstancesTab from '../../components/strategies/StrategyInstancesTab.vue'
import StrategyCanvas from '../../components/strategies/StrategyCanvas.vue'
import StrategySourceTab from '../../components/strategies/StrategySourceTab.vue'
import StrategyBacktestsTab from '../../components/strategies/StrategyBacktestsTab.vue'
import TabAssistantPanel from '../../components/TabAssistantPanel.vue'

const props = defineProps<{
  strategyId: string
  /** The library, for the canvas index's strategy picker. */
  strategies?: any[]
  selectedStrategyId?: string
}>()
const emit = defineEmits<{
  (event: 'saved', payload: { id: string; name: string; origin: string }): void
  (event: 'renamed', payload: { id: string; name: string }): void
  (event: 'deleted', payload: { id: string }): void
  (event: 'select-strategy', id: string): void
  (event: 'create-strategy'): void
}>()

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
const tabStore = useStrategyTabsStore()

const isDraft = computed(() => !props.strategyId || props.strategyId === DRAFT_TAB_ID)
const A_SHARE_COSTS = { commission_bps: 2.5, min_commission: 5, stamp_duty_bps: 5, slippage_bps: 10 }
const formCurrency = computed(
  () => marketsStore.market(form.value.market)?.currency || 'CNY'
)

const row = ref<StrategyRow | null>(null)
const loading = ref(false)
const loadError = ref('')
const alive = ref(true)

const accounts = ref<TradeAccount[]>([])
const templates = ref<any[]>([])
const templateKey = ref('')
const contractDoc = ref<any>(null)
const showContract = ref(false)

const versionsList = ref<any[]>([])
const logsList = ref<any[]>([])
const backtestRuns = ref<any[]>([])
const instanceRows = ref<StrategyInstance[]>([])
const backtestJobs = ref<any[]>([])
const backtestBusy = ref(false)
const strategyBatches = ref<any[]>([])
const preview = ref<any>(null)
const previewing = ref(false)
// The header keeps one primary action; everything else is behind the overflow
// menu, so the artifact bar stays a single row at a narrow column width.
const viewingVersion = ref<any>(null)

// The drawer's assistant links to a run with ?tab=backtest&run=<id>.
const focusRun = ref(String(route.query.run || ''))

const assistantScope = computed(() => ({
  kind: 'strategy' as const,
  strategyId: props.strategyId,
}))

/** The drawer assistant links to a run; make it the visible one. */
function openRunFromAssistant(runId: string) {
  if (!runId) return
  void router.push({ query: { ...route.query, tab: 'backtest', run: runId } })
}

watch(
  () => route.query.run,
  (value) => {
    const runId = String(value || '')
    if (!runId) {
      focusRun.value = ''
      return
    }
    if (String(route.query.tab || '') === 'overview') {
      // A sweep result opens in the run comparison, not the run list.
      selectRun(runId)
      void ensureRunDetail(runId)
      return
    }
    openTab('backtest')
    focusRun.value = ''
    nextTick(() => {
      focusRun.value = runId
    })
  },
)

type DetailTab = 'overview' | 'code' | 'instances' | 'backtest'
const DETAIL_TABS: DetailTab[] = ['overview', 'code', 'instances', 'backtest']

function tabFromRoute(): DetailTab {
  const raw = String(route.query.tab || '')
  if (raw === 'versions') return 'code'
  if (DETAIL_TABS.includes(raw as DetailTab)) return raw as DetailTab
  // No ?tab in the URL: fall back to what this strategy was last showing.
  const remembered = tabStore.tabOf(props.strategyId)
  return DETAIL_TABS.includes(remembered as DetailTab) ? (remembered as DetailTab) : 'overview'
}

const detailTab = ref<DetailTab>(tabFromRoute())
/** Views opened from the overview; the overview tab is always present. */
const openTabs = ref<DetailTab[]>([
  'overview',
  ...(detailTab.value === 'overview' ? [] : [detailTab.value]),
])

const TAB_LABELS: Record<DetailTab, string> = {
  overview: 'Overview',
  backtest: 'Backtests',
  code: 'Source code',
  instances: 'Deployments',
}

/** Each tab is one artifact; the source tab names the version it shows. */
function tabLabel(tab: DetailTab) {
  if (tab === 'code' && viewingVersion.value?.version) {
    return `${t('Source code')} · v${viewingVersion.value.version}`
  }
  return t(TAB_LABELS[tab])
}

const ADDABLE_VIEWS: DetailTab[] = ['backtest', 'code', 'instances']
const addMenu = ref(false)

function openTab(tab: DetailTab) {
  if (!openTabs.value.includes(tab)) openTabs.value.push(tab)
  detailTab.value = tab
}

function closeTab(tab: DetailTab) {
  if (tab === 'overview') return
  const index = openTabs.value.indexOf(tab)
  if (index < 0) return
  openTabs.value.splice(index, 1)
  if (detailTab.value === tab) {
    detailTab.value = openTabs.value[Math.max(0, index - 1)] || 'overview'
  }
}

const showForm = ref(false)
const editing = ref<string | null>(null)
const saving = ref(false)
const formDirty = ref(false)
let suppressDirty = false

const form = ref<StrategyBody>(blank())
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

const instanceForm = ref({
  name: '',
  execution_mode: 'paper',
  account_id: '',
  source_version: null as number | null,
  status: 'stopped',
  schedule_time: '18:30',
})

const selectedId = computed(() => row.value?.strategy_id || (isDraft.value ? '' : props.strategyId))

// ── Run comparison ──────────────────────────────────────────────────────
// One run is shown against a baseline. The default baseline is the best run
// of the previous version, so the first thing on screen answers "did the last
// change help?" instead of "what did the latest run do?".
// The canvas is addressed by its artifact: ?run= + ?with= + ?batch= (and
// ?version= for the source view) rebuild exactly what the link saw.
const queryRun = String(route.query.run || '').trim()
const queryWith = String(route.query.with || '')
  .split(',')
  .map(value => value.trim())
  .filter(Boolean)
  .slice(0, 3)
const queryBatch = String(route.query.batch || '').trim()

const selectedRunId = ref(queryRun)
// Up to three runs to compare against; the first one drives the metric deltas.
const baselineRunIds = ref<string[]>(queryWith)
// Baselines the user picked stay; the inferred one follows the selection.
const baselinePinned = ref(queryWith.length > 0)
const runDetails = reactive<Record<string, { equity: any[]; metrics: Record<string, any> }>>({})

const completedRuns = computed(() =>
  backtestRuns.value.filter((run: any) => run.status === 'completed'),
)
const selectedRun = computed(
  () => backtestRuns.value.find((run: any) => run.run_id === selectedRunId.value) || null,
)
const baselineRuns = computed(() =>
  baselineRunIds.value
    .map(id => backtestRuns.value.find((run: any) => run.run_id === id))
    .filter(Boolean),
)
const baselineEquities = computed(() =>
  baselineRunIds.value.map(id => runDetails[id]?.equity || []),
)
const selectedMetrics = computed<Record<string, any>>(
  () => runDetails[selectedRunId.value]?.metrics || selectedRun.value?.metrics || {},
)
const baselineMetrics = computed<Record<string, any>>(() => {
  const primary = baselineRunIds.value[0] || ''
  return runDetails[primary]?.metrics || baselineRuns.value[0]?.metrics || {}
})
const selectedEquity = computed(() => runDetails[selectedRunId.value]?.equity || [])

/** Research is scoped to a version: sweeps and runs of the selected source. */
const selectedVersion = computed(() => {
  const run = backtestRuns.value.find((item: any) => item.run_id === selectedRunId.value)
  return run ? Number(run.source_version || 0) : 0
})
const latestVersion = computed(() => Number(versionsList.value[0]?.version || 0))
const versionBatches = computed(() =>
  strategyBatches.value.filter(
    (batch: any) =>
      !selectedVersion.value || Number(batch.source_version || 0) === selectedVersion.value,
  ),
)
// A batch belongs to one version; leaving that version drops the sweep scope.
watch(selectedVersion, () => {
  if (!selectedBatchId.value) return
  const batch = strategyBatches.value.find(
    (item: any) => item.batch_id === selectedBatchId.value,
  )
  if (batch && Number(batch.source_version || 0) !== selectedVersion.value) {
    selectedBatchId.value = ''
    batchDetail.value = null
  }
})

/** Research ranks a run by its risk-adjusted return unless told otherwise. */
function bestOfVersion(runs: any[], version: number, metric = 'sharpe') {
  return (
    [...runs]
      .filter((run: any) => Number(run.source_version || 0) === version)
      .sort(
        (a: any, b: any) =>
          (b.metrics?.[metric] ?? -1e9) - (a.metrics?.[metric] ?? -1e9),
      )[0] || null
  )
}

function defaultBaseline(selected: any): string {
  const version = Number(selected?.source_version || 0)
  const pool = completedRuns.value.filter((run: any) => run.run_id !== selected?.run_id)
  const previous = [...new Set(pool.map((run: any) => Number(run.source_version || 0)))]
    .filter((value) => value > 0 && (version === 0 || value < version))
    .sort((a, b) => b - a)
  const pick = previous.length ? bestOfVersion(pool, previous[0]) : null
  const fallback =
    [...pool].sort(
      (a: any, b: any) => (b.metrics?.sharpe ?? -1e9) - (a.metrics?.sharpe ?? -1e9),
    )[0] || null
  return (pick || fallback)?.run_id || ''
}

let latestKnownId = ''

function autoBaselines(selected: any): string[] {
  const id = defaultBaseline(selected)
  return id ? [id] : []
}

function syncRunSelection() {
  if (!backtestRuns.value.length) {
    selectedRunId.value = ''
    baselineRunIds.value = []
    latestKnownId = ''
    return
  }
  const latest = completedRuns.value[0] || null
  const wasShowingLatest = !selectedRunId.value || selectedRunId.value === latestKnownId
  if (!backtestRuns.value.some((run: any) => run.run_id === selectedRunId.value)) {
    // A cold selection opens on the newest version's best run, not merely the
    // most recent run: a sweep's last combination is not the version.
    const newestVersion = latest ? Number(latest.source_version || 0) : 0
    const next = newestVersion
      ? bestOfVersion(completedRuns.value, newestVersion) || latest
      : latest || backtestRuns.value[0]
    selectedRunId.value = next?.run_id || ''
    baselinePinned.value = false
    baselineRunIds.value = autoBaselines(next)
  } else if (latest && wasShowingLatest && selectedRunId.value !== latest.run_id) {
    // A fresh run landed while the newest one was on screen: show it with its
    // previous-version baseline. A hand-picked older run stays put.
    selectedRunId.value = latest.run_id
    if (!baselinePinned.value) baselineRunIds.value = autoBaselines(latest)
  } else {
    const known = baselineRunIds.value.filter(
      id => id !== selectedRunId.value && backtestRuns.value.some((run: any) => run.run_id === id),
    )
    if (known.length !== baselineRunIds.value.length) baselineRunIds.value = known
    if (!baselineRunIds.value.length && !baselinePinned.value) {
      baselineRunIds.value = autoBaselines(selectedRun.value)
    }
  }
  latestKnownId = latest?.run_id || ''
}

async function ensureRunDetail(runId: string) {
  if (!runId || runDetails[runId]) return
  const id = selectedId.value
  runDetails[runId] = { equity: [], metrics: {} }
  try {
    const detail: any = await backtestApi.get(runId, 0, 1, 0, true)
    if (!alive.value || selectedId.value !== id) return
    runDetails[runId] = {
      equity: detail.equity || [],
      metrics: detail.run?.metrics || {},
    }
  } catch {
    if (alive.value && selectedId.value === id) delete runDetails[runId]
  }
}

/** A chip in the transcript opens the artifact it names, by the same URL a link uses. */
function openArtifact(artifact: { kind: 'run' | 'sweep'; id: string }) {
  if (!artifact?.id) return
  if (artifact.kind === 'run') {
    selectRun(artifact.id)
    openTab('overview')
    return
  }
  openTab('overview')
  void selectBatch(artifact.id)
}

const runNames = computed<Record<string, string>>(() =>
  Object.fromEntries(backtestRuns.value.map((run: any) => [run.run_id, run.name || run.run_id])),
)

function selectRun(runId: string) {
  selectedRunId.value = runId
  if (baselinePinned.value) {
    // A run cannot be its own baseline; drop it when it becomes the selection.
    if (baselineRunIds.value.includes(runId)) {
      baselineRunIds.value = baselineRunIds.value.filter(id => id !== runId)
    }
  } else {
    baselineRunIds.value = autoBaselines(selectedRun.value)
  }
  detailTab.value = 'overview'
}

function toggleBaseline(runId: string) {
  if (!runId || runId === selectedRunId.value) return
  if (baselineRunIds.value.includes(runId)) {
    baselineRunIds.value = baselineRunIds.value.filter(id => id !== runId)
  } else if (baselineRunIds.value.length < 3) {
    baselineRunIds.value = [...baselineRunIds.value, runId]
  } else {
    return
  }
  baselinePinned.value = true
}

function resetBaselines() {
  baselinePinned.value = false
  baselineRunIds.value = autoBaselines(selectedRun.value)
}

// ── Parameter research ──────────────────────────────────────────────────
const selectedBatchId = ref(queryBatch)
const batchDetail = ref<any | null>(null)
const batchLoading = ref(false)

async function selectBatch(batchId: string) {
  selectedBatchId.value = batchId
  batchDetail.value = null
  if (!batchId) return
  batchLoading.value = true
  try {
    const res: any = await backtestApi.batchDetail(batchId)
    if (!alive.value) return
    batchDetail.value = res
  } catch {
    batchDetail.value = null
  } finally {
    batchLoading.value = false
  }
}

/** "Compare top 3": the best run becomes the selection, the rest baselines. */
function compareTopRuns(ids: string[]) {
  if (!ids.length) return
  selectedRunId.value = ids[0]
  baselineRunIds.value = ids.slice(1, 3)
  baselinePinned.value = true
  detailTab.value = 'overview'
}

watch(backtestRuns, syncRunSelection)

/** Mirror the artifact (selected run, pinned baselines, sweep scope) into the URL. */
watch(
  [selectedRunId, baselineRunIds, selectedBatchId, row],
  () => {
    if (!row.value) return
    const next: Record<string, string> = {}
    for (const [key, value] of Object.entries(route.query)) {
      if (value === null || value === undefined) continue
      next[key] = String(value)
    }
    const put = (key: string, value: string) => {
      if (value) next[key] = value
      else delete next[key]
    }
    put('run', selectedRunId.value)
    put('with', baselinePinned.value && baselineRunIds.value.length ? baselineRunIds.value.join(',') : '')
    put('batch', selectedBatchId.value)
    const left = new URLSearchParams(next).toString()
    const right = new URLSearchParams(route.query as any).toString()
    if (left !== right) {
      lastWrittenQuery = left
      void router.replace({ query: next })
    }
  },
  { deep: true },
)

/** A link, the back button or a pasted URL re-opens the artifact it names. */
let lastWrittenQuery = ''
watch(
  () => new URLSearchParams(route.query as any).toString(),
  (current) => {
    if (!row.value || current === lastWrittenQuery) return
    const query = route.query
    const nextRun = String(query.run || '').trim()
    if (nextRun !== selectedRunId.value) {
      selectedRunId.value = nextRun
      if (!nextRun) return
    }
    const nextWith = String(query.with || '')
      .split(',')
      .map(value => value.trim())
      .filter(Boolean)
      .slice(0, 3)
    if (nextWith.join(',') !== baselineRunIds.value.join(',')) {
      baselineRunIds.value = nextWith
      baselinePinned.value = nextWith.length > 0
      if (!nextWith.length) syncRunSelection()
    }
    const nextBatch = String(query.batch || '').trim()
    if (nextBatch !== selectedBatchId.value) void selectBatch(nextBatch)
    const nextVersion = Number(query.version || 0)
    if (nextVersion && Number(viewingVersion.value?.version || 0) !== nextVersion) {
      void loadVersion(nextVersion, false)
    } else if (!nextVersion && viewingVersion.value) {
      viewingVersion.value = null
    }
  },
)

/** A link may pin a sweep: open it once the strategy is loaded. */
watch(
  row,
  (value) => {
    if (value && selectedBatchId.value && !batchDetail.value) void selectBatch(selectedBatchId.value)
  },
  { immediate: true },
)
watch(
  () => [selectedRunId.value, baselineRunIds.value.join('|')],
  async ([selected, baselines]) => {
    if (selected) {
      await ensureRunDetail(String(selected))
    }
    for (const id of String(baselines).split('|').filter(Boolean)) {
      void ensureRunDetail(id)
    }
  },
  { immediate: true },
)

watch(
  form,
  () => {
    if (!suppressDirty && showForm.value) formDirty.value = true
  },
  { deep: true },
)

watch(formDirty, (value) => setTabDirty(value))

watch(
  () => form.value.expression,
  () => {
    expressionValidation.value = null
  },
)

watch(detailTab, () => {
  void reloadActiveTab()
})

watch(detailTab, (tab) => {
  if (!isDraft.value) tabStore.setTab(props.strategyId, tab)
  if (!row.value || String(route.query.tab || '') === tab) return
  void router.replace({ query: { ...route.query, tab } })
}, { immediate: true })

watch(
  () => route.query.tab,
  (value) => {
    const raw = String(value || '')
    if (!row.value) return
    const tab = (raw === 'versions' ? 'code' : DETAIL_TABS.includes(raw as DetailTab) ? raw : 'overview') as DetailTab
    if (tab !== detailTab.value) openTab(tab)
  },
)

// ── Costs ────────────────────────────────────────────────────────────────

/** Costs follow the market: a forex/FX backtest must not pay stamp duty. */
function marketCost(key: string) {
  const defaults = marketsStore.costDefaults(key)
  return {
    commission_bps: Number(defaults.commission_bps ?? A_SHARE_COSTS.commission_bps),
    min_commission: Number(defaults.min_commission ?? A_SHARE_COSTS.min_commission),
    stamp_duty_bps: Number(defaults.stamp_duty_bps ?? A_SHARE_COSTS.stamp_duty_bps),
    slippage_bps: Number(defaults.slippage_bps ?? A_SHARE_COSTS.slippage_bps),
    borrow_bps: Number(defaults.borrow_bps ?? 0),
    financing_bps: Number(defaults.financing_bps ?? 0),
    stamp_duty_both_sides: Boolean(defaults.stamp_duty_both_sides ?? false),
  }
}

function blank(): StrategyBody {
  return {
    name: '',
    expression: '$close / Ref($close, 20) - 1',
    description: '',
    market: marketsStore.defaultMarket || 'cn_a',
    universe: marketsStore.defaultUniverse(marketsStore.defaultMarket),
    interval: '1d',
    direction: 'higher_is_long',
    rebalance: 'weekly',
    selection: { mode: 'top_n', top_n: 20, quantile: 0.2 },
    weighting: 'equal',
    constraints: { max_weight: 0.1, max_holdings: 50, min_amount: 0, max_sector_weight: 1, skip_limit_moved: true },
    cost_model: marketCost(marketsStore.defaultMarket || 'cn_a'),
    engine: 'expression',
    code: CODE_SAMPLE,
    factor_pool_id: '',
    factor_pool_version: 0,
    params: { lookback: 60 },
  }
}

// ── Form ─────────────────────────────────────────────────────────────────

function cancelForm() {
  if (formDirty.value && !window.confirm(t('Discard unsaved changes?'))) return
  formDirty.value = false
  showForm.value = false
  if (isDraft.value) emit('deleted', { id: props.strategyId })
}

function startCreate() {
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
  if (market) {
    form.value.market = market
    form.value.cost_model = marketCost(market)
  }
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

async function startEdit(source: StrategyRow) {
  suppressDirty = true
  const full = await fetchFull(source)
  if (!alive.value) return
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

function onMarketChange(event: Event) {
  const target = event.target as HTMLSelectElement | null
  const market = target?.value || form.value.market
  form.value.market = market
  form.value.universe = marketsStore.defaultUniverse(market)
  form.value.cost_model = marketCost(market)
  const intervals = marketsStore.intervalsFor(market)
  if (!intervals.includes(form.value.interval || '')) {
    form.value.interval = intervals.includes('1d') ? '1d' : intervals[0] || '1d'
  }
  if (form.value.engine === 'code') {
    validation.value = null
    validatedCode.value = ''
    validatedParams.value = ''
  }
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
    form.value.cost_model = marketCost(pool.market)
  } catch {
    // The form shows the pool selector; the user can pick another pool.
  }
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
    expressionValidation.value = {
      valid: false,
      errors: [{ message: e?.response?.data?.detail || t('Could not validate the expression') }],
    }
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

async function applyTemplate() {
  const item = templates.value.find((tpl) => tpl.key === templateKey.value)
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
    const saved: StrategyRow = res.strategy
    addToast(editing.value ? t('Strategy updated') : t('Strategy created'), 'success')
    formDirty.value = false
    showForm.value = false
    editing.value = null
    emit('saved', {
      id: saved.strategy_id,
      name: saved.strategy_name,
      origin: saved.origin || 'ui',
    })
    if (!isDraft.value && props.strategyId === saved.strategy_id) {
      row.value = saved
      await loadOverview(saved.strategy_id)
    }
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the strategy'), 'error')
  } finally {
    saving.value = false
  }
}

async function remove(source: StrategyRow) {
  let instanceCount = 0
  let versionCount = 0
  let running = 0
  let countsKnown = true
  try {
    const [instRes, verRes] = await Promise.all([
      strategiesApi.instances(source.strategy_id),
      strategiesApi.versions(source.strategy_id, 500),
    ])
    const instanceList = ((instRes as any).instances || []) as StrategyInstance[]
    instanceCount = instanceList.length
    running = instanceList.filter((item) => item.status === 'running').length
    versionCount = ((verRes as any).versions || []).length
  } catch {
    countsKnown = false
  }
  if (running) {
    addToast(
      t('This strategy has {n} running instance(s). Stop them before deleting.', { n: running }),
      'error',
    )
    return
  }
  const message = countsKnown
    ? t(
        'Delete strategy "{name}"? {instances} instance(s) will be deleted with it; {versions} source version(s) remain in history.',
        { name: source.strategy_name, instances: instanceCount, versions: versionCount },
      )
    : t('Delete strategy "{name}"?', { name: source.strategy_name })
  if (!window.confirm(message)) return
  try {
    await strategiesApi.remove(source.strategy_id)
    addToast(t('Strategy deleted'), 'success')
    emit('deleted', { id: source.strategy_id })
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the strategy'), 'error')
  }
}

// ── Data ─────────────────────────────────────────────────────────────────

async function fetchFull(source: StrategyRow): Promise<StrategyRow> {
  if (source.code !== undefined) return source
  try {
    const res: any = await strategiesApi.get(source.strategy_id)
    return res.strategy || source
  } catch {
    return source
  }
}

async function load() {
  if (isDraft.value) {
    startCreate()
    return
  }
  loading.value = true
  loadError.value = ''
  try {
    const res: any = await strategiesApi.get(props.strategyId)
    if (!alive.value) return
    const loaded: StrategyRow | null = res.strategy || null
    if (!loaded) {
      loadError.value = t('Strategy not found')
      return
    }
    row.value = loaded
    document.title = `${loaded.strategy_name || loaded.strategy_id} · AlphaForge`
    emit('renamed', { id: loaded.strategy_id, name: loaded.strategy_name })
    await loadOverview(loaded.strategy_id)
    if (!alive.value) return
    const version = Number(route.query.version || 0)
    if (version) {
      openTab('code')
      await loadVersion(version, false)
    } else if (route.query.instance) {
      openTab('instances')
    }
  } catch (e: any) {
    loadError.value = e?.response?.data?.detail || t('Failed to load strategies')
  } finally {
    loading.value = false
  }
}

/** Fill the overview dashboard without switching the active tab. */
async function loadOverview(id = selectedId.value) {
  if (!id) return
  const [inst, vers, logs, runs, batches] = await Promise.allSettled([
    strategiesApi.instances(id),
    strategiesApi.versions(id),
    strategiesApi.logs(id),
    backtestApi.runs(200, id),
    backtestApi.batches(200),
  ])
  if (!alive.value || selectedId.value !== id) return
  if (inst.status === 'fulfilled') instanceRows.value = (inst.value as any).instances || []
  if (vers.status === 'fulfilled') {
    versionsList.value = (vers.value as any).versions || []
    if (!instanceForm.value.source_version && versionsList.value.length) {
      instanceForm.value.source_version = versionsList.value[0].version
    }
  }
  if (logs.status === 'fulfilled') logsList.value = (logs.value as any).logs || []
  if (runs.status === 'fulfilled') {
    // The selection watcher loads the equity of the selected/baseline runs.
    backtestRuns.value = (runs.value as any).runs || []
  }
  if (batches.status === 'fulfilled') {
    strategyBatches.value = ((batches.value as any).batches || []).filter(
      (batch: any) =>
        String(batch.params?.strategy_id || '') === id
        // A batch whose jobs never made it (an aborted enqueue) has nothing to
        // research; keep pending sweeps, drop the empty shells.
        && Number(batch.total || 0) > 0
        && (
          Number(batch.queued || 0)
          + Number(batch.running || 0)
          + Number(batch.completed || 0)
          + Number(batch.failed || 0)
        ) > 0,
    )
  }
  void loadBacktestJobs(id)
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

async function loadTemplates() {
  try {
    const res: any = await strategiesApi.templates()
    templates.value = res.templates || []
  } catch {
    templates.value = []
  }
}

async function loadInstances() {
  if (!row.value) return
  try {
    const [res] = await Promise.all([strategiesApi.instances(row.value.strategy_id), loadAccounts()])
    instanceRows.value = (res as any).instances || []
    openTab('instances')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load instances'), 'error')
  }
}

async function loadVersions() {
  if (!row.value) return
  try {
    const res: any = await strategiesApi.versions(row.value.strategy_id)
    versionsList.value = res.versions || []
    if (!instanceForm.value.source_version && versionsList.value.length) {
      instanceForm.value.source_version = versionsList.value[0].version
    }
    openTab('code')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load versions'), 'error')
  }
}

async function loadBacktestRuns() {
  if (!row.value) return
  try {
    const res: any = await backtestApi.runs(200, row.value.strategy_id)
    backtestRuns.value = res.runs || []
  } catch {
    backtestRuns.value = []
  }
}

async function loadContract() {
  try {
    contractDoc.value = await strategiesApi.contract()
    showContract.value = true
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load the contract'), 'error')
  }
}

function reloadActiveTab() {
  if (detailTab.value === 'instances') return loadInstances()
  if (detailTab.value === 'backtest') return loadBacktestRuns()
  return Promise.resolve()
}

// ── Versions ─────────────────────────────────────────────────────────────

async function restoreVersion(version: number) {
  if (!row.value) return
  if (!window.confirm(t('Restore version {version}?', { version }))) return
  try {
    await strategiesApi.restoreVersion(row.value.strategy_id, version)
    viewingVersion.value = null
    await load()
    await loadVersions()
    addToast(t('Restored v{version}', { version }), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not restore the version'), 'error')
  }
}

async function loadVersion(version: number, sync = true) {
  if (!row.value) return
  try {
    const res: any = await strategiesApi.version(row.value.strategy_id, version)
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

// ── Preview and backtests ────────────────────────────────────────────────

async function runPreview() {
  if (!row.value) return
  const id = row.value.strategy_id
  previewing.value = true
  try {
    const result = (await strategiesApi.preview(id, { top: 100 })) as any
    if (!alive.value || row.value?.strategy_id !== id) return
    if (result?.job_id) {
      const payload = await waitForPreview(id, String(result.job_id))
      if (!alive.value || row.value?.strategy_id !== id) return
      preview.value = payload
    } else {
      preview.value = result
    }
    detailTab.value = 'overview'
  } catch (e: any) {
    if (row.value?.strategy_id === id) preview.value = null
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
    await new Promise((resolve) => window.setTimeout(resolve, 1000))
    if (!alive.value || row.value?.strategy_id !== id) throw new Error(t('Preview was cancelled'))
  }
  throw new Error(t('Preview timed out'))
}

async function runBacktest(strategyId: string) {
  if (!strategyId || backtestBusy.value) return
  backtestBusy.value = true
  try {
    await backtestApi.run({ strategy_id: strategyId })
    addToast(t('Backtest queued'), 'success')
    await loadBacktestJobs(strategyId)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not queue the backtest'), 'error')
  } finally {
    backtestBusy.value = false
  }
}

async function loadBacktestJobs(id = selectedId.value) {
  if (!id) {
    backtestJobs.value = []
    return
  }
  try {
    const res: any = await backtestApi.jobs(50, id)
    if (!alive.value || selectedId.value !== id) return
    const hadActive = backtestJobs.value.length > 0
    backtestJobs.value = (res.jobs || []).filter(
      (job: any) => job.status === 'queued' || job.status === 'running',
    )
    if (hadActive && !backtestJobs.value.length) await loadOverview(id)
  } catch {
    backtestJobs.value = []
  }
}

async function cancelBacktestJob(job: any) {
  try {
    await backtestApi.cancel(job.id)
    addToast(t('Cancellation requested'), 'info')
    await loadBacktestJobs()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not cancel the run'), 'error')
  }
}

function openSweep(strategyId: string) {
  void router.push({ path: '/strategies/results', query: { strategy: strategyId, sweep: '1' } })
}

// ── Instances ────────────────────────────────────────────────────────────

async function createInstance() {
  if (!row.value || !instanceForm.value.name.trim()) {
    addToast(t('Give the instance a name'), 'error')
    return
  }
  if (instanceForm.value.execution_mode === 'paper' && !instanceForm.value.account_id.trim()) {
    addToast(t('Paper instances need an account. Pick one (create an account in Trading).'), 'error')
    return
  }
  try {
    const created: any = await strategiesApi.createInstance(row.value.strategy_id, {
      name: instanceForm.value.name,
      execution_mode: instanceForm.value.execution_mode,
      account_id: instanceForm.value.account_id,
      source_version: instanceForm.value.source_version,
      status: instanceForm.value.status,
      config: { schedule_time: instanceForm.value.schedule_time },
      market: row.value.market,
      universe: row.value.universe,
      interval: row.value.interval,
    })
    addToast(t('Instance deployed'), 'success')
    instanceForm.value.name = ''
    const instanceId = created?.instance?.instance_id || ''
    if (instanceId) {
      await router.push({
        path: '/trading',
        query: { view: 'instances', instance: instanceId, mode: 'paper' },
      })
      return
    }
    await loadInstances()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not deploy the instance'), 'error')
  }
}

async function deployRun(runId: string) {
  const run = backtestRuns.value.find((item: any) => item.run_id === runId)
  if (!run || run.status !== 'completed') {
    addToast(t('Only a completed run can be deployed'), 'error')
    return
  }
  if (!accounts.value.length) await loadAccounts()
  const account = accounts.value.find(
    item => item.mode === 'paper' && item.status === 'active' && !item.instance_id,
  )
  const autoStart = Boolean(account) && String(run.interval || '1d') === '1d'
  try {
    const res: any = await backtestApi.deploy(runId, {
      name: `${run.name || run.run_id} (paper)`,
      account_id: account?.account_id || '',
      status: autoStart ? 'running' : 'stopped',
    })
    const instance = res?.instance || {}
    addToast(
      autoStart
        ? t('Deployed and started: {name}', { name: instance.name || runId })
        : t('Deployed: {name}. Bind a paper account in Deployments to run it.', {
            name: instance.name || runId,
          }),
      'success',
    )
    await loadInstances()
    openTab('instances')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not deploy this run'), 'error')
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
  void router.push({
    path: '/trading',
    query: { view: 'instances', instance: instance.instance_id, mode: 'paper' },
  })
}

async function backtestInstance(instance: StrategyInstance) {
  try {
    await backtestApi.run({ instance_id: instance.instance_id, name: instance.name })
    addToast(t('Backtest queued'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not queue the backtest'), 'error')
  }
}

// ── Realtime ─────────────────────────────────────────────────────────────

let unsubscribeJobs: (() => void) | null = null
let unsubscribeRuns: (() => void) | null = null
let unsubscribeEvents: (() => void) | null = null
let fallbackTimer: number | undefined

/** Another writer (the assistant, an external agent) appended a version. */
async function refreshAfterSave() {
  if (isDraft.value) return
  try {
    const res: any = await strategiesApi.get(props.strategyId)
    if (!alive.value) return
    const loaded: StrategyRow | null = res.strategy || null
    if (loaded) {
      row.value = loaded
      emit('renamed', { id: loaded.strategy_id, name: loaded.strategy_name })
    }
  } catch {
    // Keep the row we have; the overview refresh below still runs.
  }
  await loadOverview(props.strategyId)
  if (detailTab.value === 'backtest') await loadBacktestRuns()
}

function applyJobEvent(event: any) {
  const id = selectedId.value
  if (!id || event.job_type !== 'backtest' || event.factor_name !== id) return
  const active = event.status === 'queued' || event.status === 'running'
  const index = backtestJobs.value.findIndex((job: any) => job.id === event.id)
  if (active && index >= 0) {
    backtestJobs.value[index] = {
      ...backtestJobs.value[index],
      status: event.status,
      progress: event.progress,
    }
    return
  }
  if (active || index >= 0) void loadBacktestJobs(id)
}

onMounted(async () => {
  await marketsStore.load()
  await Promise.all([loadTemplates(), loadAccounts()])
  await load()
  unsubscribeJobs = onRealtime('job', debounce(applyJobEvent, 300))
  unsubscribeRuns = onRealtime(
    'run',
    debounce((event: any) => {
      if (event.strategy_id !== selectedId.value) return
      void loadOverview(event.strategy_id)
      if (detailTab.value === 'backtest') void loadBacktestRuns()
    }, 500),
  )
  unsubscribeEvents = onRealtime(
    'event',
    debounce((event: any) => {
      if (event.name !== 'strategy.saved') return
      if (event.strategy_id !== props.strategyId) return
      void refreshAfterSave()
    }, 400),
  )

  // If the push channel drops, keep the job line honest until it reconnects.
  watch(realtimeConnected, (connected) => {
    if (fallbackTimer) {
      window.clearInterval(fallbackTimer)
      fallbackTimer = undefined
    }
    if (connected) return
    fallbackTimer = window.setInterval(() => {
      if (selectedId.value) void loadBacktestJobs(selectedId.value)
    }, 5000)
  })
})

onUnmounted(() => {
  alive.value = false
  setTabDirty(false)
  unsubscribeJobs?.()
  unsubscribeJobs = null
  unsubscribeRuns?.()
  unsubscribeRuns = null
  unsubscribeEvents?.()
  unsubscribeEvents = null
  if (fallbackTimer) window.clearInterval(fallbackTimer)
  fallbackTimer = undefined
})

defineExpose({
  /** True when the current tab may be left (asks about an unsaved form). */
  isDirty: () => formDirty.value,
  reload: () => load(),
})
</script>

<template>
  <div class="strategy-workbench">
    <div class="sw-main">
      <div v-if="loadError" class="card strategy-canvas-empty">
        <h3>{{ loadError }}</h3>
        <p class="sub">{{ t('Pick a strategy from the browser to see its overview, backtests, source and deployments without leaving the list.') }}</p>
      </div>

      <div v-else-if="showForm" class="card strategy-canvas">
        <StrategyFormPanel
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
          :intervals="marketsStore.intervalsFor(form.market)"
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
      </div>

      <template v-else-if="row">
        <Teleport to="#af-artifact-head">
          <div class="artifact-head">
            <div class="head-tabs">
              <button
                v-for="tab in openTabs"
                :key="tab"
                class="head-tab"
                :class="{ active: detailTab === tab }"
                :title="tab === 'overview' ? row.strategy_name : undefined"
                @click="detailTab = tab"
              >
                <span class="head-tab-label">{{ tabLabel(tab) }}</span>
                <span
                  v-if="tab !== 'overview'"
                  class="head-tab-close"
                  role="button"
                  :aria-label="t('Close')"
                  @click.stop="closeTab(tab)"
                >×</span>
              </button>
            </div>
            <div class="head-add">
              <button
                class="head-add-btn"
                :title="t('Add a view')"
                :aria-label="t('Add a view')"
                :aria-expanded="addMenu"
                @click="addMenu = !addMenu"
              >+</button>
              <div v-if="addMenu" class="head-add-backdrop" @click="addMenu = false"></div>
              <div v-if="addMenu" class="head-add-menu">
                <button
                  v-for="view in ADDABLE_VIEWS"
                  :key="view"
                  :class="{ current: openTabs.includes(view) }"
                  @click="addMenu = false; openTab(view)"
                >{{ t(TAB_LABELS[view]) }}</button>
              </div>
            </div>
            <div v-if="backtestJobs.length" class="artifact-job">
              <span class="badge blue">{{ t(backtestJobs[0].status) }}</span>
              <div class="artifact-job-bar">
                <div :style="{ width: `${backtestJobs[0].progress || 0}%` }"></div>
              </div>
              <span class="sub">{{ backtestJobs[0].progress || 0 }}%</span>
              <button class="btn btn-xs" @click="openTab('backtest')">{{ t('View') }}</button>
            </div>
          </div>
        </Teleport>

        <StrategyCanvas
          v-if="detailTab === 'overview'"
          :strategy="row"
          :strategies="strategies || []"
          :selected-strategy-id="selectedStrategyId || strategyId"
          @select-strategy="emit('select-strategy', $event)"
          @create-strategy="emit('create-strategy')"
          :versions="versionsList"
          :runs="backtestRuns"
          :batches="strategyBatches"
          :version-batches="versionBatches"
          :instances="instanceRows"
          :accounts="accounts"
          :instance-form="instanceForm"
          :focus-instance="String(route.query.instance || '')"
          :create-instance="createInstance"
          :backtest-instance="backtestInstance"
          :open-trading-instance="openTradingInstance"
          :selected-run="selectedRun"
          :selected-metrics="selectedMetrics"
          :selected-equity="selectedEquity"
          :selected-run-id="selectedRunId"
          :baseline-runs="baselineRuns"
          :baseline-equities="baselineEquities"
          :baseline-run-ids="baselineRunIds"
          :viewing-version="viewingVersion"
          :selected-batch-id="selectedBatchId"
          :batch-detail="batchDetail"
          :batch-loading="batchLoading"
          :version="selectedVersion"
          :latest-version="latestVersion"
          :logs="logsList"
          :preview="preview"
          :previewing="previewing"
          :backtest-busy="backtestBusy"
          @select-run="selectRun"
          @toggle-baseline="toggleBaseline"
          @view-version="loadVersion"
          @restore-version="restoreVersion"
          @contract="loadContract"
          @select-batch="selectBatch"
          @compare-runs="compareTopRuns"
          @sweep="openSweep(row.strategy_id)"
          @edit="startEdit(row)"
          @delete="remove(row)"
          @preview="runPreview"
          @run="runBacktest(row.strategy_id)"
          @tab="openTab($event as DetailTab)"
        />

        <StrategySourceTab
          v-else-if="detailTab === 'code'"
          :strategy="row"
          :runs="backtestRuns"
          :versions="versionsList"
          :viewing-version="viewingVersion"
          @view="viewVersion"
          @restore="restoreVersion"
          @close="closeVersion"
          @contract="loadContract"
        />

        <StrategyInstancesTab
          v-else-if="detailTab === 'instances'"
          :instance-form="instanceForm"
          :accounts="accounts"
          :instances="instanceRows"
          :versions="versionsList"
          :focus-instance="String(route.query.instance || '')"
          :create-instance="createInstance"
          :backtest="backtestInstance"
          :open-trading="openTradingInstance"
        />

        <StrategyBacktestsTab
          v-else-if="detailTab === 'backtest'"
          :runs="backtestRuns"
          :batches="strategyBatches"
          :jobs="backtestJobs"
          :strategy-id="row.strategy_id"
          :focus-run="focusRun"
          :selected-run-id="selectedRunId"
          @sweep="openSweep(row.strategy_id)"
          @cancel-job="cancelBacktestJob"
          @select-run="selectRun"
          @compare="compareTopRuns"
          @deploy="deployRun"
        />

        <template v-if="showContract && contractDoc">
          <div class="form-title">{{ t('Authoring contract') }}</div>
          <pre class="contract mono">{{ JSON.stringify(contractDoc, null, 2) }}</pre>
        </template>
      </template>

      <div v-else-if="loading" class="card strategy-canvas-empty">
        <span class="sub">{{ t('Loading…') }}</span>
      </div>
    </div>

    <TabAssistantPanel
      v-if="!isDraft"
      :scope="assistantScope"
      :title="t('Research assistant')"
      :name="row?.strategy_name || ''"
      :seeding="versionsList.length <= 1"
      :artifact-names="runNames"
      @open-run="openRunFromAssistant"
      @open-artifact="openArtifact"
    />
  </div>
</template>

<style scoped>
.strategy-workbench {
  display: flex;
  align-items: stretch;
  gap: 10px;
  min-width: 0;
  flex: 1;
  min-height: 0;
}
.sw-main {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  min-height: 0;
  flex: 1;
}
/* The title bar is a flat strip of view labels, the way the DeepSeek harness
   does it: no boxes, no rules — the open view is the bold accent label. */
.artifact-head {
  flex-wrap: nowrap;
  align-items: stretch;
  gap: 0;
  padding: 0 0 0 8px;
}
.head-tabs {
  display: flex;
  align-items: stretch;
  gap: 2px;
  min-width: 0;
  flex: 0 1 auto;
  height: 100%;
  overflow: hidden;
}
.head-tab {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex: 0 1 auto;
  min-width: 0;
  max-width: 240px;
  height: 100%;
  padding: 0 14px;
  border: none;
  border-radius: 0;
  background: transparent;
  color: var(--text2);
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
}
.head-tab:hover { color: var(--text); }
.head-tab.active { color: var(--primary); font-weight: 650; }
.head-tab-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
.head-tab-close {
  display: inline-grid;
  place-items: center;
  width: 15px;
  height: 15px;
  margin-left: auto;
  border-radius: 3px;
  font-size: 12px;
  line-height: 1;
  color: inherit;
  opacity: 0;
}
.head-tab:hover .head-tab-close,
.head-tab.active .head-tab-close { opacity: 0.5; }
.head-tab-close:hover { opacity: 1; background: var(--hover); }
.head-add { position: relative; flex: none; display: flex; align-items: center; padding: 0 4px; }
.head-add-btn {
  width: 26px;
  height: 26px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--text2);
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
}
.head-add-btn:hover { background: var(--hover); color: var(--text); }
.head-add-backdrop { position: fixed; inset: 0; z-index: 30; }
.head-add-menu {
  position: absolute;
  top: calc(100% + 2px);
  left: 0;
  z-index: 31;
  min-width: 140px;
  padding: 4px;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 8px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);
}
.head-add-menu button {
  display: block;
  width: 100%;
  padding: 6px 8px;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--text);
  font-size: 11.5px;
  text-align: left;
  cursor: pointer;
  white-space: nowrap;
}
.head-add-menu button:hover { background: var(--hover); }
.head-add-menu button.current { color: var(--primary); }
.artifact-job { position: relative; margin-left: auto; align-self: center; padding-right: 6px; }
/* The artifact header itself (.artifact-*) is a shell primitive; only the
   in-head job strip is specific to a strategy. */
@media (max-width: 900px) {
  .strategy-workbench { flex-direction: column; }
}
</style>
