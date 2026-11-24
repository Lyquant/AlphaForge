<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AfModal from '../../components/AfModal.vue'
import MarketPicker from '../../components/MarketPicker.vue'
import { indicatorsApi } from '../../services/indicators'
import { jobsApi } from '../../services/jobs'
import { marketsApi } from '../../services/markets'
import { t } from '../../i18n'
import { useToast } from '../../stores/toast'
import { useMarketsStore } from '../../stores/markets'
import { useResearchStore } from '../../stores/research'
import TablePager from '../../components/TablePager.vue'
import IndicatorsAlertsPanel from '../../components/indicators/IndicatorsAlertsPanel.vue'
import IndicatorsLibrary from '../../components/indicators/IndicatorsLibrary.vue'
import IndicatorsLibraryDialog from '../../components/indicators/IndicatorsLibraryDialog.vue'
import PythonIndicatorScripts from '../../components/indicators/PythonIndicatorScripts.vue'
import TradingViewLibrary from '../../components/indicators/TradingViewLibrary.vue'
import IndicatorSettingsDialog from '../../components/indicators/IndicatorSettingsDialog.vue'
import ChartStrategyTester from '../../components/indicators/ChartStrategyTester.vue'
import IndicatorsCreateModal from '../../components/indicators/IndicatorsCreateModal.vue'
import { backtestApi } from '../../services/backtest'
import type {
  ActiveIndicator,
  ChartStrategy,
  IndicatorDef,
  IndicatorSymbol,
  SavedChartStrategy,
} from '../../types'

const { addToast } = useToast()
const marketsStore = useMarketsStore()
const research = useResearchStore()
const route = useRoute()
const router = useRouter()

const PALETTE = ['#3b82f6', '#f59e0b', '#8b5cf6', '#10b981', '#ef4444', '#06b6d4']

const catalog = ref<IndicatorDef[]>([])
const categories = ref<{ key: string; label: string }[]>([])
const customRows = ref<IndicatorDef[]>([])
const customTotal = ref(0)
const customQuery = ref('')
const customPage = ref(1)
const customPageSize = ref(25)
const customLoading = ref(false)
const libraryTab = ref<'builtin' | 'custom'>('builtin')
let customTimer: number | undefined
const LAYOUT_KEY = '{{SECRET_vpqtu9wv}}'
const activeIndicators = ref<ActiveIndicator[]>([])
const chartStrategies = ref<ChartStrategy[]>([])
const strategyRunState = ref<Record<string, { busy: boolean; progress: number; error: string }>>({})
const savedStrategyRefs = ref<SavedChartStrategy[]>([])
const showLibrary = ref(false)
const pickerTab = ref<'all' | 'indicators' | 'custom' | 'strategies'>('all')
const settingsId = ref('')
const testerCollapsed = ref(false)
const STRATEGY_PALETTE = ['#0ea5e9', '#f97316', '#a855f7', '#14b8a6', '#e11d48', '#84cc16']
let strategySeq = 0
let strategySymbol = ''
const focusedId = ref('')
const activeKey = ref('')
const params = ref<Record<string, number>>({})
let instanceSeq = 0

const market = ref(String(route.query.market || research.market || 'cn_a'))
const interval = ref(String(route.query.interval || '1d'))
const indicatorUniverse = ref('all')
const placeholders: Record<string, string> = {
  cn_a: '600000.SH',
  us: 'AAPL',
  hk: '00700.HK',
  crypto: 'BTC/USDT',
  forex: 'EURUSD',
  futures: 'GC00Y',
}
const symbolInput = ref(String(route.query.symbol || placeholders[market.value] || ''))

watch(market, (key) => {
  research.apply({ market: key })
  if (String(route.query.market || '') !== key) {
    void router.replace({ query: { ...route.query, market: key } })
  }
  const allowed = marketsStore.intervalsFor(key)
  if (!allowed.includes(interval.value)) interval.value = allowed[0] || '1d'
  selectedSymbol.value = null
  symbolInput.value = placeholders[key] || ''
  if (route.query.symbol) {
    void router.replace({ query: { ...route.query, market: key, symbol: undefined } })
  }
  chartData.value = null
  results.value = {}
  symbolOptions.value = []
  symbolOpen.value = false
  strategySymbol = ''
  closeReplay()
  startLiveQuote()
  // Reload rather than leaving the chart blank: the placeholder is the market's
  // default instrument, and the user can type another one at any time.
  queueLoad(0)
})
const symbolQuery = ref('')
const symbolOptions = ref<IndicatorSymbol[]>([])
const symbolOpen = ref(false)
const selectedSymbol = ref<IndicatorSymbol | null>(null)


const showCreate = ref(false)
const saving = ref(false)
const createError = ref('')
const draft = ref({ name: '', formula: 'EMA(CLOSE,12)-EMA(CLOSE,26)', panel: 'subpanel', description: '' })

const chartData = ref<any>(null)
const chartCard = ref<HTMLElement | null>(null)
const showAlerts = ref(false)
const replayMode = ref(false)
const replayPlaying = ref(false)
const replayPicking = ref(false)
const replayIndex = ref(0)
const replaySpeed = ref(400)
let replayTimer: ReturnType<typeof setInterval> | null = null
const replayDates = computed<string[]>(() => chartData.value?.dates || [])
const replayDate = computed(() => replayDates.value[replayIndex.value] || '')
const replayIsIntraday = computed(() => interval.value !== '1d' && interval.value !== '1w')
function replayInput(value: string) {
  if (!value) return ''
  return replayIsIntraday.value ? value.replace(' ', 'T') : value.slice(0, 10)
}
const liveQuote = ref<any>(null)
const liveError = ref('')
const liveLoading = ref(false)
const liveEnabled = ref(true)
let liveTimer: number | undefined
let quoteSeq = 0
const quoteChange = computed<number | null>(() => {
  const value = liveQuote.value?.change_pct
  return value === null || value === undefined ? null : Number(value)
})
const quotePrice = computed<number | null>(() => {
  const value = liveQuote.value?.price
  return value === null || value === undefined ? null : Number(value)
})
const liveFactor = computed(() => {
  const factors = (chartData.value?.bars?.factor || []) as (number | null)[]
  for (let index = factors.length - 1; index >= 0; index -= 1) {
    const value = Number(factors[index])
    if (Number.isFinite(value) && value > 0) return value
  }
  return 1
})
const liveAdjustedPrice = computed<number | null>(() =>
  quotePrice.value === null ? null : quotePrice.value * liveFactor.value,
)
const quoteTime = computed(() => {
  const stamp = Number(liveQuote.value?.as_of || 0)
  if (!stamp) return ''
  const ms = stamp > 1e12 ? stamp : stamp * 1000
  return new Date(ms).toLocaleTimeString()
})
const STEP_MINUTES: Record<string, number> = {
  '1m': 1,
  '5m': 5,
  '15m': 15,
  '30m': 30,
  '1H': 60,
  '4H': 240,
}
const intradayStep = computed(() => STEP_MINUTES[interval.value] || 0)
const marketTimeZone = computed(
  () => marketsStore.markets.find(item => item.market === market.value)?.timezone || 'UTC',
)
let pendingZoom: { start: number; end: number } | null = null
const results = ref<Record<string, any>>({})
const loading = ref(false)
const catalogLoading = ref(false)
const catalogError = ref('')
const chartEl = ref<HTMLElement | null>(null)
const alertsList = ref<any[]>([])
const alertEvents = ref<any[]>([])
const alertEventTotal = ref(0)
const alertForm = ref({
  indicator_key: 'rsi',
  scope: 'symbol' as 'symbol' | 'universe',
  universe: '',
  output: 'rsi',
  operator: 'above',
  threshold: 70,
  output2: '',
  operator2: 'above',
  threshold2: 0,
  logic: 'and' as 'and' | 'or',
  interval_seconds: 300,
})
const versionsList = ref<any[]>([])
const versionFormula = ref('')
const versionNote = ref('')
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null

const pageTitle = 'Chart'
const showIndicatorLibrary = ref(false)
const showTradingView = ref(false)

const active = computed(
  () =>
    catalog.value.find(i => i.key === activeKey.value) ||
    customRows.value.find(i => i.key === activeKey.value) ||
    null
)
const alertIndicator = computed(() => catalog.value.find(i => i.key === alertForm.value.indicator_key) || null)
const alertOutputs = computed(() => alertIndicator.value?.outputs || [])
const categoryLabel = (key: string) => t(categories.value.find(c => c.key === key)?.label || key)
const legendMenuId = ref('')

function instanceValues(instance: ActiveIndicator) {
  const row = results.value[instance.id]
  if (!row?.series) return []
  const out: { output: string; text: string; color: string }[] = []
  for (const [output, series] of Object.entries(
    row.series as Record<string, (number | null)[]>,
  )) {
    const values = series || []
    const last_index = replayMode.value
      ? Math.min(replayIndex.value, values.length - 1)
      : values.length - 1
    let last: number | null = null
    for (let index = last_index; index >= 0; index -= 1) {
      if (values[index] !== null && values[index] !== undefined) {
        last = values[index]
        break
      }
    }
    out.push({
      output,
      text: formatInstanceValue(last, instance),
      color: instance.outputColors?.[output] || instance.color,
    })
  }
  return out
}

function toggleLegendMenu(id: string) {
  legendMenuId.value = legendMenuId.value === id ? '' : id
}

function openIndicatorSettings(id: string) {
  focusIndicator(id)
  settingsId.value = id
  legendMenuId.value = ''
}

function legendMove(id: string, delta: number) {
  moveIndicator(id, delta)
  legendMenuId.value = ''
}

function legendRemoveIndicator(id: string) {
  removeIndicator(id)
  legendMenuId.value = ''
}

function legendOpenStrategy(id: string) {
  legendMenuId.value = ''
  openStrategy(id)
}

function legendRemoveStrategy(id: string) {
  removeStrategy(id)
  legendMenuId.value = ''
}

function strategyReturn(strategy: ChartStrategy) {
  const value = strategy.metrics?.total_return
  return value === null || value === undefined ? '—' : `${(Number(value) * 100).toFixed(1)}%`
}

function marketLabel() {
  return marketsStore.markets.find(row => row.market === market.value)?.label || market.value
}

function paramsLabel(instance: ActiveIndicator) {
  const keys = Object.keys(instance.params || {})
  return keys.length ? `(${keys.map(key => instance.params[key]).join(',')})` : ''
}

function instanceLabel(instance: ActiveIndicator) {
  const keys = Object.keys(instance.params || {})
  return keys.length
    ? keys.map(key => `${key}=${instance.params[key]}`).join(', ')
    : ''
}

function hiddenHere(instance: ActiveIndicator) {
  return Boolean(instance.timeframes?.length) && !instance.timeframes?.includes(interval.value)
}

function instanceOnInterval(instance: ActiveIndicator) {
  return !instance.timeframes?.length || Boolean(instance.timeframes.includes(interval.value))
}

function formatInstanceValue(value: number | null, instance: ActiveIndicator) {
  if (value === null || value === undefined) return '—'
  return value.toFixed(instance.precision ?? 3)
}

function defaultsFor(def: any) {
  const next: Record<string, number> = {}
  for (const p of def?.params || []) next[p.name] = p.default
  return next
}

function defFor(key: string) {
  return catalog.value.find(i => i.key === key) || customRows.value.find(i => i.key === key) || null
}

function makeInstance(def: any, preset?: Record<string, number>, panel?: string): ActiveIndicator {
  const index = activeIndicators.value.length
  return {
    id: `${def.key}-${Date.now()}-${++instanceSeq}`,
    key: def.key,
    params: { ...defaultsFor(def), ...(preset || {}) },
    color: PALETTE[index % PALETTE.length],
    visible: true,
    panel: (panel === 'overlay' || panel === 'subpanel' ? panel : def.panel) as 'overlay' | 'subpanel',
    lineWidth: 2,
    lineStyle: 'solid',
    opacity: 1,
    precision: null,
    timeframes: [],
    outputColors: {},
  }
}

function defaultLayout(): ActiveIndicator[] {
  const out: ActiveIndicator[] = []
  const ma = defFor('ma')
  const macd = defFor('macd')
  if (ma) out.push(makeInstance(ma, { window: 20 }))
  if (macd) out.push(makeInstance(macd, {}))
  return out
}

function normalizeInstance(item: any, index: number): ActiveIndicator | null {
  if (!item?.key) return null
  const def = defFor(String(item.key))
  if (!def) return null
  const width = Number(item.lineWidth)
  const opacity = Number(item.opacity)
  const precision = item.precision
  return {
    id: String(item.id || `${item.key}-${Date.now()}-${++instanceSeq}`),
    key: String(item.key),
    params: { ...defaultsFor(def), ...(item.params || {}) },
    color: String(item.color || PALETTE[index % PALETTE.length]),
    visible: item.visible !== false,
    panel: (item.panel === 'overlay' || item.panel === 'subpanel'
      ? item.panel
      : def?.panel || 'subpanel') as 'overlay' | 'subpanel',
    lineWidth: [1, 2, 3, 4].includes(width) ? width : 2,
    lineStyle: ['solid', 'dashed', 'dotted'].includes(item.lineStyle) ? item.lineStyle : 'solid',
    opacity: Number.isFinite(opacity) ? Math.min(1, Math.max(0.2, opacity)) : 1,
    precision:
      precision === null || precision === undefined
        ? null
        : Math.min(6, Math.max(0, Math.round(Number(precision) || 0))),
    timeframes: Array.isArray(item.timeframes)
      ? item.timeframes.map((value: unknown) => String(value)).filter(Boolean)
      : [],
    outputColors:
      item.outputColors && typeof item.outputColors === 'object'
        ? { ...(item.outputColors as Record<string, string>) }
        : {},
  }
}

function loadLayout() {
  try {
    const raw = JSON.parse(localStorage.getItem(LAYOUT_KEY) || 'null')
    const rawIndicators = Array.isArray(raw) ? raw : Array.isArray(raw?.indicators) ? raw.indicators : []
    activeIndicators.value = rawIndicators
      .map((item: any, index: number) => normalizeInstance(item, index))
      .filter((item: ActiveIndicator | null): item is ActiveIndicator => Boolean(item))
    savedStrategyRefs.value = Array.isArray(raw?.strategies)
      ? raw.strategies.filter((item: any) => item?.runId)
      : []
  } catch {
    // A corrupted layout falls back to the default pair.
  }
  if (!activeIndicators.value.length) activeIndicators.value = defaultLayout()
  focusedId.value = activeIndicators.value[0]?.id || ''
  syncFocus()
}

function saveLayout() {
  try {
    const strategies: SavedChartStrategy[] = chartStrategies.value.map((item) => ({
      runId: item.runId,
      sourceId: item.sourceId,
      strategyName: item.strategyName,
      runName: item.runName,
      market: item.market,
      color: item.color,
      visible: item.visible,
    }))
    savedStrategyRefs.value = strategies
    localStorage.setItem(
      LAYOUT_KEY,
      JSON.stringify({ v: 2, indicators: activeIndicators.value, strategies }),
    )
  } catch {
    // Storage can be unavailable; the layout still lives for this session.
  }
}

function syncFocus() {
  const instance =
    activeIndicators.value.find(i => i.id === focusedId.value) || activeIndicators.value[0] || null
  activeKey.value = instance?.key || ''
  params.value = instance ? { ...instance.params } : {}
}

function focusIndicator(id: string) {
  focusedId.value = id
  syncFocus()
  if (activeKey.value.startsWith('custom:')) void loadVersions()
  else versionsList.value = []
}

function addIndicator(key: string, preset?: Record<string, number>, panel?: 'overlay' | 'subpanel') {
  const def = defFor(key)
  if (!def) return
  if (activeIndicators.value.length >= 20) {
    addToast(t('At most 20 indicators on one chart'), 'error')
    return
  }
  const instance = makeInstance(def, preset, panel)
  activeIndicators.value = [...activeIndicators.value, instance]
  focusedId.value = instance.id
  syncFocus()
  saveLayout()
  if (!booting) applySoon()
  if (key.startsWith('custom:')) void loadVersions()
}

function removeIndicator(id: string) {
  activeIndicators.value = activeIndicators.value.filter(i => i.id !== id)
  if (focusedId.value === id) focusedId.value = activeIndicators.value[0]?.id || ''
  syncFocus()
  saveLayout()
  if (!booting) applySoon()
  else renderChart()
}

function updateIndicator(id: string, patch: Partial<ActiveIndicator>) {
  const instance = activeIndicators.value.find(i => i.id === id)
  if (!instance) return
  Object.assign(instance, patch)
  if (patch.params) instance.params = { ...patch.params }
  if (focusedId.value === id) syncFocus()
  saveLayout()
  if (patch.params) {
    if (!booting) applySoon()
    else renderChart()
  } else {
    renderChart()
  }
}

function toggleIndicator(id: string) {
  const instance = activeIndicators.value.find(i => i.id === id)
  if (!instance) return
  instance.visible = !instance.visible
  saveLayout()
  renderChart()
}

function moveIndicator(id: string, delta: number) {
  const list = [...activeIndicators.value]
  const index = list.findIndex(i => i.id === id)
  const target = index + delta
  if (index < 0 || target < 0 || target >= list.length) return
  ;[list[index], list[target]] = [list[target], list[index]]
  activeIndicators.value = list
  saveLayout()
  renderChart()
}

function resetLayout() {
  activeIndicators.value = defaultLayout()
  focusedId.value = activeIndicators.value[0]?.id || ''
  syncFocus()
  saveLayout()
  if (!booting) applySoon()
}

function openCreate() {
  createError.value = ''
  draft.value = { name: '', formula: 'EMA(CLOSE,12)-EMA(CLOSE,26)', panel: 'subpanel', description: '' }
  showCreate.value = true
}

function addTradingViewScript(payload: {
  key: string
  name: string
  author: string
  portKey: string
}) {
  if (!catalog.value.some(item => item.key === payload.key)) {
    catalog.value = [
      ...catalog.value,
      {
        key: payload.key,
        label: payload.name,
        category: 'tradingview',
        description: `TradingView · ${payload.author}`,
        params: [],
        outputs: [payload.portKey],
        panel: 'subpanel',
        formula: `TradingView port: ${payload.portKey}`,
        defaults: {},
        source: 'tradingview',
      } as any,
    ]
  }
  showTradingView.value = false
  addIndicator(payload.key)
}

function openLibrary(tab: 'all' | 'indicators' | 'custom' | 'strategies' = 'all') {
  pickerTab.value = tab
  showLibrary.value = true
}

const settingsInstance = computed(
  () => activeIndicators.value.find(item => item.id === settingsId.value) || null,
)
const settingsDefinition = computed(() =>
  settingsInstance.value ? defFor(settingsInstance.value.key) : null,
)

function applySettings(patch: Partial<ActiveIndicator>) {
  if (!settingsInstance.value) return
  updateIndicator(settingsInstance.value.id, patch)
  settingsId.value = ''
}

async function saveCustom() {
  if (!draft.value.name.trim() || !draft.value.formula.trim()) {
    createError.value = t('Name and formula are required.')
    return
  }
  saving.value = true
  createError.value = ''
  try {
    const res = (await indicatorsApi.createCustom({
      name: draft.value.name.trim(),
      formula: draft.value.formula.trim(),
      panel: draft.value.panel,
      description: draft.value.description.trim(),
    })) as any
    showCreate.value = false
    await loadCatalog()
    addIndicator(res.indicator.key)
    addToast(t('Saved {name}', { name: res.indicator.label }), 'success')
  } catch (e: any) {
    createError.value = e?.response?.data?.detail || t('Could not save the indicator')
  } finally {
    saving.value = false
  }
}

async function removeCustom() {
  const key = activeKey.value
  const def = defFor(key)
  if (!key.startsWith('custom:') || !def?.custom) return
  if (!window.confirm(t('Delete "{name}"?', { name: def.label }))) return
  try {
    await indicatorsApi.deleteCustom(key)
    activeIndicators.value = activeIndicators.value.filter(instance => instance.key !== key)
    focusedId.value = activeIndicators.value[0]?.id || ''
    syncFocus()
    saveLayout()
    addToast(t('Indicator deleted'), 'success')
    await loadCatalog()
    if (!booting) applySoon()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the indicator'), 'error')
  }
}

const alertFocus = computed(() => String(route.query.alert || ''))

function openAlert(alertId: string) {
  void router.replace({ query: { ...route.query, alert: alertId } })
}

async function openAlertChart(alert: any) {
  symbolInput.value = alert.symbol
  if (alert.market) market.value = alert.market
  if (alert.indicator_key) addIndicator(alert.indicator_key, alert.params || {})
  await router.replace({
    path: '/markets',
    query: { ...route.query, market: market.value, symbol: alert.symbol },
  })
  await nextTick()
  void load()
}

function clearAlertFocus() {
  const query = { ...route.query }
  delete query.alert
  void router.replace({ query })
}

watch(alertFocus, () => { void loadAlerts() })

async function loadAlerts() {
  try {
    const [a, e] = await Promise.all([
      indicatorsApi.alerts() as unknown as Promise<{ alerts: any[] }>,
      indicatorsApi.alertEvents(alertFocus.value, 50, 0) as unknown as Promise<{
        events: any[]
        total: number
      }>,
    ])
    alertsList.value = a.alerts || []
    alertEvents.value = e.events || []
    alertEventTotal.value = e.total || alertEvents.value.length
  } catch {
    alertsList.value = []
  }
}

async function loadMoreEvents() {
  try {
    const res: any = await indicatorsApi.alertEvents(alertFocus.value, 50, alertEvents.value.length)
    alertEvents.value = [...alertEvents.value, ...(res.events || [])]
    alertEventTotal.value = res.total || alertEventTotal.value
  } catch {
    /* keep what is displayed */
  }
}

function shortTime(value: any) {
  if (!value) return '—'
  const stamp = new Date(String(value))
  return Number.isNaN(stamp.getTime()) ? String(value) : stamp.toLocaleString()
}

watch(
  () => alertForm.value.scope,
  value => {
    if (value === 'universe' && !alertForm.value.universe) {
      alertForm.value.universe = marketsStore.defaultUniverse(market.value)
    }
  },
)

function alertScopeText(alert: any) {
  if (alert.symbol) return alert.symbol
  if (alert.universe) return t('universe: {name}', { name: alert.universe })
  return '—'
}

function alertRuleText(alert: any) {
  const rule = alert.rule || {}
  const conditions = rule.conditions?.length ? rule.conditions : [rule]
  const joiner = rule.logic === 'or' ? ' OR ' : ' AND '
  return conditions
    .map((item: any) => `${item.output} ${t(item.operator || '')} ${item.threshold}`)
    .join(joiner)
}

async function createAlert() {
  const def = alertIndicator.value
  const symbol = symbolInput.value.trim()
  const scopeUniverse = alertForm.value.scope === 'universe'
  if (!def) {
    addToast(t('Pick an indicator first'), 'error')
    return
  }
  if (!scopeUniverse && !symbol) {
    addToast(t('Pick an instrument first'), 'error')
    return
  }
  if (scopeUniverse && !alertForm.value.universe) {
    addToast(t('Pick a universe first'), 'error')
    return
  }
  if (!def.outputs.includes(alertForm.value.output)) {
    addToast(t('Pick an output of the selected indicator'), 'error')
    return
  }
  if (alertForm.value.output2 && !def.outputs.includes(alertForm.value.output2)) {
    addToast(t('Pick an output of the selected indicator'), 'error')
    return
  }
  const condition = {
    output: alertForm.value.output,
    operator: alertForm.value.operator as 'above' | 'below',
    threshold: Number(alertForm.value.threshold),
  }
  const rule = alertForm.value.output2
    ? {
        logic: alertForm.value.logic,
        conditions: [
          condition,
          {
            output: alertForm.value.output2,
            operator: alertForm.value.operator2 as 'above' | 'below',
            threshold: Number(alertForm.value.threshold2),
          },
        ],
      }
    : condition
  const alertParams = def.key === activeKey.value ? { ...params.value } : { ...def.defaults }
  try {
    await indicatorsApi.createAlert({
      indicator_key: def.key,
      symbol: scopeUniverse ? '' : symbol,
      market: market.value,
      universe: scopeUniverse ? alertForm.value.universe : '',
      params: alertParams as Record<string, number>,
      rule,
      interval_seconds: Number(alertForm.value.interval_seconds) || 300,
    })
    addToast(t('Alert created'), 'success')
    await loadAlerts()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not create the alert'), 'error')
  }
}

async function runAlert(alertId: string) {
  try {
    const res: any = await indicatorsApi.runAlert(alertId)
    addToast(
      res.triggered?.length ? t('Alert triggered') : t('No trigger'),
      res.triggered?.length ? 'success' : 'info'
    )
    await loadAlerts()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not check the alert'), 'error')
  }
}

async function runAllAlerts() {
  try {
    const res: any = await indicatorsApi.runAllAlerts()
    if (!res?.job_id) {
      addToast(t('Checked all alerts: {n} triggered', { n: res.triggered?.length || 0 }), 'info')
      await loadAlerts()
      return
    }
    addToast(t('Alert check queued'), 'info')
    for (let attempt = 0; attempt < 120; attempt += 1) {
      const job: any = await jobsApi.get(String(res.job_id))
      if (job.status === 'completed') {
        const count = Number(job.result?.triggered || 0)
        addToast(t('Checked all alerts: {n} triggered', { n: count }), count ? 'success' : 'info')
        await loadAlerts()
        return
      }
      if (job.status === 'failed' || job.status === 'cancelled') {
        throw new Error(job.error || t('Could not check alerts'))
      }
      await new Promise(resolve => window.setTimeout(resolve, 1000))
    }
    throw new Error(t('Alert check timed out'))
  } catch (e: any) {
    addToast(e?.response?.data?.detail || e?.message || t('Could not check alerts'), 'error')
  }
}

async function removeAlert(alertId: string) {
  if (!window.confirm(t('Delete this alert?'))) return
  try {
    await indicatorsApi.deleteAlert(alertId)
    await loadAlerts()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the alert'), 'error')
  }
}

async function loadVersions() {
  if (!activeKey.value.startsWith('custom:')) return
  try {
    const res: any = await indicatorsApi.customVersions(activeKey.value)
    versionsList.value = res.versions || []
    versionFormula.value = active.value?.formula || versionFormula.value
  } catch {
    versionsList.value = []
  }
}

async function saveVersion() {
  if (!activeKey.value.startsWith('custom:') || !versionFormula.value.trim()) return
  try {
    await indicatorsApi.updateCustom(activeKey.value, {
      formula: versionFormula.value,
      note: versionNote.value,
    })
    versionNote.value = ''
    addToast(t('New indicator version saved'), 'success')
    await loadCatalog()
    await loadVersions()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the version'), 'error')
  }
}

async function restoreVersion(version: number) {
  if (!activeKey.value.startsWith('custom:')) return
  if (!window.confirm(t('Restore version {version}?', { version }))) return
  try {
    await indicatorsApi.restoreCustomVersion(activeKey.value, version)
    addToast(t('Restored v{version}', { version }), 'success')
    await loadCatalog()
    await loadVersions()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not restore the version'), 'error')
  }
}

function toggleAlerts() {
  showAlerts.value = !showAlerts.value
  if (!showAlerts.value) return
  if (activeKey.value && catalog.value.some(item => item.key === activeKey.value)) {
    alertForm.value.indicator_key = activeKey.value
    syncAlertForm()
  }
  if (selectedSymbol.value?.symbol) symbolInput.value = selectedSymbol.value.symbol
  void loadAlerts()
}

function syncAlertForm() {
  if (!catalog.value.length) return
  if (!catalog.value.some(i => i.key === alertForm.value.indicator_key)) {
    alertForm.value.indicator_key = catalog.value[0].key
  }
  const def = catalog.value.find(i => i.key === alertForm.value.indicator_key)
  if (def && !def.outputs.includes(alertForm.value.output)) {
    alertForm.value.output = def.outputs[0] || ''
  }
}

watch(() => alertForm.value.indicator_key, (key) => {
  const def = catalog.value.find(i => i.key === key)
  if (def) alertForm.value.output = def.outputs[0] || ''
  alertForm.value.output2 = ''
})

async function loadCustom() {
  customLoading.value = true
  try {
    const res: any = await indicatorsApi.custom(
      customPageSize.value,
      (customPage.value - 1) * customPageSize.value,
      customQuery.value
    )
    customRows.value = res.indicators || []
    customTotal.value = Number(res.total || customRows.value.length)
  } catch {
    customRows.value = []
  } finally {
    customLoading.value = false
  }
}

function onCustomSearch() {
  if (customTimer) window.clearTimeout(customTimer)
  customTimer = window.setTimeout(() => {
    customPage.value = 1
    void loadCustom()
  }, 250)
}

function openCustom(def: IndicatorDef) {
  if (!catalog.value.some(item => item.key === def.key)) catalog.value.push(def)
  addIndicator(def.key)
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

function changeCustomPage(page: number) {
  customPage.value = page
  void loadCustom()
}

function changeCustomSize(size: number) {
  customPageSize.value = size
  customPage.value = 1
  void loadCustom()
}

function browseCustom() {
  document.getElementById('custom-browser')?.scrollIntoView({ behavior: 'smooth' })
  void loadCustom()
}

async function loadCatalog() {
  catalogLoading.value = true
  catalogError.value = ''
  try {
    const res = (await indicatorsApi.catalog()) as any
    catalog.value = res.indicators || []
    categories.value = res.categories || []
    customTotal.value = Number(res.custom_total || 0)
    if (!activeIndicators.value.length) loadLayout()
    syncAlertForm()
  } catch (e: any) {
    catalogError.value = e?.response?.data?.detail || t('Failed to load the indicator catalog')
  } finally {
    catalogLoading.value = false
  }
}

async function searchSymbols() {
  try {
    const res = (await indicatorsApi.symbols(market.value, symbolQuery.value, 20)) as any
    symbolOptions.value = res.symbols || []
    symbolOpen.value = true
  } catch {
    symbolOptions.value = []
  }
}

function syncSymbolQuery(symbol: string) {
  if (String(route.query.symbol || '') === symbol) return
  void router.replace({ query: { ...route.query, symbol } })
}

function pickSymbol(row: IndicatorSymbol) {
  selectedSymbol.value = row
  symbolInput.value = row.symbol
  symbolOpen.value = false
  symbolQuery.value = ''
  syncSymbolQuery(row.symbol)
  void load()
}

function closeSymbolMenuSoon() {
  window.setTimeout(() => { symbolOpen.value = false }, 120)
}

function closeSymbolMenu() {
  symbolOpen.value = false
}

// Parameters, dates and the symbol all recompute on their own; the chart
// follows the inputs instead of waiting for a button far from them.
let applyTimer: number | undefined
let booting = true

/** One pending load: switching the indicator also resets its params, and that
 *  used to queue a second identical /values request. */
function queueLoad(delay = 0) {
  if (booting) return
  if (applyTimer) window.clearTimeout(applyTimer)
  if (replayTimer) window.clearInterval(replayTimer)
  applyTimer = window.setTimeout(() => {
    applyTimer = undefined
    void load()
  }, delay)
}

function applySoon() {
  queueLoad(350)
}
watch(interval, () => {
  closeReplay()
  if (String(route.query.interval || '1d') !== interval.value) {
    void router.replace({ query: { ...route.query, interval: interval.value } })
  }
  liveQuote.value = null
  applySoon()
})

let valuesSeq = 0
const syncingHistory = ref(false)
const syncError = ref('')
const intradayRefreshedAt = new Map<string, number>()

async function refreshIntradayBars(tsCode: string) {
  if (!intradayStep.value) return
  const key = `${market.value}:${tsCode}:${interval.value}`
  if (Date.now() - (intradayRefreshedAt.get(key) || 0) < 15 * 60 * 1000) return
  intradayRefreshedAt.set(key, Date.now())
  const seq = valuesSeq
  try {
    const res: any = await marketsApi.syncHistory(
      market.value,
      tsCode,
      undefined,
      undefined,
      interval.value,
      true,
    )
    const jobId = String(res?.job_id || '')
    if (!jobId || seq !== valuesSeq) return
    const done = await waitForHistoryJob(jobId, seq)
    if (done && seq === valuesSeq) void load(false)
  } catch {
    /* keep the loaded bars if the refresh fails */
  }
}

async function waitForHistoryJob(jobId: string, seq: number): Promise<boolean> {
  for (let attempt = 0; attempt < 30; attempt += 1) {
    await new Promise(resolve => setTimeout(resolve, 1000))
    if (seq !== valuesSeq) return false
    try {
      const job: any = await jobsApi.get(jobId)
      const status = String(job?.status || '')
      if (status === 'completed') return true
      if (status === 'failed' || status === 'cancelled') {
        syncError.value = job?.error || t('History fetch failed')
        return false
      }
    } catch {
      // A transient poll failure must not abort the wait.
    }
  }
  syncError.value = t('History fetch timed out')
  return false
}

/** Bars are fetched lazily the first time a symbol or interval is opened. */
async function ensureHistory(tsCode: string, seq: number): Promise<boolean> {
  if (market.value === 'cn_a' && interval.value === '1d') return false
  syncingHistory.value = true
  syncError.value = ''
  try {
    const status: any = await marketsApi.historyStatus(market.value, tsCode, interval.value)
    if (seq !== valuesSeq) return false
    if (Number(status?.rows || 0) > 0) return true
    if (status?.read_only) return false
    const res: any = await marketsApi.syncHistory(
      market.value,
      tsCode,
      undefined,
      undefined,
      interval.value,
    )
    if (seq !== valuesSeq) return false
    if (res?.status === 'ready') return true
    const jobId = String(res?.job_id || '')
    if (!jobId) {
      syncError.value = res?.detail || t('History fetch failed')
      return false
    }
    return await waitForHistoryJob(jobId, seq)
  } catch (e: any) {
    if (seq === valuesSeq) syncError.value = e?.response?.data?.detail || t('History fetch failed')
    return false
  } finally {
    if (seq === valuesSeq) syncingHistory.value = false
  }
}

async function load(retry = true) {
  const tsCode = symbolInput.value.trim()
  if (!tsCode) {
    addToast(t('Pick an instrument first'), 'error')
    return
  }
  if (!activeIndicators.value.length) {
    chartData.value = null
    results.value = {}
    loading.value = false
    renderChart()
    return
  }
  const seq = ++valuesSeq
  loading.value = true
  syncError.value = ''
  try {
    const res: any = await indicatorsApi.valuesBatch({
      market: market.value,
      symbol: tsCode,
      interval: interval.value,
      points: replayIsIntraday.value ? 1500 : 800,
      indicators: activeIndicators.value.map(instance => ({
        id: instance.id,
        key: instance.key,
        params: instance.params,
      })),
    })
    if (seq !== valuesSeq) return
    chartData.value = {
      dates: res.dates || [],
      bars: res.bars || {},
      name: res.name || '',
    }
    const next: Record<string, any> = {}
    for (const row of res.series || []) next[row.id] = row
    results.value = next
    loading.value = false
    await nextTick()
    if (seq !== valuesSeq) return
    renderChart()
    startLiveQuote()
    syncSymbolQuery(tsCode)
    void syncStrategySymbol(tsCode)
    void refreshIntradayBars(tsCode)
  } catch (e: any) {
    if (seq !== valuesSeq) return
    const missing = Number(e?.response?.status || 0) === 404
    if (retry && missing && !(market.value === 'cn_a' && interval.value === '1d')) {
      const ready = await ensureHistory(tsCode, seq)
      if (seq !== valuesSeq) return
      if (ready) {
        void load(false)
        return
      }
    }
    if (seq !== valuesSeq) return
    chartData.value = null
    results.value = {}
    loading.value = false
    addToast(
      syncError.value || e?.response?.data?.detail || t('Could not compute the indicator'),
      'error',
    )
  }
}

async function refreshQuote() {
  const symbol = symbolInput.value.trim()
  if (!symbol) return
  const seq = ++quoteSeq
  if (!liveQuote.value) liveLoading.value = true
  try {
    const res: any = await marketsApi.quote(market.value, [symbol])
    if (seq !== quoteSeq) return
    liveQuote.value = res?.quotes?.[symbol] || null
    liveError.value = liveQuote.value ? '' : t('No realtime quote')
    syncLiveMarker()
    updateLiveCandle()
  } catch {
    if (seq === quoteSeq) {
      liveQuote.value = null
      liveError.value = t('Realtime quote unavailable')
    }
  } finally {
    if (seq === quoteSeq) liveLoading.value = false
  }
}

function stopLiveQuote() {
  if (liveTimer) window.clearInterval(liveTimer)
  liveTimer = undefined
  quoteSeq += 1
}

/** Poll the market's quote feed while the chart is open and not replaying. */
function startLiveQuote() {
  stopLiveQuote()
  liveQuote.value = null
  liveError.value = ''
  liveLoading.value = false
  if (!liveEnabled.value || replayMode.value) return
  if (!symbolInput.value.trim()) return
  void refreshQuote()
  liveTimer = window.setInterval(() => {
    if (document.hidden || replayMode.value) return
    void refreshQuote()
  }, 10000)
}

watch(liveEnabled, () => startLiveQuote())
watch(replayMode, () => startLiveQuote())

function nextStrategyColor() {
  return STRATEGY_PALETTE[chartStrategies.value.length % STRATEGY_PALETTE.length]
}

interface StrategyRef {
  runId: string
  sourceId: string
  strategyName: string
  runName: string
  market: string
  color?: string
  visible?: boolean
}

async function fetchStrategyOverlay(ref: StrategyRef): Promise<ChartStrategy> {
  const symbol = symbolInput.value.trim()
  const res: any = await backtestApi.overlay(ref.runId, symbol, 1200)
  const run = res?.run || {}
  return {
    id: `${ref.runId}-${Date.now()}-${++strategySeq}`,
    runId: ref.runId,
    sourceId: ref.sourceId || String(run.source_id || ''),
    strategyName: ref.strategyName || String(run.name || ref.runId),
    runName: ref.runName || String(run.name || ref.runId),
    market: ref.market || String(run.market || market.value),
    interval: String(run.interval || '1d'),
    color: ref.color || nextStrategyColor(),
    visible: ref.visible !== false,
    markers: (res?.markers || []).map((row: any) => ({
      date: String(row.trade_date),
      side: row.side === 'sell' ? 'sell' : 'buy',
      price: Number(row.price || 0),
      shares: Number(row.shares || 0),
      reason: String(row.reason || ''),
    })),
    equity: (res?.equity || []).map((row: any) => ({
      date: String(row.trade_date),
      equity: Number(row.equity || 0),
      benchmark: row.benchmark === null || row.benchmark === undefined ? null : Number(row.benchmark),
    })),
    metrics: (run.metrics || {}) as Record<string, number | null>,
    status: 'ready',
  }
}

async function attachStrategy(payload: StrategyRef) {
  if (!symbolInput.value.trim()) {
    addToast(t('Pick an instrument first'), 'error')
    return
  }
  if (chartStrategies.value.some(item => item.runId === payload.runId)) {
    addToast(t('This backtest is already on the chart'), 'info')
    return
  }
  const placeholder: ChartStrategy = {
    id: `${payload.runId}-${Date.now()}-${++strategySeq}`,
    runId: payload.runId,
    sourceId: payload.sourceId,
    strategyName: payload.strategyName,
    runName: payload.runName,
    market: payload.market,
    interval: '1d',
    color: payload.color || nextStrategyColor(),
    visible: true,
    markers: [],
    equity: [],
    metrics: {},
    status: 'loading',
  }
  chartStrategies.value = [...chartStrategies.value, placeholder]
  saveLayout()
  try {
    const loaded = await fetchStrategyOverlay({ ...payload, color: placeholder.color })
    chartStrategies.value = chartStrategies.value.map(item =>
      item.id === placeholder.id ? { ...loaded, id: placeholder.id } : item,
    )
    saveLayout()
    renderChart()
    testerCollapsed.value = false
    addToast(t('Backtest added to the chart'), 'success')
    if (chartStrategies.value.length === 1) {
      nextTick(() => {
        document
          .getElementById('section-strategy-tester')
          ?.scrollIntoView({ behavior: 'smooth', block: 'start' })
      })
    }
  } catch (e: any) {
    const message = e?.response?.data?.detail || t('Could not load this backtest')
    chartStrategies.value = chartStrategies.value.filter(item => item.id !== placeholder.id)
    saveLayout()
    addToast(message, 'error')
  }
}

function sleep(ms: number) {
  return new Promise(resolve => setTimeout(resolve, ms))
}

function setStrategyRunState(
  id: string,
  patch: Partial<{ busy: boolean; progress: number; error: string }>,
) {
  strategyRunState.value = {
    ...strategyRunState.value,
    [id]: { ...(strategyRunState.value[id] || { busy: false, progress: 0, error: '' }), ...patch },
  }
}

async function startStrategyRun(payload: {
  strategyId: string
  strategyName: string
  market: string
  start: string
  end: string
  cash: number
  name: string
}) {
  const id = payload.strategyId
  if (strategyRunState.value[id]?.busy) return
  setStrategyRunState(id, { busy: true, progress: 0, error: '' })
  const runName =
    payload.name || `${payload.strategyName} ${payload.start}..${payload.end}`
  try {
    const res: any = await backtestApi.run({
      strategy_id: id,
      start_date: payload.start,
      end_date: payload.end,
      initial_cash: payload.cash,
      name: runName,
    })
    const jobId = String(res?.job_id || res?.id || '')
    const runId = String(res?.run_id || '')
    if (!jobId || !runId) throw new Error(t('Backtest did not start'))
    for (let attempt = 0; attempt < 160; attempt += 1) {
      await sleep(1500)
      const job: any = await jobsApi.get(jobId)
      setStrategyRunState(id, { progress: Number(job?.progress || 0) })
      if (job?.status === 'completed') {
        await attachStrategy({
          runId,
          runName,
          sourceId: id,
          strategyName: payload.strategyName,
          market: payload.market,
        })
        setStrategyRunState(id, { busy: false, progress: 100 })
        return
      }
      if (job?.status === 'failed' || job?.status === 'cancelled') {
        throw new Error(job?.error || t('Backtest failed'))
      }
    }
    throw new Error(t('Backtest timed out'))
  } catch (e: any) {
    setStrategyRunState(id, {
      busy: false,
      error: e?.response?.data?.detail || e?.message || t('Backtest failed'),
    })
  }
}

function removeStrategy(id: string) {
  chartStrategies.value = chartStrategies.value.filter(item => item.id !== id)
  saveLayout()
  renderChart()
}

function toggleStrategy(id: string) {
  chartStrategies.value = chartStrategies.value.map(item =>
    item.id === id ? { ...item, visible: !item.visible } : item,
  )
  saveLayout()
  renderChart()
}

function openStrategy(id: string) {
  testerCollapsed.value = false
  const strategy = chartStrategies.value.find(item => item.id === id)
  if (strategy?.status === 'error') addToast(strategy.error || t('Could not load this backtest'), 'error')
  nextTick(() => {
    document.getElementById('section-strategy-tester')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  })
}

function openBacktestRun(runId: string) {
  void router.push({ path: '/strategies/results', query: { run: runId } })
}

async function syncStrategySymbol(symbol: string) {
  if (!symbol || symbol === strategySymbol) return
  strategySymbol = symbol
  const rows = chartStrategies.value.filter(
    item => item.status === 'ready' && item.market === market.value,
  )
  if (!rows.length) return
  await Promise.all(
    rows.map(async item => {
      try {
        const res: any = await backtestApi.overlay(item.runId, symbol, 1200)
        const markers = (res?.markers || []).map((row: any) => ({
          date: String(row.trade_date),
          side: row.side === 'sell' ? 'sell' : 'buy',
          price: Number(row.price || 0),
          shares: Number(row.shares || 0),
          reason: String(row.reason || ''),
        }))
        chartStrategies.value = chartStrategies.value.map(row =>
          row.id === item.id ? { ...row, markers } : row,
        )
      } catch {
        /* a symbol outside the run keeps the previous markers out of view */
      }
    }),
  )
  renderChart()
}

async function hydrateStrategies() {
  const refs = savedStrategyRefs.value
  if (!refs.length) return
  await Promise.all(
    refs.map(async ref => {
      if (chartStrategies.value.some(item => item.runId === ref.runId)) return
      try {
        const loaded = await fetchStrategyOverlay(ref)
        chartStrategies.value = [...chartStrategies.value, loaded]
      } catch {
        // A deleted run is pruned from the saved layout instead of retried.
        savedStrategyRefs.value = savedStrategyRefs.value.filter(
          item => item.runId !== ref.runId,
        )
      }
    }),
  )
  if (chartStrategies.value.length || refs.length) {
    saveLayout()
    renderChart()
  }
}

async function toggleFullscreen() {  const el = chartCard.value
  if (!el) return
  try {
    if (document.fullscreenElement) await document.exitFullscreen()
    else await el.requestFullscreen()
  } catch {
    /* fullscreen may be unavailable */
  }
}

function scheduleReplay() {
  if (replayTimer) window.clearInterval(replayTimer)
  replayTimer = null
  if (!replayMode.value || !replayPlaying.value) return
  replayTimer = window.setInterval(() => {
    if (replayIndex.value >= replayDates.value.length - 1) {
      replayPlaying.value = false
      scheduleReplay()
      return
    }
    replayIndex.value += 1
  }, replaySpeed.value)
}

function openReplay() {
  if (!chartData.value?.dates?.length) return
  showAlerts.value = false
  replayMode.value = true
  replayPlaying.value = false
  replayPicking.value = true
  replayIndex.value = Math.min(
    replayDates.value.length - 1,
    Math.max(20, Math.floor(replayDates.value.length * 0.7)),
  )
  renderChart()
}

function closeReplay() {
  replayMode.value = false
  replayPlaying.value = false
  replayPicking.value = false
  if (replayTimer) window.clearInterval(replayTimer)
  replayTimer = null
  renderChart()
}

function toggleReplay() {
  if (!replayMode.value) {
    openReplay()
    return
  }
  if (replayIndex.value >= replayDates.value.length - 1) {
    replayIndex.value = Math.max(20, Math.floor(replayDates.value.length * 0.7))
  }
  replayPlaying.value = !replayPlaying.value
}

function stepReplay(delta: number) {
  if (!replayMode.value) return
  replayPlaying.value = false
  replayPicking.value = true
  replayIndex.value = Math.min(
    replayDates.value.length - 1,
    Math.max(20, replayIndex.value + delta),
  )
}

function jumpReplay(event: Event) {
  const value = String((event.target as HTMLInputElement).value || '').replace('T', ' ')
  if (!value) return
  const index = replayDates.value.findIndex(date => date >= value)
  if (index < 0) return
  replayPlaying.value = false
  replayPicking.value = false
  replayIndex.value = Math.max(20, Math.min(replayDates.value.length - 1, index))
}

function onReplayKey(event: KeyboardEvent) {
  if (!replayMode.value) return
  const tag = String((event.target as HTMLElement)?.tagName || '').toUpperCase()
  if (['INPUT', 'SELECT', 'TEXTAREA'].includes(tag)) return
  if (event.key === ' ') {
    event.preventDefault()
    toggleReplay()
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    stepReplay(1)
  } else if (event.key === 'ArrowLeft') {
    event.preventDefault()
    stepReplay(-1)
  } else if (event.key === 'Escape') {
    closeReplay()
  }
}

watch([replayIndex], () => { if (replayMode.value) renderChart() })
watch([replayPlaying, replaySpeed], scheduleReplay)
watch(() => replayDates.value.length, (length) => {
  if (replayMode.value && replayIndex.value >= length) {
    replayIndex.value = Math.max(0, Math.min(20, length - 1))
  }
})

function liveMarkLine() {
  if (!liveQuote.value || liveAdjustedPrice.value === null || replayMode.value) return null
  return {
    symbol: 'none',
    silent: true,
    data: [{ yAxis: liveAdjustedPrice.value }],
    lineStyle: { color: '#f59e0b', type: 'dashed', width: 1 },
    label: {
      formatter: liveAdjustedPrice.value.toFixed(2),
      position: 'insideEndTop',
      fontSize: 9,
      color: '#b45309',
    },
  }
}

function syncLiveMarker() {
  if (!chart) return
  chart.setOption({
    series: [{ id: 'price', markLine: liveMarkLine() || { data: [] } }],
  })
}

function quoteAsOfDate() {
  const stamp = Number(liveQuote.value?.as_of || 0)
  if (!stamp) return null
  return new Date(stamp > 1e12 ? stamp : stamp * 1000)
}

function livePeriodLabel() {
  const stamp = quoteAsOfDate()
  if (!stamp) return ''
  if (intradayStep.value) {
    const step = intradayStep.value * 60000
    return new Date(Math.floor(stamp.getTime() / step) * step)
      .toISOString()
      .slice(0, 16)
      .replace('T', ' ')
  }
  if (interval.value !== '1d') return ''
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: marketTimeZone.value,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(stamp)
  const part = (type: string) => parts.find(item => item.type === type)?.value || ''
  return `${part('year')}-${part('month')}-${part('day')}`
}

function currentZoom() {
  const option: any = chart?.getOption?.()
  const zoom = option?.dataZoom?.[0]
  if (!zoom) return null
  const start = Number(zoom.start)
  const end = Number(zoom.end)
  return Number.isFinite(start) && Number.isFinite(end) ? { start, end } : null
}

function redrawWithZoom() {
  pendingZoom = currentZoom()
  renderChart()
}

function syncPriceSeries() {
  if (!chart || !chartData.value) return
  const dates = chartData.value.dates as string[]
  const bars = chartData.value.bars as Record<string, (number | null)[]>
  const candles = dates.map((_, index) => [
    bars.open?.[index] ?? null,
    bars.close?.[index] ?? null,
    bars.low?.[index] ?? null,
    bars.high?.[index] ?? null,
  ])
  chart.setOption({
    series: [{ id: 'price', data: candles, markLine: liveMarkLine() || { data: [] } }],
  })
}

function appendLiveBar(label: string) {
  const data = chartData.value
  const price = liveAdjustedPrice.value
  if (!data || price === null) return
  const quote = liveQuote.value || {}
  const scale = liveFactor.value
  const intraday = Boolean(intradayStep.value)
  const rawOpen = Number(quote.open)
  const rawHigh = Number(quote.high)
  const rawLow = Number(quote.low)
  const open = intraday ? price : rawOpen > 0 ? rawOpen * scale : price
  const high = intraday ? price : Math.max(price, rawHigh > 0 ? rawHigh * scale : price)
  const low = intraday ? price : Math.min(price, rawLow > 0 ? rawLow * scale : price)
  const volume = intraday ? 0 : Number(quote.volume || 0)
  data.dates.push(label)
  const bars = data.bars as Record<string, any[]>
  bars.open = [...(bars.open || []), open]
  bars.high = [...(bars.high || []), high]
  bars.low = [...(bars.low || []), low]
  bars.close = [...(bars.close || []), price]
  bars.volume = [...(bars.volume || []), volume]
  redrawWithZoom()
}

function lastBarTimestamp() {
  const dates = (chartData.value?.dates || []) as string[]
  const last = dates[dates.length - 1]
  if (!last || !last.includes(' ')) return null
  const parsed = Date.parse(`${last.replace(' ', 'T')}Z`)
  return Number.isFinite(parsed) ? parsed : null
}

/** Keep the forming candle in step with the quote; the server has no live bar. */
function updateLiveCandle() {
  if (!chartData.value?.dates?.length || liveAdjustedPrice.value === null || replayMode.value) return
  const label = livePeriodLabel()
  if (!label) return
  const dates = chartData.value.dates as string[]
  const last = dates[dates.length - 1]
  if (label > last) {
    // A-share/US/HK intraday bars sit on exchange-specific grids, so only the
    // regular daily calendar and crypto's 24/7 clock can safely gain a bar.
    if (interval.value === '1d' || market.value === 'crypto') appendLiveBar(label)
    return
  }
  if (label !== last) return
  if (intradayStep.value && market.value !== 'crypto') {
    const stamp = quoteAsOfDate()
    const lastStamp = lastBarTimestamp()
    const step = intradayStep.value * 60000
    if (!stamp || lastStamp === null) return
    if (stamp.getTime() < lastStamp || stamp.getTime() >= lastStamp + step) return
  }
  const bars = chartData.value.bars as Record<string, (number | null)[]>
  const index = dates.length - 1
  const price = liveAdjustedPrice.value
  if (!(price > 0)) return
  bars.close[index] = price
  const prevHigh = Number(bars.high?.[index])
  const prevLow = Number(bars.low?.[index])
  bars.high[index] = prevHigh > 0 ? Math.max(prevHigh, price) : price
  bars.low[index] = prevLow > 0 ? Math.min(prevLow, price) : price
  const prevOpen = Number(bars.open?.[index])
  if (!(prevOpen > 0)) bars.open[index] = price
  syncPriceSeries()
}

function renderChart() {
  if (!chartEl.value) return
  if (!chart || chart.getDom() !== chartEl.value) {
    chart?.dispose()
    chart = echarts.init(chartEl.value)
    observer?.disconnect()
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(chartEl.value)
  }
  const allDates: string[] = chartData.value?.dates || []
  const limit = replayMode.value
    ? Math.max(1, Math.min(allDates.length, replayIndex.value + 1))
    : allDates.length
  const dates = allDates.slice(0, limit)
  const rawBars = chartData.value?.bars || {}
  const bars: Record<string, any[]> = {}
  for (const [key, values] of Object.entries(rawBars)) {
    bars[key] = Array.isArray(values) ? [...(values as any[]).slice(0, limit)] : []
  }
  const visible = activeIndicators.value.filter(
    instance => instance.visible && instanceOnInterval(instance),
  )
  const overlays = visible.filter(instance => instance.panel === 'overlay')
  const subpanels = visible.filter(instance => instance.panel === 'subpanel')

  const priceH = 320
  const volumeH = 90
  const subH = 140
  const gap = 12
  const top = 34
  const bottom = 42
  const height = top + priceH + gap + volumeH + subpanels.length * (gap + subH) + bottom
  chartEl.value.style.height = `${height}px`
  chart.resize()

  const grids: any[] = [{ left: 58, right: 18, top, height: priceH }]
  let cursor = top + priceH + gap
  const volumeIdx = 1
  grids.push({ left: 58, right: 18, top: cursor, height: volumeH })
  cursor += volumeH + gap
  const subIndexes: number[] = []
  for (const _sub of subpanels) {
    subIndexes.push(grids.length)
    grids.push({ left: 58, right: 18, top: cursor, height: subH })
    cursor += subH + gap
  }

  const xAxis = grids.map((_, index) => ({
    type: 'category' as const,
    data: dates,
    gridIndex: index,
    boundaryGap: true,
    axisLine: { lineStyle: { color: '#e5e7eb' } },
    axisTick: { show: false },
    axisLabel: { show: index === grids.length - 1, fontSize: 9, color: '#6b7280' },
    axisPointer: { label: { backgroundColor: '#1a1a2e' } },
    splitLine: { show: false },
  }))

  const yAxis = grids.map((_, index) =>
    index === volumeIdx
      ? {
          type: 'value' as const,
          gridIndex: index,
          splitNumber: 2,
          axisLabel: {
            fontSize: 9,
            color: '#6b7280',
            formatter: (v: number) =>
              v >= 1e8 ? `${(v / 1e8).toFixed(0)}e8` : v >= 1e4 ? `${(v / 1e4).toFixed(0)}e4` : `${v}`,
          },
          splitLine: { show: false },
        }
      : {
          type: 'value' as const,
          gridIndex: index,
          scale: true,
          axisLabel: { fontSize: 9, color: '#6b7280' },
          splitLine: { lineStyle: { color: '#f0f2f5' } },
        },
  )

  const series: any[] = []
  const legend: string[] = []

  const candles = dates.map((_, index) => [
    bars.open?.[index] ?? null,
    bars.close?.[index] ?? null,
    bars.low?.[index] ?? null,
    bars.high?.[index] ?? null,
  ])
  series.push({
    id: 'price',
    name: t('Price'),
    type: 'candlestick',
    data: candles,
    xAxisIndex: 0,
    yAxisIndex: 0,
    itemStyle: {
      color: '#dc2626',
      color0: '#059669',
      borderColor: '#dc2626',
      borderColor0: '#059669',
    },
    markLine: liveMarkLine() || { data: [] },
  })

  for (const instance of overlays) {
    const row = results.value[instance.id]
    if (!row?.series) continue
    const entries = Object.entries(row.series as Record<string, (number | null)[]>)
    entries.forEach(([output, outputValues]) => {
      const name = `${row.label || instance.key}${paramsLabel(instance)} ${output}`
      const color = instance.outputColors?.[output] || instance.color
      legend.push(name)
      series.push({
        name,
        type: 'line',
        data: outputValues.slice(0, limit),
        xAxisIndex: 0,
        yAxisIndex: 0,
        showSymbol: false,
        smooth: false,
        lineStyle: {
          width: instance.lineWidth ?? 2,
          color,
          opacity: instance.opacity ?? 1,
          type: instance.lineStyle || 'solid',
        },
        itemStyle: { color },
      })
    })
  }

  series.push({
    name: t('Volume'),
    type: 'bar',
    data: bars.volume || [],
    xAxisIndex: volumeIdx,
    yAxisIndex: volumeIdx,
    itemStyle: { color: 'rgba(59, 130, 246, 0.35)' },
  })

  const drawableStrategies = chartStrategies.value.filter(
    strategy =>
      strategy.visible &&
      strategy.status === 'ready' &&
      strategy.market === market.value &&
      interval.value === '1d',
  )
  const dateSet = new Set(dates)
  for (const strategy of drawableStrategies) {
    for (const side of ['buy', 'sell'] as const) {
      const points = strategy.markers
        .filter(marker => marker.side === side && dateSet.has(marker.date))
        .map(marker => [marker.date, marker.price])
      if (!points.length) continue
      series.push({
        name: `${strategy.strategyName} ${side === 'buy' ? t('Buy') : t('Sell')}`,
        type: 'scatter',
        data: points,
        xAxisIndex: 0,
        yAxisIndex: 0,
        symbol: 'triangle',
        symbolSize: 9,
        symbolRotate: side === 'buy' ? 0 : 180,
        symbolOffset: [0, side === 'buy' ? 11 : -11],
        itemStyle: {
          color: side === 'buy' ? '#0ea5e9' : '#ef4444',
          borderColor: '#fff',
          borderWidth: 1,
        },
        emphasis: { scale: 1.6 },
        z: 12,
      })
    }
  }

  subpanels.forEach((instance, subIndex) => {
    const row = results.value[instance.id]
    if (!row?.series) return
    const gridIndex = subIndexes[subIndex]
    const entries = Object.entries(row.series as Record<string, (number | null)[]>)
    entries.forEach(([output, outputValues]) => {
      const name = `${row.label || instance.key}${paramsLabel(instance)} ${output}`
      const color = instance.outputColors?.[output] || instance.color
      legend.push(name)
      if (/macd|hist/i.test(output)) {
        series.push({
          name,
          type: 'bar',
          data: outputValues.slice(0, limit),
          xAxisIndex: gridIndex,
          yAxisIndex: gridIndex,
          barMaxWidth: 6,
          itemStyle: {
            color: instance.outputColors?.[output]
              ? color
              : (params: any) => (Number(params.value) >= 0 ? '#dc2626' : '#059669'),
          },
        })
      } else {
        series.push({
          name,
          type: 'line',
          data: outputValues.slice(0, limit),
          xAxisIndex: gridIndex,
          yAxisIndex: gridIndex,
          showSymbol: false,
          smooth: false,
          lineStyle: {
            width: instance.lineWidth ?? 2,
            color,
            opacity: instance.opacity ?? 1,
            type: instance.lineStyle || 'solid',
          },
          itemStyle: { color },
        })
      }
    })
  })

  const axisIndexes = grids.map((_, index) => index)
  const zoomStart = pendingZoom?.start ?? 60
  const zoomEnd = pendingZoom?.end ?? 100
  chart.setOption(
    {
      animation: false,
      backgroundColor: 'transparent',
      grid: grids,
      xAxis,
      yAxis,
      series,
      legend: {
        show: false,
        type: 'scroll',
        data: [t('Price'), ...legend, t('Volume')],
        top: 0,
        left: 58,
        textStyle: { fontSize: 10, color: '#6b7280' },
        itemWidth: 14,
        itemHeight: 8,
      },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross' },
        backgroundColor: '#1a1a2e',
        borderWidth: 0,
        textStyle: { color: '#fff', fontSize: 11 },
      },
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      dataZoom: [
        { type: 'inside', xAxisIndex: axisIndexes, start: zoomStart, end: zoomEnd },
        {
          type: 'slider',
          xAxisIndex: axisIndexes,
          bottom: 2,
          height: 16,
          start: zoomStart,
          end: zoomEnd,
          borderColor: '#e5e7eb',
          fillerColor: 'rgba(59, 130, 246, 0.12)',
          handleStyle: { color: '#3b82f6' },
          textStyle: { fontSize: 9, color: '#6b7280' },
        },
      ],
    },
    true,
  )
  pendingZoom = null
  chart.off('click')
  chart.on('click', (params: any) => {
    if (!replayMode.value || !replayPicking.value) return
    const index = Number(params?.dataIndex)
    if (!Number.isFinite(index) || index < 0) return
    replayPlaying.value = false
    replayIndex.value = Math.max(0, Math.min(replayDates.value.length - 1, index))
    replayPicking.value = false
    renderChart()
  })
  requestAnimationFrame(() => chart?.resize())
}

function onResize() {
  chart?.resize()
}



watch(activeKey, () => {
  if (activeKey.value.startsWith('custom:')) loadVersions()
  else versionsList.value = []
})

onMounted(async () => {
  void marketsStore.load()
  await loadCatalog()
  loadLayout()
  research.apply({ market: market.value })
  await Promise.all([loadCustom(), loadAlerts()])
  const requested = String(route.query.indicator || '')
  if (requested) {
    if (catalog.value.some(item => item.key === requested)) addIndicator(requested)
    else if (requested.startsWith('custom:')) {
      try {
        const res: any = await indicatorsApi.custom(50, 0, requested)
        const found = (res.indicators || []).find((item: IndicatorDef) => item.key === requested)
        if (found) {
          if (!catalog.value.some(item => item.key === found.key)) catalog.value.push(found)
          addIndicator(found.key)
        }
      } catch {
        /* keep the saved layout */
      }
    }
  }
  await load()
  await hydrateStrategies()
  const panel = String(route.query.panel || '')
  if (panel === 'indicators') showIndicatorLibrary.value = true
  if (panel === 'alerts') showAlerts.value = true
  booting = false
  window.addEventListener('resize', onResize)
  window.addEventListener('keydown', onReplayKey)
})

onUnmounted(() => {
  if (applyTimer) window.clearTimeout(applyTimer)
  if (replayTimer) window.clearInterval(replayTimer)
  stopLiveQuote()
  window.removeEventListener('resize', onResize)
  window.removeEventListener('keydown', onReplayKey)
  observer?.disconnect()
  observer = null
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>{{ t(pageTitle) }}</h2>
        <span class="sub">{{ t('Technical indicators across timeframes · back-adjusted prices') }}</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-sm" :disabled="!chartData" @click="openReplay">{{ t('Replay') }}</button>
        <button class="btn btn-sm" :class="{ 'btn-primary': showAlerts }" @click="toggleAlerts">{{ t('Alerts') }}</button>
        <button class="btn btn-sm" @click="toggleFullscreen">{{ t('Fullscreen') }}</button>
        <PythonIndicatorScripts @refresh="loadCatalog" />
        <button class="btn btn-sm btn-primary" @click="openLibrary('all')">
          {{ t('Indicators & strategies') }}
        </button>
      </div>
    </div>

    <div v-if="replayMode" class="card replay-bar">
      <div class="replay-controls">
        <button class="btn btn-xs" @click="toggleReplay">{{ replayPlaying ? t('Pause') : t('Play') }}</button>
        <button class="btn btn-xs" :disabled="replayIndex <= 20" @click="stepReplay(-1)">‹</button>
        <button class="btn btn-xs" :disabled="replayIndex >= replayDates.length - 1" @click="stepReplay(1)">›</button>
        <button class="btn btn-xs" :class="{ 'btn-primary': replayPicking }" @click="replayPicking = !replayPicking">
          {{ replayPicking ? t('Click a bar to start') : t('Pick start') }}
        </button>
        <input
          class="param-input mono replay-date-input"
          :type="replayIsIntraday ? 'datetime-local' : 'date'"
          :value="replayInput(replayDate)"
          :min="replayInput(replayDates[20] || '')"
          :max="replayInput(replayDates[replayDates.length - 1] || '')"
          @change="jumpReplay"
        />
        <select v-model.number="replaySpeed" class="select-sm" :title="t('Replay speed')">
          <option :value="800">{{ t('0.5×') }}</option>
          <option :value="400">{{ t('1×') }}</option>
          <option :value="200">{{ t('2×') }}</option>
          <option :value="80">{{ t('5×') }}</option>
          <option :value="40">{{ t('10×') }}</option>
        </select>
        <button class="btn btn-xs" @click="closeReplay">{{ t('Exit replay') }}</button>
      </div>
      <span class="sub">{{ t('Space play/pause · ←/→ step · Esc exit. Replay shows only bars up to the selected date; indicators use full history.') }}</span>
    </div>

    <div v-if="catalogError" class="app-error-banner">
      <span>{{ catalogError }}</span>
      <button class="btn btn-xs" @click="loadCatalog">{{ t('Retry') }}</button>
    </div>

    <div ref="chartCard" class="card indicator-main">
      <div class="chart-toolbar">
        <MarketPicker
          v-model:market="market"
          v-model:interval="interval"
          v-model:universe="indicatorUniverse"
          :show-universe="false"
          :show-interval="true"
          compact
        />
        <div class="symbol-picker">
          <input
            v-model="symbolInput"
            class="param-input mono symbol-input"
            :placeholder="t(placeholders[market] || 'symbol')"
            @focus="searchSymbols"
            @input="searchSymbols"
            @keyup.enter="load()"
            @keydown.esc="closeSymbolMenu"
            @blur="closeSymbolMenuSoon"
          />
          <div v-if="symbolOpen && symbolOptions.length" class="symbol-menu">
            <button
              v-for="s in symbolOptions"
              :key="`${s.market}:${s.symbol}`"
              class="symbol-row"
              @mousedown.prevent
              @click="pickSymbol(s)"
            >
              <span class="mono">{{ s.symbol }}</span>
              <span class="result-name">{{ s.name }}</span>
            </button>
          </div>
        </div>
        <span v-if="selectedSymbol?.name" class="sub symbol-name">{{ selectedSymbol.name }}</span>
        <span class="chart-symbol mono">{{ symbolInput }} · {{ interval }} · {{ t(marketLabel()) }}</span>

        <div class="toolbar-live">
          <template v-if="replayMode">
            <span class="live-dot"></span>
            <span class="sub">{{ t('Live quotes pause during replay') }}</span>
          </template>
          <template v-else>
            <span class="live-dot" :class="{ on: liveEnabled && quotePrice !== null }"></span>
            <template v-if="quotePrice !== null">
              <span class="live-price mono">{{ quotePrice?.toFixed(2) }}</span>
              <span
                v-if="quoteChange !== null"
                class="mono"
                :class="quoteChange >= 0 ? 'up' : 'down'"
              >{{ (quoteChange ?? 0) >= 0 ? '+' : '' }}{{ quoteChange?.toFixed(2) }}%</span>
              <span
                class="sub"
                :title="market === 'cn_a' ? t('Realtime raw price; the chart is back-adjusted') : t('Realtime quote')"
              >
                {{ market === 'cn_a' ? t('Live (raw)') : t('Live quote') }}<template v-if="quoteTime"> · {{ quoteTime }}</template>
              </span>
            </template>
            <span v-else class="sub">
              {{ syncingHistory ? t('Fetching bars for this interval…') : liveLoading ? t('Connecting…') : liveError || t('No realtime quote') }}
            </span>
            <button class="btn btn-xs" :disabled="liveLoading || syncingHistory" @click="refreshQuote">
              {{ t('Refresh') }}
            </button>
            <button
              class="btn btn-xs"
              :class="{ 'btn-primary': liveEnabled }"
              :title="t('Poll the market quote feed')"
              @click="liveEnabled = !liveEnabled"
            >
              {{ liveEnabled ? t('Live on') : t('Live off') }}
            </button>
          </template>
        </div>
      </div>

      <div class="chart-legend">
        <div class="legend-head">
          <span class="sub">
            {{ activeIndicators.length }} {{ t('indicators') }} · {{ chartStrategies.length }} {{ t('strategies') }}
          </span>
          <button class="link-btn" @click="resetLayout">{{ t('Reset layout') }}</button>
        </div>

        <div v-if="!activeIndicators.length && !chartStrategies.length" class="legend-empty">
          <span class="sub">{{ t('No indicators on this chart') }}</span>
          <button class="btn btn-xs" @click="openLibrary('all')">+ {{ t('Add indicator') }}</button>
        </div>

        <div
          v-for="(instance, index) in activeIndicators"
          :key="instance.id"
          class="legend-row"
          :class="{ muted: !instance.visible || hiddenHere(instance) }"
        >
          <span class="legend-dot" :style="{ background: instance.color }"></span>
          <button
            class="legend-name"
            :class="{ focused: instance.id === focusedId }"
            @click="openIndicatorSettings(instance.id)"
          >
            {{ defFor(instance.key)?.label || instance.key }}<span class="legend-params">{{ paramsLabel(instance) }}</span>
          </button>
          <span v-if="hiddenHere(instance)" class="legend-note">{{ t('N/A here') }}</span>
          <span
            v-for="value in instanceValues(instance)"
            :key="value.output"
            class="legend-val mono"
            :style="{ color: value.color }"
          >{{ value.text }}</span>
          <button
            class="legend-icon"
            :title="instance.visible ? t('Hide') : t('Show')"
            @click="toggleIndicator(instance.id)"
          >{{ instance.visible ? '◉' : '◌' }}</button>
          <div class="legend-more">
            <button class="legend-icon" :title="t('Settings')" @click.stop="toggleLegendMenu(instance.id)">⋯</button>
            <div v-if="legendMenuId === instance.id" class="legend-menu" @click.stop>
              <button @click="openIndicatorSettings(instance.id)">{{ t('Settings') }}</button>
              <button :disabled="index === 0" @click="legendMove(instance.id, -1)">{{ t('Move up') }}</button>
              <button :disabled="index === activeIndicators.length - 1" @click="legendMove(instance.id, 1)">{{ t('Move down') }}</button>
              <button class="danger" @click="legendRemoveIndicator(instance.id)">{{ t('Remove indicator') }}</button>
            </div>
          </div>
        </div>

        <div
          v-for="strategy in chartStrategies"
          :key="strategy.id"
          class="legend-row"
          :class="{ muted: !strategy.visible }"
        >
          <span class="legend-dot" :style="{ background: strategy.color }"></span>
          <button class="legend-name" @click="legendOpenStrategy(strategy.id)">{{ strategy.strategyName }}</button>
          <span class="legend-val mono">{{ strategyReturn(strategy) }}</span>
          <span class="legend-note">{{ strategy.runName }}</span>
          <button
            class="legend-icon"
            :title="strategy.visible ? t('Hide') : t('Show')"
            @click="toggleStrategy(strategy.id)"
          >{{ strategy.visible ? '◉' : '◌' }}</button>
          <div class="legend-more">
            <button class="legend-icon" :title="t('Settings')" @click.stop="toggleLegendMenu(strategy.id)">⋯</button>
            <div v-if="legendMenuId === strategy.id" class="legend-menu" @click.stop>
              <button @click="legendOpenStrategy(strategy.id)">{{ t('Strategy tester') }}</button>
              <button class="danger" @click="legendRemoveStrategy(strategy.id)">{{ t('Remove strategy') }}</button>
            </div>
          </div>
        </div>
      </div>

      <div v-if="legendMenuId" class="menu-scrim" @click="legendMenuId = ''"></div>

        <div v-if="loading" class="placeholder">
          <p>{{ syncingHistory ? t('Fetching bars for this interval…') : t('Computing…') }}</p>
        </div>
        <div v-else-if="!chartData" class="placeholder">
          <p>{{ catalogError ? t('The indicator library could not be loaded.') : t('No data loaded.') }}</p>
        </div>
        <div v-else ref="chartEl" class="indicator-chart"></div>

        <div v-if="active" class="formula">
          <span class="chip-name">{{ t('Formula') }}</span>
          <span class="mono">{{ active.formula }}</span>
        </div>
    </div>

    <div v-if="chartStrategies.length" id="section-strategy-tester">
      <ChartStrategyTester
        :strategies="chartStrategies"
        v-model:collapsed="testerCollapsed"
        @toggle="toggleStrategy"
        @remove="removeStrategy"
        @open-run="openBacktestRun"
      />
    </div>

    <div v-if="showAlerts" class="alerts-backdrop" @click.self="showAlerts = false">
      <div class="alerts-drawer">
        <div class="alerts-drawer-head">
          <h3>{{ t('Signal alerts') }}</h3>
          <button class="btn btn-xs" @click="showAlerts = false">{{ t('Close') }}</button>
        </div>
        <IndicatorsAlertsPanel
          :alerts="alertsList"
          :events="alertEvents"
          :event-total="alertEventTotal"
          :focus="alertFocus"
          :alert-form="alertForm"
          :catalog="catalog"
          :outputs="alertOutputs"
          v-model:symbol="symbolInput"
          :universes="marketsStore.universesFor(market)"
          :create-alert="createAlert"
          :run-alert="runAlert"
          :remove-alert="removeAlert"
          :run-all-alerts="runAllAlerts"
          :load-more-events="loadMoreEvents"
          :open-alert="openAlert"
          :clear-alert-focus="clearAlertFocus"
          :alert-scope-text="alertScopeText"
          :alert-rule-text="alertRuleText"
          :short-time="shortTime"
          @open-chart="openAlertChart"
        />
      </div>
    </div>

    <AfModal
      v-if="showIndicatorLibrary"
      :title="t('Indicator library')"
      size="lg"
      @close="showIndicatorLibrary = false"
    >
      <IndicatorsLibrary
        :catalog="catalog"
        :active-key="activeKey"
        :custom-rows="customRows"
        :custom-total="customTotal"
        :custom-loading="customLoading"
        :versions-list="versionsList"
        :category-label="categoryLabel"
        :open-custom="openCustom"
        :on-custom-search="onCustomSearch"
        :change-custom-page="changeCustomPage"
        :change-custom-size="changeCustomSize"
        :load-versions="loadVersions"
        :save-version="saveVersion"
        :restore-version="restoreVersion"
        v-model:library-tab="libraryTab"
        v-model:custom-query="customQuery"
        v-model:custom-page="customPage"
        v-model:custom-page-size="customPageSize"
        v-model:version-formula="versionFormula"
        v-model:version-note="versionNote"
        @open-chart="(key) => { addIndicator(key); showIndicatorLibrary = false }"
      />
    </AfModal>

    <IndicatorsCreateModal
      v-if="showCreate"
      :saving="saving"
      :create-error="createError"
      :save-custom="saveCustom"
      v-model:draft="draft"
      @close="showCreate = false"
    />

    <IndicatorsLibraryDialog
      v-if="showLibrary"
      :catalog="catalog"
      :categories="categories"
      :active-keys="activeIndicators.map(item => item.key)"
      :market="market"
      :interval="interval"
      :custom-total="customTotal"
      :initial-tab="pickerTab"
      :run-state="strategyRunState"
      @close="showLibrary = false"
      @add-indicator="addIndicator"
      @attach-strategy="attachStrategy"
      @run-backtest="startStrategyRun"
      @create-custom="showLibrary = false; openCreate()"
      @manage-indicators="showLibrary = false; showIndicatorLibrary = true"
      @open-trading-view="showLibrary = false; showTradingView = true"
    />

    <TradingViewLibrary
      v-if="showTradingView"
      @close="showTradingView = false"
      @add="addTradingViewScript"
    />

    <IndicatorSettingsDialog
      v-if="settingsInstance"
      :instance="settingsInstance"
      :definition="settingsDefinition"
      :intervals="marketsStore.intervalsFor(market)"
      @close="settingsId = ''"
      @apply="applySettings"
    />

  </div>
</template>

<style scoped>
.chip-dot { width: 6px; height: 6px; border-radius: 50%; display: inline-block; margin-right: 4px; }
.side-section { margin-bottom: 14px; }
.side-title-row { display: flex; align-items: baseline; justify-content: space-between; }
.link-btn {
  border: none;
  background: none;
  color: var(--primary);
  font-size: 10px;
  cursor: pointer;
  padding: 0;
}
.link-btn:disabled { color: var(--text2); cursor: default; }
.link-btn.danger { color: var(--red); margin-left: 10px; }
.side-links { display: inline-flex; align-items: baseline; }
.create-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.create-grid label { display: flex; flex-direction: column; gap: 3px; font-size: 10px; color: var(--text2); }
.create-grid .wide { grid-column: 1 / -1; }
.formula-help { margin-top: 10px; font-size: 10px; line-height: 1.7; color: var(--text2); }
.formula-help .mono { font-family: var(--mono); }
.form-error { margin-top: 8px; color: var(--red); font-size: 11px; }
.side-title {
  font-size: 9px;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text2);
  margin-bottom: 6px;
}
.param-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
}
.param-row label { font-size: 11px; color: var(--text2); }
.param-input { width: 96px; }
.param-input.wide { width: 100%; }
.symbol-picker { position: relative; }
.symbol-input { width: 150px; }
.symbol-menu {
  position: absolute;
  z-index: 20;
  top: 100%;
  left: 0;
  right: 0;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 6px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);
  max-height: 220px;
  overflow-y: auto;
}
.symbol-row {
  display: flex;
  gap: 8px;
  width: 100%;
  padding: 5px 8px;
  border: none;
  background: transparent;
  font-size: 11px;
  cursor: pointer;
  text-align: left;
  color: var(--text);
}
.symbol-row:hover { background: var(--hover); }
.alert-symbol {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 2px 8px;
  border: 1px solid var(--border);
  border-radius: 5px;
  font-size: 11px;
}
.indicator-main { padding: 12px; }
.indicator-chart { width: 100%; height: 520px; }
.chart-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border);
}
.chart-toolbar .symbol-name { font-size: 11px; }
.chart-symbol { font-size: 11px; color: var(--text2); }
.toolbar-live {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-left: auto;
  font-size: 11px;
}
.toolbar-live .btn { white-space: nowrap; }
.toolbar-live .up { color: var(--red); }
.toolbar-live .down { color: var(--green); }
.chart-legend {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: 6px 0 8px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 6px;
}
.legend-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.legend-head .link-btn { border: none; background: transparent; color: var(--primary); font-size: 10px; cursor: pointer; padding: 0; }
.legend-empty { display: flex; align-items: center; gap: 10px; padding: 2px 0; }
.legend-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 22px;
  padding: 0 2px;
  font-size: 11px;
  border-radius: 4px;
}
.legend-row:hover { background: var(--hover); }
.legend-row.muted { opacity: 0.45; }
.legend-dot { width: 7px; height: 7px; border-radius: 2px; flex: none; }
.legend-name {
  border: none;
  background: transparent;
  color: var(--text);
  font-size: 11px;
  font-weight: 600;
  padding: 0;
  cursor: pointer;
  white-space: nowrap;
}
.legend-name:hover, .legend-name.focused { color: var(--primary); }
.legend-params { font-weight: 400; color: var(--text2); }
.legend-val { font-size: 11px; color: var(--text2); white-space: nowrap; }
.legend-note { font-size: 10px; color: var(--text2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 260px; }
.legend-icon { border: none; background: transparent; color: var(--text2); cursor: pointer; font-size: 11px; padding: 0 2px; }
.legend-icon:hover { color: var(--text); }
.legend-more { position: relative; display: inline-flex; }
.legend-menu {
  position: absolute;
  z-index: 35;
  top: 100%;
  right: 0;
  min-width: 150px;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 6px;
  box-shadow: var(--shadow);
  padding: 4px;
  display: flex;
  flex-direction: column;
}
.legend-menu button {
  border: none;
  background: transparent;
  text-align: left;
  font-size: 11px;
  color: var(--text);
  padding: 5px 8px;
  border-radius: 4px;
  cursor: pointer;
}
.legend-menu button:hover { background: var(--hover); }
.legend-menu button:disabled { opacity: 0.4; cursor: default; }
.legend-menu button.danger { color: var(--red); }
.menu-scrim { position: fixed; inset: 0; z-index: 30; }
.live-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--text2);
  opacity: 0.4;
}
.live-dot.on { background: #10b981; opacity: 1; box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.15); }
.live-price { font-size: 14px; font-weight: 600; }
.chip-name { font-size: 9px; text-transform: uppercase; color: var(--text2); letter-spacing: 0.05em; }
.chip-value { font-family: var(--mono); }
.formula {
  display: flex;
  gap: 8px;
  align-items: baseline;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--border);
  font-size: 11px;
  color: var(--text2);
}
.row-click { cursor: pointer; }
.row-click:hover td { background: var(--hover); }
.row-selected td { background: var(--hover); }
.header-actions { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.replay-bar { display: flex; flex-direction: column; gap: 6px; margin-bottom: 10px; padding: 8px 12px; }
.replay-controls { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.replay-date-input { width: 140px; }
.replay-date { font-size: 11px; color: var(--text2); }
.alerts-backdrop { position: fixed; inset: 0; z-index: 60; background: rgba(15, 23, 42, 0.28); display: flex; justify-content: flex-end; }
.alerts-drawer { width: min(760px, 96vw); height: 100%; overflow-y: auto; background: var(--bg); padding: 12px; border-left: 1px solid var(--border); box-shadow: -12px 0 30px rgba(15, 23, 42, 0.18); }
.alerts-drawer-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.alerts-drawer-head h3 { margin: 0; font-size: 14px; }
.alerts-drawer :deep(.card) { box-shadow: none; }
</style>
