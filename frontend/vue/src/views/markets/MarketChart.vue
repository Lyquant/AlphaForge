<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AfModal from '../../components/AfModal.vue'
import MarketPicker from '../../components/MarketPicker.vue'
import { indicatorsApi } from '../../services/indicators'
import { jobsApi } from '../../services/jobs'
import { marketsApi } from '../../services/markets'
import { backtestApi } from '../../services/backtest'
import { factorsApi } from '../../services/factors'
import { strategiesApi } from '../../services/strategies'
import { streamUrl } from '../../services/stream'
import { DEFAULT_SYMBOLS } from '../../services/marketDefaults'
import { t } from '../../i18n'
import { useLastEntity } from '../../composables'
import { useToast } from '../../stores/toast'
import { useMarketsStore } from '../../stores/markets'
import { useChartsStore } from '../../stores/charts'
import { useResearchStore } from '../../stores/research'
import TablePager from '../../components/TablePager.vue'
import IndicatorsAlertsPanel from '../../components/indicators/IndicatorsAlertsPanel.vue'
import IndicatorsLibrary from '../../components/indicators/IndicatorsLibrary.vue'
import IndicatorsLibraryDialog from '../../components/indicators/IndicatorsLibraryDialog.vue'
import PythonIndicatorScripts from '../../components/indicators/PythonIndicatorScripts.vue'
import TradingViewLibrary from '../../components/indicators/TradingViewLibrary.vue'
import IndicatorSettingsDialog from '../../components/indicators/IndicatorSettingsDialog.vue'
import IndicatorsCreateModal from '../../components/indicators/IndicatorsCreateModal.vue'
import WorkbenchLayout from '../../components/WorkbenchLayout.vue'
import type {
  ActiveIndicator,
  IndicatorDef,
  IndicatorSymbol,
} from '../../types'

const chartAssistantContext = computed(() => {
  const list = activeIndicators.value
    .map((item) => {
      const values = Object.values(item.params || {}).join(',')
      return values ? `${item.key}(${values})` : item.key
    })
    .filter(Boolean)
  return `${market.value} · ${loadedSymbol.value || symbolInput.value} · ${interval.value}；叠加：${
    list.length ? list.join(', ') : '无'
  }`
})

const { addToast } = useToast()
const marketsStore = useMarketsStore()
const research = useResearchStore()
const route = useRoute()
const router = useRouter()
const charts = useChartsStore()
charts.init()

/** Chart tabs are page state now: a chart is an object, not a research session. */
function chartQueryOf(tab: { id: string; market: string; interval: string; symbol: string }) {
  return { chart: tab.id, market: tab.market, interval: tab.interval, ...(tab.symbol ? { symbol: tab.symbol } : {}) }
}

function switchChart(tab: { id: string; market: string; interval: string; symbol: string }) {
  charts.activate(tab.id)
  void router.push({ path: '/markets', query: chartQueryOf(tab) })
}

function newChart() {
  const tab = charts.create()
  switchChart(tab)
}

function closeChart(tab: { id: string; market: string; interval: string; symbol: string }) {
  const wasActive = tab.id === charts.activeId
  const next = charts.remove(tab.id)
  if (!wasActive) return
  const target = charts.tabs.find(item => item.id === next)
  if (target) switchChart(target)
}

// A chart tab supplies its own instrument; the route only carries it so links
// and tab labels stay shareable. Props win over the query at mount time.
const props = withDefaults(
  defineProps<{
    chartId?: string
    market?: string
    symbol?: string
    interval?: string
  }>(),
  { chartId: '', market: '', symbol: '', interval: '' },
)

/**
 * The query this chart may write to the URL.
 *
 * A chart is replaced by another one while its own in-flight work (a symbol
 * load, a queued interval change) is still finishing. Writing `{...route.query}`
 * from that late callback would carry the NEW chart's id with the OLD
 * instrument. So a write is dropped once the URL names a different chart.
 */
function ownQuery(patch: Record<string, any>): Record<string, any> | null {
  const current = String(route.query.chart || '')
  if (props.chartId && current && current !== props.chartId) return null
  return { ...route.query, ...patch }
}

function ownReplace(patch: Record<string, any>) {
  const query = ownQuery(patch)
  if (query) void router.replace({ query })
}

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
const showLibrary = ref(false)
const pickerTab = ref<'all' | 'indicators' | 'custom'>('all')
const settingsId = ref('')
const focusedId = ref('')
const activeKey = ref('')
const params = ref<Record<string, number>>({})
let instanceSeq = 0

const market = ref(props.market || String(route.query.market || research.market || 'cn_a'))
const interval = ref(props.interval || String(route.query.interval || '1d'))
type ChartRange = '1y' | '3y' | '5y' | 'all'
const chartRange = ref<ChartRange>(
  ((): ChartRange => {
    const stored = String(localStorage.getItem('af.chartRange') || '')
    return stored === '3y' || stored === '5y' || stored === 'all' ? stored : '1y'
  })(),
)
const priceMode = ref<'adjusted' | 'raw'>(
  localStorage.getItem('af.chartPriceMode') === 'raw' ? 'raw' : 'adjusted',
)
const showEvents = ref(localStorage.getItem('af.chartEvents') === '1')
const showStats = ref(localStorage.getItem('af.chartStats') !== '0')
const compareSymbol = ref('')
const compareData = ref<any>(null)
const compareLoading = ref(false)
let compareSeq = 0
const overlayRun = ref(String(route.query.run || ''))
const overlayData = ref<any>(null)
const overlayLoading = ref(false)
const showOverlayPicker = ref(false)
const overlayRuns = ref<any[]>([])
const overlayRunsLoading = ref(false)
const instrumentQuality = ref<any>(null)
const factorName = ref('')
const factorData = ref<any>(null)
const factorLoading = ref(false)
let factorSeq = 0
const priceScale = ref<'linear' | 'log'>(
  localStorage.getItem('af.chartPriceScale') === 'log' ? 'log' : 'linear',
)
const priceUnit = ref<'value' | 'percent'>(
  localStorage.getItem('af.chartPriceUnit') === 'percent' ? 'percent' : 'value',
)
const showTable = ref(false)
const drawTool = ref<'none' | 'hline' | 'trendline' | 'rect'>('none')
const drawings = ref<any[]>([])
let pendingDraw: { date: string; price: number } | null = null
let drawClickHandler: ((event: any) => void) | null = null
const replayPosition = ref({ shares: 0, avg: 0, cash: 100000 })
const replayRealized = ref(0)
const REPLAY_CASH = 100000
const indicatorUniverse = ref('all')
const placeholders = DEFAULT_SYMBOLS
const { last: lastSymbol, remember: rememberSymbol } = useLastEntity('symbol')
const lastForMarket = lastSymbol.value.startsWith(`${market.value}:`)
  ? lastSymbol.value.slice(market.value.length + 1)
  : ''
const symbolInput = ref(String(props.symbol || route.query.symbol || lastForMarket || placeholders[market.value] || ''))

watch(market, (key) => {
  research.apply({ market: key })
  if (String(route.query.market || '') !== key) {
    ownReplace({ market: key })
  }
  const allowed = marketsStore.intervalsFor(key)
  if (!allowed.includes(interval.value)) interval.value = allowed[0] || '1d'
  selectedSymbol.value = null
  symbolInput.value = placeholders[key] || ''
  if (route.query.symbol) {
    ownReplace({ market: key, symbol: undefined })
  }
  chartData.value = null
  loadedSymbol.value = ''
  results.value = {}
  symbolOptions.value = []
  symbolOpen.value = false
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
let symbolTimer: number | undefined
let symbolSeq = 0
const symbolFocused = ref(false)
const symbolInputEl = ref<HTMLInputElement | null>(null)


const showCreate = ref(false)
const saving = ref(false)
const createError = ref('')
const draft = ref({ name: '', formula: 'EMA(CLOSE,12)-EMA(CLOSE,26)', panel: 'subpanel', description: '' })

const chartData = ref<any>(null)
// The instrument the chart actually shows; the input is only a command box, so
// typing a search must not move the header or start polling that text.
const loadedSymbol = ref('')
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
let liveStream: EventSource | null = null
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
const displayLivePrice = computed<number | null>(() =>
  priceMode.value === 'raw' ? quotePrice.value : liveAdjustedPrice.value,
)

function barSeries(field: 'open' | 'high' | 'low' | 'close' | 'volume') {
  const bars = (chartData.value?.bars || {}) as Record<string, (number | null)[]>
  if (priceMode.value === 'raw' && field !== 'volume') {
    return bars[`raw_${field}`] || bars[field] || []
  }
  return bars[field] || []
}

const priceBase = computed(() => {
  const closes = barSeries('close') as (number | null)[]
  for (const value of closes) {
    const number = Number(value)
    if (Number.isFinite(number) && number > 0) return number
  }
  return null
})

function toDisplay(value: number | null | undefined) {
  if (value === null || value === undefined) return null
  const number = Number(value)
  if (!Number.isFinite(number)) return null
  const base = priceBase.value
  if (priceUnit.value !== 'percent' || !base) return number
  return (number / base - 1) * 100
}

function toDisplaySeries(values: (number | null)[]) {
  return values.map(value => toDisplay(value))
}

function fromDisplay(value: number | null) {
  if (value === null || !Number.isFinite(value)) return null
  const base = priceBase.value
  if (priceUnit.value !== 'percent' || !base) return value
  return base * (1 + value / 100)
}

function drawingKey(tsCode: string) {
  return `af.drawings.${market.value}:${tsCode}:${interval.value}`
}

function readDrawings(tsCode: string) {
  try {
    const raw = JSON.parse(localStorage.getItem(drawingKey(tsCode)) || '[]')
    return Array.isArray(raw) ? raw.filter(item => item && typeof item.kind === 'string') : []
  } catch {
    return []
  }
}

function persistDrawings() {
  if (!loadedSymbol.value) return
  try {
    localStorage.setItem(drawingKey(loadedSymbol.value), JSON.stringify(drawings.value))
  } catch {
    /* storage may be unavailable */
  }
}

function undoDrawing() {
  drawings.value.pop()
  persistDrawings()
  renderChart()
}

function clearDrawings() {
  drawings.value = []
  persistDrawings()
  renderChart()
}

const ADJUSTMENT_LABEL = computed(() => {
  if (priceMode.value === 'raw') return t('Raw prices')
  if (market.value === 'crypto') return t('Unadjusted (no corporate actions)')
  return t('Back-adjusted')
})

/** Corporate actions are visible as a step in the stored adjustment factor. */
const adjustmentEvents = computed(() => {
  const dates = (chartData.value?.dates || []) as string[]
  const factors = (chartData.value?.bars?.factor || []) as (number | null)[]
  const out: { date: string; ratio: number }[] = []
  for (let index = 1; index < factors.length; index += 1) {
    const prev = Number(factors[index - 1])
    const next = Number(factors[index])
    if (!Number.isFinite(prev) || !Number.isFinite(next) || prev <= 0 || next <= 0) continue
    const ratio = next / prev
    if (Math.abs(ratio - 1) > 1e-4) out.push({ date: dates[index], ratio })
  }
  return out
})

const ANN_FACTOR: Record<string, number> = {
  '1m': 252 * 240,
  '5m': 252 * 48,
  '15m': 252 * 16,
  '30m': 252 * 8,
  '1H': 252 * 4,
  '4H': 252,
  '1d': 252,
  '1w': 52,
}

function mean(values: number[]) {
  return values.reduce((sum, value) => sum + value, 0) / values.length
}

const qualityIssue = computed(() => {
  const quality = instrumentQuality.value
  return Boolean(
    quality &&
      (Number(quality.missing_count || 0) > 0 ||
        Number(quality.stale_days ?? 0) > 3 ||
        Number(quality.bad_factor || 0) > 0),
  )
})
const qualityTitle = computed(() => {
  const quality = instrumentQuality.value
  if (!quality) return ''
  const missing = (quality.missing_dates || []).slice(0, 8).join(', ')
  return [
    `${t('Sessions')}: ${quality.sessions}, ${t('rows')}: ${quality.rows}`,
    `${t('Missing')}: ${quality.missing_count}${missing ? ` (${missing})` : ''}`,
    `${t('Stale days')}: ${quality.stale_days ?? '—'}`,
    `${t('Bad factor rows')}: ${quality.bad_factor}`,
  ].join('\n')
})

const chartStats = computed(() => {
  const closes = (barSeries('close') as (number | null)[])
    .map(value => Number(value))
    .filter(value => Number.isFinite(value) && value > 0)
  if (closes.length < 3) return null
  const returns: number[] = []
  for (let index = 1; index < closes.length; index += 1) {
    returns.push(closes[index] / closes[index - 1] - 1)
  }
  const avg = mean(returns)
  const variance = returns.length > 1 ? mean(returns.map(value => (value - avg) ** 2)) : 0
  const std = Math.sqrt(variance)
  const factor = ANN_FACTOR[interval.value] || 252
  const sharpe = std > 0 ? (avg / std) * Math.sqrt(factor) : null
  let peak = closes[0]
  let maxDrawdown = 0
  for (const value of closes) {
    peak = Math.max(peak, value)
    maxDrawdown = Math.min(maxDrawdown, value / peak - 1)
  }
  const skew = std > 0
    ? mean(returns.map(value => ((value - avg) / std) ** 3))
    : null
  const kurt = std > 0
    ? mean(returns.map(value => ((value - avg) / std) ** 4)) - 3
    : null
  let autocorr: number | null = null
  if (returns.length > 3) {
    const lagged = returns.slice(0, -1)
    const current = returns.slice(1)
    const ma = mean(lagged)
    const mb = mean(current)
    const sa = Math.sqrt(mean(lagged.map(value => (value - ma) ** 2)))
    const sb = Math.sqrt(mean(current.map(value => (value - mb) ** 2)))
    if (sa > 0 && sb > 0) {
      autocorr = mean(lagged.map((value, index) => ((value - ma) / sa) * ((current[index] - mb) / sb)))
    }
  }
  return {
    bars: closes.length,
    totalReturn: closes[closes.length - 1] / closes[0] - 1,
    annualVol: std * Math.sqrt(factor),
    sharpe,
    maxDrawdown,
    skew,
    kurt,
    autocorr,
    best: Math.max(...returns),
    worst: Math.min(...returns),
  }
})

const compareActive = computed(() => Boolean(compareData.value && compareSymbol.value.trim()))

async function loadCompare() {
  const code = compareSymbol.value.trim()
  const seq = ++compareSeq
  if (!code) {
    compareData.value = null
    renderChart()
    return
  }
  compareLoading.value = true
  try {
    const res = (await marketsApi.series(market.value, code, interval.value, {
      range: chartRange.value,
      points: 2000,
    })) as any
    if (seq !== compareSeq) return
    compareData.value = res
    renderChart()
  } catch (e: any) {
    if (seq !== compareSeq) return
    compareData.value = null
    addToast(e?.response?.data?.detail || t('Could not load the comparison symbol'), 'error')
    renderChart()
  } finally {
    if (seq === compareSeq) compareLoading.value = false
  }
}

/** Carry a higher-timeframe series forward onto the chart's bar timestamps. */
function alignSeries(
  chartTimes: number[],
  sourceTimes: number[],
  values: (number | null)[],
) {
  const out: (number | null)[] = []
  if (!sourceTimes.length) {
    const offset = Math.max(0, values.length - chartTimes.length)
    return chartTimes.map((_, index) => values[index + offset] ?? null)
  }
  let cursor = 0
  let last: number | null = null
  for (const time of chartTimes) {
    while (cursor < sourceTimes.length && sourceTimes[cursor] <= time) {
      const value = values[cursor]
      if (value !== null && value !== undefined && Number.isFinite(Number(value))) {
        last = Number(value)
      }
      cursor += 1
    }
    out.push(last)
  }
  return out
}

/** The comparison close rebased onto the main series' first aligned close. */
function comparePrices() {
  const data = chartData.value
  const other = compareData.value
  if (!data || !other?.bars?.close) return []
  const map = new Map<string, number>()
  ;(other.dates || []).forEach((date: string, index: number) => {
    const value = Number(other.bars.close[index])
    if (Number.isFinite(value) && value > 0) map.set(String(date).slice(0, 16), value)
  })
  const main = barSeries('close')
  let base: number | null = null
  let otherBase: number | null = null
  for (let index = 0; index < (data.dates || []).length; index += 1) {
    const value = map.get(String(data.dates[index]).slice(0, 16))
    const own = Number(main[index])
    if (value != null && Number.isFinite(own) && own > 0) {
      base = own
      otherBase = value
      break
    }
  }
  if (base === null || otherBase === null) return []
  return (data.dates as string[]).map((date) => {
    const value = map.get(String(date).slice(0, 16))
    return value == null ? null : (value / otherBase) * base
  })
}

const overlayMarkers = computed(() => {
  const markers = overlayData.value?.markers || []
  return markers.map((marker: any) => ({
    coord: [String(marker.trade_date).slice(0, 16), toDisplay(Number(marker.price))],
    value: marker.side === 'buy' ? 'B' : 'S',
    symbol: 'arrow',
    symbolSize: 12,
    symbolRotate: marker.side === 'buy' ? 0 : 180,
    itemStyle: { color: marker.side === 'buy' ? '#059669' : '#dc2626' },
    label: { show: false },
  }))
})

async function loadOverlay(runId = overlayRun.value) {
  const id = String(runId || '').trim()
  if (!id) {
    overlayData.value = null
    overlayRun.value = ''
    renderChart()
    return
  }
  overlayLoading.value = true
  try {
    const res = (await backtestApi.overlay(
      id,
      loadedSymbol.value || symbolInput.value,
      2000,
    )) as any
    overlayData.value = res
    overlayRun.value = id
    ownReplace({ run: id })
    renderChart()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load the backtest overlay'), 'error')
  } finally {
    overlayLoading.value = false
  }
}

function clearOverlay() {
  overlayData.value = null
  overlayRun.value = ''
  ownReplace({ run: undefined })
  renderChart()
}

async function openOverlayPicker() {
  showOverlayPicker.value = true
  overlayRunsLoading.value = true
  try {
    const res = (await backtestApi.runs(
      50,
      '',
      0,
      loadedSymbol.value || symbolInput.value,
    )) as any
    overlayRuns.value = (res?.runs || []).filter((run: any) => run.status === 'completed')
  } catch {
    overlayRuns.value = []
  } finally {
    overlayRunsLoading.value = false
  }
}

function pickOverlay(run: any) {
  showOverlayPicker.value = false
  void loadOverlay(run.run_id)
}

const factorAligned = computed(() => {
  if (!factorData.value?.values || !chartData.value?.times?.length) return []
  return alignSeries(
    chartData.value.times as number[],
    factorData.value.times || [],
    factorData.value.values || [],
  )
})
const factorHasValues = computed(() => factorAligned.value.some(value => value !== null))

async function loadFactor() {
  const name = factorName.value.trim()
  const seq = ++factorSeq
  if (!name) {
    factorData.value = null
    renderChart()
    return
  }
  factorLoading.value = true
  try {
    const res = (await factorsApi.series(name, {
      market: market.value,
      symbol: loadedSymbol.value || symbolInput.value,
      universe: marketsStore.defaultUniverse(market.value),
      interval: interval.value,
      range: chartRange.value,
    })) as any
    if (seq !== factorSeq) return
    factorData.value = res
    renderChart()
  } catch (e: any) {
    if (seq !== factorSeq) return
    factorData.value = null
    addToast(e?.response?.data?.detail || t('Could not load the factor'), 'error')
    renderChart()
  } finally {
    if (seq === factorSeq) factorLoading.value = false
  }
}

function clearFactor() {
  factorName.value = ''
  factorData.value = null
  renderChart()
}

function applyChartAction(action: any) {
  const type = String(action?.type || '')
  if (type === 'add_indicator' && action.key) {
    addIndicator(String(action.key), action.params || {}, action.panel)
    if (action.interval) {
      const added = [...activeIndicators.value]
        .reverse()
        .find(instance => instance.key === String(action.key))
      if (added) updateIndicator(added.id, { interval: String(action.interval) })
    }
    return
  }
  if (type === 'remove_indicator' && action.key) {
    for (const instance of [...activeIndicators.value]) {
      if (instance.key === String(action.key)) removeIndicator(instance.id)
    }
    return
  }
  if (type === 'set_range' && action.range) {
    chartRange.value = String(action.range) as ChartRange
    return
  }
  if (type === 'set_compare') {
    compareSymbol.value = String(action.symbol || '')
    void loadCompare()
    return
  }
  if (type === 'set_factor') {
    factorName.value = String(action.factor || '')
    void loadFactor()
    return
  }
  if (type === 'set_price_mode' && action.mode) {
    priceMode.value = action.mode === 'raw' ? 'raw' : 'adjusted'
    return
  }
  if (type === 'set_events') {
    showEvents.value = Boolean(action.enabled)
  }
}

async function sendToStrategy() {  if (!loadedSymbol.value) {
    addToast(t('Pick an instrument first'), 'error')
    return
  }
  try {
    const res = (await strategiesApi.blank({
      name: `${loadedSymbol.value} · ${interval.value}`,
      market: market.value,
      universe: marketsStore.defaultUniverse(market.value),
      interval: interval.value,
    })) as any
    const id = res?.strategy?.strategy_id
    if (!id) throw new Error('no strategy id')
    await router.push({ path: '/strategies', query: { id } })
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not create a strategy from this chart'), 'error')
  }
}

const tableSeries = computed(() => {
  const out: { label: string; values: (number | null)[] }[] = []
  for (const instance of activeIndicators.value) {
    const row = results.value[instance.id]
    if (!row?.series) continue
    for (const [output, values] of Object.entries(
      row.series as Record<string, (number | null)[]>,
    )) {
      out.push({
        label: `${row.label || instance.key}${paramsLabel(instance)}:${output}`,
        values,
      })
    }
  }
  return out
})

const tableRows = computed(() => {
  const data = chartData.value
  if (!data?.dates?.length) return []
  const opens = barSeries('open') as (number | null)[]
  const highs = barSeries('high') as (number | null)[]
  const lows = barSeries('low') as (number | null)[]
  const closes = barSeries('close') as (number | null)[]
  const volumes = barSeries('volume') as (number | null)[]
  const start = Math.max(0, data.dates.length - 500)
  const rows: any[] = []
  for (let index = start; index < data.dates.length; index += 1) {
    rows.push({
      date: data.dates[index],
      open: opens[index] ?? null,
      high: highs[index] ?? null,
      low: lows[index] ?? null,
      close: closes[index] ?? null,
      volume: volumes[index] ?? null,
      cells: tableSeries.value.map(column => column.values[index] ?? null),
    })
  }
  return rows
})

function fmtCell(value: number | null) {
  return value === null || value === undefined ? '—' : Number(value).toFixed(3)
}

function toggleLog() {
  priceScale.value = priceScale.value === 'log' ? 'linear' : 'log'
  if (priceScale.value === 'log') priceUnit.value = 'value'
}

function togglePercent() {
  priceUnit.value = priceUnit.value === 'percent' ? 'value' : 'percent'
  if (priceUnit.value === 'percent') priceScale.value = 'linear'
}

function exportCsv() {  const data = chartData.value
  if (!data?.dates?.length) return
  const fields = ['open', 'high', 'low', 'close', 'volume', 'factor']
  const headers = ['date', ...fields]
  const rows: (string | number | null)[][] = []
  const seriesColumns: { name: string; values: (number | null)[] }[] = []
  for (const instance of activeIndicators.value) {
    const row = results.value[instance.id]
    if (!row?.series) continue
    for (const [output, values] of Object.entries(row.series as Record<string, (number | null)[]>)) {
      seriesColumns.push({
        name: `${row.label || instance.key}${paramsLabel(instance)}:${output}`,
        values,
      })
    }
  }
  headers.push(...seriesColumns.map(column => column.name))
  for (let index = 0; index < data.dates.length; index += 1) {
    const bars = data.bars as Record<string, (number | null)[]>
    rows.push([
      data.dates[index],
      ...fields.map(field => bars[field]?.[index] ?? null),
      ...seriesColumns.map(column => column.values[index] ?? null),
    ])
  }
  const escape = (value: unknown) => {
    const text = value === null || value === undefined ? '' : String(value)
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
  }
  const csv = [headers, ...rows].map(row => row.map(escape).join(',')).join('\n')
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `${market.value}-${loadedSymbol.value || 'symbol'}-${interval.value}.csv`
  link.click()
  URL.revokeObjectURL(url)
}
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
  reference: 'price',
  output2: '',
  operator2: 'above',
  threshold2: 0,
  reference2: 'price',
  logic: 'and' as 'and' | 'or',
  interval_seconds: 300,
  interval: '',
})
const versionsList = ref<any[]>([])
const versionFormula = ref('')
const versionNote = ref('')
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null
let cardObserver: ResizeObserver | null = null
let chartFitRaf = 0
let lastAvailable = 0

function availableChartHeight() {
  if (!chartCard.value || !chartEl.value) return 520
  const formulaH = active.value ? 34 : 0
  if (document.fullscreenElement === chartCard.value) {
    return Math.max(320, chartCard.value.clientHeight - chartEl.value.offsetTop - formulaH - 12)
  }
  const canvas = chartCard.value.parentElement
  if (!canvas) return 520
  const canvasRect = canvas.getBoundingClientRect()
  const cardRect = chartCard.value.getBoundingClientRect()
  const roomForCard = canvasRect.height - (cardRect.top - canvasRect.top) - 12
  return Math.max(320, roomForCard - chartEl.value.offsetTop - formulaH - 12)
}

function scheduleChartFit() {
  if (chartFitRaf) cancelAnimationFrame(chartFitRaf)
  chartFitRaf = requestAnimationFrame(() => {
    chartFitRaf = 0
    if (!chartEl.value || !chartCard.value) return
    if (Math.abs(availableChartHeight() - lastAvailable) > 24) renderChart()
    else chart?.resize()
  })
}

watch(replayMode, () => scheduleChartFit())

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

function marketLabelOf(key: string) {
  return marketsStore.markets.find(row => row.market === key)?.label || key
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
    interval: '',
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
    interval: item.interval ? String(item.interval) : '',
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
  } catch {
    // A corrupted layout falls back to the default pair.
  }
  if (!activeIndicators.value.length) activeIndicators.value = defaultLayout()
  focusedId.value = activeIndicators.value[0]?.id || ''
  syncFocus()
}

function saveLayout() {
  try {
    localStorage.setItem(
      LAYOUT_KEY,
      JSON.stringify({ v: 3, indicators: activeIndicators.value }),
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
  if (activeIndicators.value.length >= 40) {
    addToast(t('At most 40 indicators on one chart'), 'error')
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
  if (patch.params || patch.interval !== undefined) {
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

function openLibrary(tab: 'all' | 'indicators' | 'custom' = 'all') {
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
  ownReplace({ alert: alertId })
}

async function openAlertChart(alert: any) {
  symbolInput.value = alert.symbol
  if (alert.market) market.value = alert.market
  if (alert.indicator_key) addIndicator(alert.indicator_key, alert.params || {})
  const query = ownQuery({ market: market.value, symbol: alert.symbol })
  if (query) await router.replace({ path: '/markets', query })
  await nextTick()
  void load()
}

function clearAlertFocus() {
  const query = ownQuery({ alert: undefined })
  if (query) void router.replace({ query })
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

function alertCondition(form: {
  output: string
  operator: string
  threshold: number
  reference: string
}): any {
  if (String(form.operator).startsWith('cross')) {
    return {
      output: form.output,
      operator: form.operator,
      reference: form.reference || 'price',
    }
  }
  return { output: form.output, operator: form.operator, threshold: Number(form.threshold) }
}

function alertRuleText(alert: any) {
  const rule = alert.rule || {}
  const conditions = rule.conditions?.length ? rule.conditions : [rule]
  const joiner = rule.logic === 'or' ? ' OR ' : ' AND '
  return conditions
    .map((item: any) => {
      const right = String(item.operator || '').startsWith('cross')
        ? item.reference || 'price'
        : item.threshold
      return `${item.output} ${t(item.operator || '')} ${right}`
    })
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
  const condition = alertCondition({
    output: alertForm.value.output,
    operator: alertForm.value.operator,
    threshold: alertForm.value.threshold,
    reference: alertForm.value.reference,
  })
  const rule = alertForm.value.output2
    ? {
        logic: alertForm.value.logic,
        conditions: [
          condition,
          alertCondition({
            output: alertForm.value.output2,
            operator: alertForm.value.operator2,
            threshold: alertForm.value.threshold2,
            reference: alertForm.value.reference2,
          }),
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
      interval: alertForm.value.interval || interval.value,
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

function openAlerts() {
  showAlerts.value = true
  if (!alertForm.value.interval) alertForm.value.interval = interval.value
  if (activeKey.value && catalog.value.some(item => item.key === activeKey.value)) {
    alertForm.value.indicator_key = activeKey.value
    syncAlertForm()
  }
  if (selectedSymbol.value?.symbol) symbolInput.value = selectedSymbol.value.symbol
  void loadAlerts()
}

function toggleAlerts() {
  if (showAlerts.value) {
    showAlerts.value = false
    return
  }
  openAlerts()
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

function onSymbolFocus() {
  symbolFocused.value = true
  // Typing replaces the current code instead of appending to it.
  symbolInputEl.value?.select()
  // Focusing browses the market instead of re-filtering by the symbol already
  // in the box, so every pair is reachable without typing first.
  queueSymbolSearch('')
}

function onSymbolClick() {
  // The focus handler already queued a browse for the click that focused the
  // box; only a later click (the box keeps focus after a pick) reopens it.
  if (symbolOpen.value || symbolTimer) return
  symbolFocused.value = true
  queueSymbolSearch(symbolInput.value.trim() === loadedSymbol.value ? '' : symbolInput.value)
}

function onSymbolInput() {
  queueSymbolSearch(symbolInput.value)
}

function queueSymbolSearch(text: string) {
  if (symbolTimer) window.clearTimeout(symbolTimer)
  const q = text.trim()
  const seq = ++symbolSeq
  // Typing hits the API per keystroke; wait for a pause and drop stale replies.
  symbolTimer = window.setTimeout(async () => {
    symbolTimer = undefined
    try {
      const res = (await indicatorsApi.symbols(market.value, q, 200)) as any
      if (seq !== symbolSeq || !symbolFocused.value) return
      symbolQuery.value = q
      symbolOptions.value = res.symbols || []
      symbolOpen.value = true
    } catch {
      if (seq !== symbolSeq || !symbolFocused.value) return
      symbolQuery.value = q
      symbolOptions.value = []
    }
  }, 150)
}

function syncSymbolQuery(symbol: string) {
  rememberSymbol(`${market.value}:${symbol}`)
  if (String(route.query.symbol || '') === symbol) return
  ownReplace({ symbol })
}

function pickSymbol(row: IndicatorSymbol) {
  selectedSymbol.value = row
  symbolInput.value = row.symbol
  symbolOpen.value = false
  symbolQuery.value = ''
  symbolSeq += 1
  syncSymbolQuery(row.symbol)
  if (overlayData.value) clearOverlay()
  void load()
}

function closeSymbolMenuSoon() {
  window.setTimeout(() => { symbolFocused.value = false; symbolOpen.value = false }, 120)
}

function closeSymbolMenu() {
  symbolFocused.value = false
  symbolOpen.value = false
  symbolSeq += 1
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
    ownReplace({ interval: interval.value })
  }
  liveQuote.value = null
  applySoon()
})
watch(chartRange, (value) => {
  localStorage.setItem('af.chartRange', value)
  applySoon()
})
watch(priceMode, (value) => {
  localStorage.setItem('af.chartPriceMode', value)
  closeReplay()
  renderChart()
  syncLiveMarker()
})
watch(priceScale, (value) => {
  localStorage.setItem('af.chartPriceScale', value)
  closeReplay()
  renderChart()
})
watch(priceUnit, (value) => {
  localStorage.setItem('af.chartPriceUnit', value)
  closeReplay()
  renderChart()
})
watch(drawTool, (tool) => {
  pendingDraw = null
  if (chartEl.value) chartEl.value.style.cursor = tool === 'none' ? '' : 'crosshair'
})
watch(showEvents, (value) => {
  localStorage.setItem('af.chartEvents', value ? '1' : '0')
  renderChart()
})
watch(showStats, (value) => {
  localStorage.setItem('af.chartStats', value ? '1' : '0')
})

let valuesSeq = 0
const syncingHistory = ref(false)
const syncError = ref('')
const intradayRefreshedAt = new Map<string, number>()

async function loadQuality(tsCode: string) {
  const seq = valuesSeq
  try {
    const res = (await marketsApi.instrumentQuality(
      market.value,
      tsCode,
      interval.value,
      120,
    )) as any
    if (seq === valuesSeq) instrumentQuality.value = res
  } catch {
    if (seq === valuesSeq) instrumentQuality.value = null
  }
}

async function refreshStaleBars(tsCode: string) {
  if (market.value === 'cn_a' && interval.value === '1d') return
  const key = `${market.value}:${tsCode}:${interval.value}`
  if (Date.now() - (intradayRefreshedAt.get(key) || 0) < 15 * 60 * 1000) return
  const times = (chartData.value?.times || []) as number[]
  const last = Number(times[times.length - 1] || 0)
  const staleDays = interval.value === '1d' ? 3 : 0
  if (!intradayStep.value && Date.now() - last < staleDays * 86400000) return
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
  const seq = ++valuesSeq
  loading.value = true
  syncError.value = ''
  try {
    const primary = activeIndicators.value.filter(
      instance => !instance.interval || instance.interval === interval.value,
    )
    const mtf = activeIndicators.value.filter(
      instance => instance.interval && instance.interval !== interval.value,
    )
    const response: any = primary.length
      ? await indicatorsApi.valuesBatch({
          market: market.value,
          symbol: tsCode,
          interval: interval.value,
          range: chartRange.value,
          points: chartRange.value === 'all' ? 2000 : 1200,
          indicators: primary.map(instance => ({
            id: instance.id,
            key: instance.key,
            params: instance.params,
          })),
        })
      : await marketsApi.series(market.value, tsCode, interval.value, {
          range: chartRange.value,
          points: chartRange.value === 'all' ? 2000 : 1200,
        })
    if (seq !== valuesSeq) return
    const payload = primary.length
      ? response
      : { ...response, name: '', series: [] }
    const times: number[] = payload.times || []
    chartData.value = {
      dates: payload.dates || [],
      bars: payload.bars || {},
      times,
      name: payload.name || '',
      downsampled: Boolean(payload.downsampled),
      sourcePoints: Number(payload.source_points || 0),
      bucket: Number(payload.bucket || 1),
    }
    loadedSymbol.value = tsCode
    drawings.value = readDrawings(tsCode)
    const next: Record<string, any> = {}
    for (const row of payload.series || []) next[row.id] = row

    const groups = new Map<string, ActiveIndicator[]>()
    for (const instance of mtf) {
      const key = String(instance.interval)
      groups.set(key, [...(groups.get(key) || []), instance])
    }
    await Promise.all(
      [...groups.entries()].map(async ([groupInterval, instances]) => {
        try {
          const res: any = await indicatorsApi.valuesBatch({
            market: market.value,
            symbol: tsCode,
            interval: groupInterval,
            range: chartRange.value,
            points: 1200,
            indicators: instances.map(instance => ({
              id: instance.id,
              key: instance.key,
              params: instance.params,
            })),
          })
          if (seq !== valuesSeq) return
          for (const row of res.series || []) {
            const aligned: Record<string, (number | null)[]> = {}
            for (const [output, values] of Object.entries(
              (row.series || {}) as Record<string, (number | null)[]>,
            )) {
              aligned[output] = alignSeries(times, res.times || [], values)
            }
            next[row.id] = { ...row, series: aligned, interval: groupInterval }
          }
        } catch (error: any) {
          if (seq !== valuesSeq) return
          addToast(
            error?.response?.data?.detail || t('Could not compute the higher-timeframe indicator'),
            'error',
          )
        }
      }),
    )
    if (seq !== valuesSeq) return
    results.value = next
    loading.value = false
    await nextTick()
    if (seq !== valuesSeq) return
    renderChart()
    startLiveQuote()
    syncSymbolQuery(tsCode)
    void refreshStaleBars(tsCode)
    void loadQuality(tsCode)
    if (compareActive.value) void loadCompare()
    if (factorName.value.trim()) void loadFactor()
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
    loadedSymbol.value = ''
    results.value = {}
    loading.value = false
    addToast(
      syncError.value || e?.response?.data?.detail || t('Could not compute the indicator'),
      'error',
    )
  }
}

async function refreshQuote() {
  const symbol = loadedSymbol.value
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
  if (liveStream) liveStream.close()
  liveStream = null
  quoteSeq += 1
}

/**
 * Subscribe to the quote push stream while the chart is open and not replaying.
 * The server pushes only when a value changes, so a flat market costs nothing.
 */
function startLiveQuote() {
  stopLiveQuote()
  liveQuote.value = null
  liveError.value = ''
  liveLoading.value = false
  if (replayMode.value) return
  if (!loadedSymbol.value) return
  liveLoading.value = true
  const symbol = loadedSymbol.value
  const source = new EventSource(
    streamUrl('/api/markets/quotes/stream', { market: market.value, symbols: symbol }),
  )
  liveStream = source
  source.addEventListener('quote', (event: MessageEvent) => {
    if (liveStream !== source || loadedSymbol.value !== symbol) return
    let payload: any = null
    try {
      payload = JSON.parse(event.data)
    } catch {
      return
    }
    const quote = payload?.quotes?.[symbol]
    if (!quote) return
    liveQuote.value = quote
    liveError.value = ''
    liveLoading.value = false
    syncLiveMarker()
    updateLiveCandle()
  })
  source.addEventListener('ready', () => {
    if (liveStream === source) liveLoading.value = false
  })
  source.onerror = () => {
    if (liveStream !== source) return
    liveLoading.value = false
    liveError.value = t('Realtime quote unavailable')
  }
}

watch(replayMode, () => startLiveQuote())

async function toggleFullscreen() {  const el = chartCard.value
  if (!el) return
  try {
    if (document.fullscreenElement) await document.exitFullscreen()
    else await el.requestFullscreen()
  } catch {
    /* fullscreen may be unavailable */
  }
}

function barCloseAt(index: number) {
  const closes = barSeries('close') as (number | null)[]
  const value = Number(closes[index])
  return Number.isFinite(value) && value > 0 ? value : null
}

const replayPrice = computed(() => barCloseAt(Math.min(replayIndex.value, replayDates.value.length - 1)))
const replayEquity = computed(
  () => replayPosition.value.cash + replayPosition.value.shares * (replayPrice.value || 0),
)
const replayPnlPct = computed(() => replayEquity.value / REPLAY_CASH - 1)

function resetReplayPosition() {
  replayPosition.value = { shares: 0, avg: 0, cash: REPLAY_CASH }
  replayRealized.value = 0
}

function replayBuy() {
  const price = replayPrice.value
  if (!price) return
  const shares = 100
  const cost = shares * price
  if (cost > replayPosition.value.cash) return
  const position = replayPosition.value
  const totalShares = position.shares + shares
  position.avg = (position.avg * position.shares + cost) / totalShares
  position.shares = totalShares
  position.cash -= cost
}

function replaySellAll() {
  const price = replayPrice.value
  const position = replayPosition.value
  if (!price || !position.shares) return
  replayRealized.value += (price - position.avg) * position.shares
  position.cash += price * position.shares
  position.shares = 0
  position.avg = 0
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
  if (showAlerts.value) showAlerts.value = false
  resetReplayPosition()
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
  const price = toDisplay(displayLivePrice.value)
  if (!liveQuote.value || price === null || replayMode.value) return null
  return {
    symbol: 'none',
    silent: true,
    data: [
      {
        yAxis: price,
        lineStyle: { color: '#f59e0b', type: 'dashed', width: 1 },
        label: {
          formatter: priceUnit.value === 'percent' ? `${price.toFixed(2)}%` : price.toFixed(2),
          position: 'insideEndTop',
          fontSize: 9,
          color: '#b45309',
        },
      },
    ],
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
  const open = toDisplaySeries(barSeries('open') as (number | null)[])
  const close = toDisplaySeries(barSeries('close') as (number | null)[])
  const low = toDisplaySeries(barSeries('low') as (number | null)[])
  const high = toDisplaySeries(barSeries('high') as (number | null)[])
  const candles = dates.map((_, index) => [
    open[index] ?? null,
    close[index] ?? null,
    low[index] ?? null,
    high[index] ?? null,
  ])
  chart.setOption({
    series: [{ id: 'price', data: candles, markLine: liveMarkLine() || { data: [] } }],
  })
}

function appendLiveBar(label: string) {
  const data = chartData.value
  const price = displayLivePrice.value
  if (!data || price === null) return
  const quote = liveQuote.value || {}
  const scale = priceMode.value === 'raw' ? 1 : liveFactor.value
  const intraday = Boolean(intradayStep.value)
  const rawOpen = Number(quote.open)
  const rawHigh = Number(quote.high)
  const rawLow = Number(quote.low)
  const open = intraday ? price : rawOpen > 0 ? rawOpen * scale : price
  const high = intraday ? price : Math.max(price, rawHigh > 0 ? rawHigh * scale : price)
  const low = intraday ? price : Math.min(price, rawLow > 0 ? rawLow * scale : price)
  const volume = intraday ? 0 : Number(quote.volume || 0)
  data.dates.push(label)
  const times = (data.times = data.times || [])
  const stampValue = Number(quote.as_of || 0)
  times.push(stampValue > 1e12 ? stampValue : stampValue * 1000)
  const bars = data.bars as Record<string, any[]>
  bars.open = [...(bars.open || []), open]
  bars.high = [...(bars.high || []), high]
  bars.low = [...(bars.low || []), low]
  bars.close = [...(bars.close || []), price]
  bars.volume = [...(bars.volume || []), volume]
  if (priceMode.value === 'raw') {
    bars.raw_open = [...(bars.raw_open || []), open]
    bars.raw_high = [...(bars.raw_high || []), high]
    bars.raw_low = [...(bars.raw_low || []), low]
    bars.raw_close = [...(bars.raw_close || []), price]
  }
  redrawWithZoom()
}

function lastBarTimestamp() {
  const times = (chartData.value?.times || []) as number[]
  const last = Number(times[times.length - 1])
  return Number.isFinite(last) && last > 0 ? last : null
}

/** Keep the forming candle in step with the quote; the server has no live bar. */
function updateLiveCandle() {
  if (!chartData.value?.dates?.length || displayLivePrice.value === null || replayMode.value) return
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
  const price = displayLivePrice.value
  if (!(price > 0)) return
  const closeField = priceMode.value === 'raw' ? 'raw_close' : 'close'
  const highField = priceMode.value === 'raw' ? 'raw_high' : 'high'
  const lowField = priceMode.value === 'raw' ? 'raw_low' : 'low'
  const openField = priceMode.value === 'raw' ? 'raw_open' : 'open'
  const closeValues = (bars[closeField] || bars.close || []) as (number | null)[]
  const highValues = (bars[highField] || bars.high || []) as (number | null)[]
  const lowValues = (bars[lowField] || bars.low || []) as (number | null)[]
  const openValues = (bars[openField] || bars.open || []) as (number | null)[]
  closeValues[index] = price
  const prevHigh = Number(highValues[index])
  const prevLow = Number(lowValues[index])
  highValues[index] = prevHigh > 0 ? Math.max(prevHigh, price) : price
  lowValues[index] = prevLow > 0 ? Math.min(prevLow, price) : price
  const prevOpen = Number(openValues[index])
  if (!(prevOpen > 0)) openValues[index] = price
  syncPriceSeries()
}

function renderChart() {
  if (!chartEl.value) return
  if (!chart || chart.getDom() !== chartEl.value) {
    chart?.dispose()
    chart = echarts.init(chartEl.value)
    observer?.disconnect()
    observer = new ResizeObserver(() => scheduleChartFit())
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
  const showFactor = Boolean(factorData.value) && factorHasValues.value
  const paneCount = subpanels.length + (showFactor ? 1 : 0)

  const top = 30
  const bottom = 26
  const available = availableChartHeight()
  const volumeH = Math.max(60, Math.round(available * 0.12))
  const subH = Math.max(90, Math.round(available * 0.17))
  const gap = 12
  const chrome = top + bottom + gap + volumeH + paneCount * (gap + subH)
  const priceH = Math.max(180, available - chrome)
  const height = chrome + priceH
  chartEl.value.style.height = `${height}px`
  lastAvailable = available
  chart.resize()

  const grids: any[] = [{ left: 14, right: 62, top, height: priceH }]
  let cursor = top + priceH + gap
  const volumeIdx = 1
  grids.push({ left: 14, right: 62, top: cursor, height: volumeH })
  cursor += volumeH + gap
  const subIndexes: number[] = []
  for (const _sub of subpanels) {
    subIndexes.push(grids.length)
    grids.push({ left: 14, right: 62, top: cursor, height: subH })
    cursor += subH + gap
  }
  let factorIndex = -1
  if (showFactor) {
    factorIndex = grids.length
    grids.push({ left: 14, right: 62, top: cursor, height: subH })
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
          position: 'right' as const,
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
          type: (index === 0 && priceScale.value === 'log' ? 'log' : 'value') as
            | 'log'
            | 'value',
          gridIndex: index,
          position: 'right' as const,
          scale: true,
          logBase: 10,
          axisLabel: {
            fontSize: 9,
            color: '#6b7280',
            formatter:
              index === 0 && priceUnit.value === 'percent'
                ? (value: number) => `${value.toFixed(1)}%`
                : undefined,
          },
          splitLine: { lineStyle: { color: '#f0f2f5' } },
        },
  )

  const series: any[] = []
  const legend: string[] = []

  const priceOpen = toDisplaySeries((barSeries('open') as (number | null)[]).slice(0, limit))
  const priceClose = toDisplaySeries((barSeries('close') as (number | null)[]).slice(0, limit))
  const priceLow = toDisplaySeries((barSeries('low') as (number | null)[]).slice(0, limit))
  const priceHigh = toDisplaySeries((barSeries('high') as (number | null)[]).slice(0, limit))
  const candles = dates.map((_, index) => [
    priceOpen[index] ?? null,
    priceClose[index] ?? null,
    priceLow[index] ?? null,
    priceHigh[index] ?? null,
  ])
  const eventMarkers = showEvents.value
    ? adjustmentEvents.value
        .filter(event => dates.includes(event.date))
        .map(event => ({
          coord: [event.date, priceHigh[dates.indexOf(event.date)] ?? null],
          value: 'A',
          itemStyle: { color: '#6366f1' },
          label: { fontSize: 9, color: '#fff' },
          symbolSize: 16,
        }))
    : []
  const markPoints = priceMode.value === 'adjusted'
    ? [...eventMarkers, ...overlayMarkers.value]
    : eventMarkers
  const markLineItems: any[] = []
  const liveLine = liveMarkLine()
  if (liveLine) markLineItems.push(...liveLine.data)
  for (const drawing of drawings.value) {
    if (drawing.kind !== 'hline') continue
    const price = toDisplay(Number(drawing.price))
    if (price === null) continue
    markLineItems.push({
      yAxis: price,
      lineStyle: { color: '#2563eb', type: 'solid', width: 1 },
      label: {
        formatter:
          priceUnit.value === 'percent'
            ? `${price.toFixed(1)}%`
            : Number(drawing.price).toFixed(2),
        position: 'insideEndTop',
        fontSize: 9,
        color: '#1d4ed8',
      },
    })
  }
  const rectangles = drawings.value
    .filter(
      drawing =>
        drawing.kind === 'rect' && dates.includes(drawing.d1) && dates.includes(drawing.d2),
    )
    .map(drawing => [
      { coord: [drawing.d1, toDisplay(Number(drawing.p1))] },
      { coord: [drawing.d2, toDisplay(Number(drawing.p2))] },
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
    markLine: { symbol: 'none', silent: true, data: markLineItems },
    markPoint: markPoints.length ? { data: markPoints } : undefined,
    markArea: rectangles.length
      ? { silent: true, itemStyle: { color: 'rgba(37, 99, 235, 0.08)' }, data: rectangles }
      : undefined,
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
        data: toDisplaySeries(outputValues.slice(0, limit)),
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

  const comparison = comparePrices()
  if (comparison.length) {
    const name = `${compareSymbol.value.trim()} (${t('rebased')})`
    legend.push(name)
    series.push({
      name,
      type: 'line',
      data: toDisplaySeries(comparison.slice(0, limit)),
      xAxisIndex: 0,
      yAxisIndex: 0,
      showSymbol: false,
      smooth: false,
      lineStyle: { width: 1.5, color: '#0ea5e9', type: 'dashed' },
      itemStyle: { color: '#0ea5e9' },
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

  if (showFactor && factorIndex >= 0) {
    series.push({
      name: `ƒ ${factorData.value.factor}`,
      type: 'line',
      data: factorAligned.value.slice(0, limit),
      xAxisIndex: factorIndex,
      yAxisIndex: factorIndex,
      showSymbol: false,
      connectNulls: true,
      lineStyle: { width: 1.5, color: '#8b5cf6' },
      itemStyle: { color: '#8b5cf6' },
    })
  }

  for (const drawing of drawings.value) {
    if (drawing.kind !== 'trendline') continue
    if (!dates.includes(drawing.d1) || !dates.includes(drawing.d2)) continue
    series.push({
      type: 'line',
      data: [
        [drawing.d1, toDisplay(Number(drawing.p1))],
        [drawing.d2, toDisplay(Number(drawing.p2))],
      ],
      xAxisIndex: 0,
      yAxisIndex: 0,
      showSymbol: true,
      symbolSize: 4,
      silent: true,
      lineStyle: { color: '#2563eb', width: 1.5 },
      itemStyle: { color: '#2563eb' },
    })
  }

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
  if (drawClickHandler) chart.getZr().off('click', drawClickHandler)
  drawClickHandler = (event: any) => {
    if (replayMode.value || drawTool.value === 'none') return
    const converted = chart!.convertFromPixel({ xAxisIndex: 0, yAxisIndex: 0 }, [
      event.offsetX,
      event.offsetY,
    ])
    if (!Array.isArray(converted)) return
    const index = Math.round(Number(converted[0]))
    const price = fromDisplay(Number(converted[1]))
    const date = dates[index]
    if (!date || price === null || !Number.isFinite(price)) return
    if (drawTool.value === 'hline') {
      drawings.value.push({ kind: 'hline', price })
      persistDrawings()
      renderChart()
      return
    }
    if (!pendingDraw) {
      pendingDraw = { date, price }
      addToast(t('Pick the second point of the drawing'), 'info')
      return
    }
    drawings.value.push({
      kind: drawTool.value,
      d1: pendingDraw.date,
      p1: pendingDraw.price,
      d2: date,
      p2: price,
    })
    pendingDraw = null
    persistDrawings()
    renderChart()
  }
  chart.getZr().on('click', drawClickHandler)
  requestAnimationFrame(() => chart?.resize())
}

function onResize() {
  scheduleChartFit()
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
  if (overlayRun.value) void loadOverlay(overlayRun.value)
  const panel = String(route.query.panel || '')
  if (panel === 'indicators') showIndicatorLibrary.value = true
  if (panel === 'alerts') openAlerts()
  if (chartCard.value) {
    cardObserver = new ResizeObserver(() => scheduleChartFit())
    cardObserver.observe(chartCard.value)
  }
  booting = false
  window.addEventListener('resize', onResize)
  window.addEventListener('keydown', onReplayKey)
})

onUnmounted(() => {
  // A tab switch unmounts this chart; drop in-flight responses so a late load
  // cannot write its symbol back into the next tab's URL.
  valuesSeq += 1
  if (applyTimer) window.clearTimeout(applyTimer)
  if (replayTimer) window.clearInterval(replayTimer)
  stopLiveQuote()
  window.removeEventListener('resize', onResize)
  window.removeEventListener('keydown', onReplayKey)
  observer?.disconnect()
  observer = null
  cardObserver?.disconnect()
  cardObserver = null
  if (chartFitRaf) cancelAnimationFrame(chartFitRaf)
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div class="chart-page">
    <WorkbenchLayout
      flush
      :browser-label="t('Charts')"
    >
      <template #browser>
        <div class="chart-browser">
          <div class="chart-browser-head">
            <span class="chart-browser-title">{{ t('Charts') }}</span>
            <button class="btn btn-xs" :title="t('New chart')" @click="newChart">+</button>
          </div>
          <div class="chart-browser-list">
            <button
              v-for="tab in charts.tabs"
              :key="tab.id"
              class="chart-browser-row"
              :class="{ active: tab.id === (route.query.chart || charts.activeId) }"
              @click="switchChart(tab)"
            >
              <span class="chart-browser-label">{{ tab.symbol || t('Chart') }}</span>
              <span class="chart-browser-meta">{{ marketLabelOf(tab.market) }} · {{ tab.interval }}</span>
              <span
                v-if="charts.tabs.length > 1"
                class="chart-browser-close"
                role="button"
                @click.stop="closeChart(tab)"
              >×</span>
            </button>
          </div>
        </div>
      </template>

      <template #canvas>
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
        <button class="btn btn-xs" :disabled="!replayPrice" @click="replayBuy">{{ t('Buy 100') }}</button>
        <button class="btn btn-xs" :disabled="!replayPosition.shares" @click="replaySellAll">{{ t('Sell all') }}</button>
        <span class="replay-pnl mono">
          {{ t('Cash') }} {{ replayPosition.cash.toFixed(0) }}
          · {{ t('Shares') }} {{ replayPosition.shares }}
          · <span :class="replayPnlPct >= 0 ? 'up' : 'down'">{{ (replayPnlPct * 100).toFixed(2) }}%</span>
        </span>
        <button class="btn btn-xs" @click="closeReplay">{{ t('Exit replay') }}</button>
      </div>
      <span class="sub">{{ t('Space play/pause · ←/→ step · Esc exit. Replay shows only bars up to the selected date; indicators use full history.') }}</span>
    </div>

    <div v-if="catalogError" class="app-error-banner">
      <span>{{ catalogError }}</span>
      <button class="btn btn-xs" @click="loadCatalog">{{ t('Retry') }}</button>
    </div>

    <Teleport to="#af-artifact-head">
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
            ref="symbolInputEl"
            v-model="symbolInput"
            class="param-input mono symbol-input"
            :placeholder="t(placeholders[market] || 'symbol')"
            @focus="onSymbolFocus"
            @click="onSymbolClick"
            @input="onSymbolInput"
            @keyup.enter="load()"
            @keydown.esc="closeSymbolMenu"
            @blur="closeSymbolMenuSoon"
          />
          <div v-if="symbolOpen" class="symbol-menu">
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
            <div v-if="!symbolOptions.length" class="symbol-row symbol-empty">
              {{ symbolQuery ? t('No matching instruments') : t('No instruments in this market') }}
            </div>
          </div>
        </div>
        <span v-if="selectedSymbol?.name" class="sub symbol-name">{{ selectedSymbol.name }}</span>
        <span class="chart-symbol mono">{{ loadedSymbol || symbolInput }} · {{ interval }} · {{ t(marketLabel()) }}</span>
        <span class="chart-symbol sub">{{ ADJUSTMENT_LABEL }}</span>
        <span
          v-if="chartData?.downsampled"
          class="chart-symbol sub"
          :title="t('Bars are aggregated into buckets for display')"
        >{{ t('sampled') }} {{ chartData.sourcePoints }}→{{ chartData.dates.length }}</span>
        <span v-if="overlayData" class="chart-symbol sub">
          {{ t('Run') }} {{ overlayRun.slice(0, 8) }} · B{{ overlayData.counts?.buy || 0 }} S{{ overlayData.counts?.sell || 0 }}
        </span>
        <span
          v-if="qualityIssue"
          class="chart-symbol sub warn"
          :title="qualityTitle"
        >{{ t('Gaps') }} {{ instrumentQuality?.missing_count }} · {{ t('Stale') }} {{ instrumentQuality?.stale_days ?? '—' }}d</span>

        <div class="chart-range">
          <select v-model="chartRange" class="select-sm" :title="t('History range')">
            <option value="1y">{{ t('1Y') }}</option>
            <option value="3y">{{ t('3Y') }}</option>
            <option value="5y">{{ t('5Y') }}</option>
            <option value="all">{{ t('All') }}</option>
          </select>
          <button
            class="btn btn-xs"
            :class="{ 'btn-primary': priceMode === 'raw' }"
            :title="t('Adjusted / raw prices')"
            @click="priceMode = priceMode === 'raw' ? 'adjusted' : 'raw'"
          >{{ priceMode === 'raw' ? t('Raw') : t('Adj') }}</button>
          <button
            class="btn btn-xs"
            :class="{ 'btn-primary': priceScale === 'log' }"
            :title="t('Logarithmic price axis')"
            @click="toggleLog"
          >log</button>
          <button
            class="btn btn-xs"
            :class="{ 'btn-primary': priceUnit === 'percent' }"
            :title="t('Percent axis rebased to the first bar')"
            @click="togglePercent"
          >%</button>
          <button class="btn btn-xs" :title="t('Data table')" @click="showTable = true">▤</button>
          <button
            class="btn btn-xs"
            :title="t('Open the factor screener')"
            @click="router.push({ path: '/factors', query: { view: 'screener', market } })"
          >{{ t('Screener') }}</button>
          <button
            class="btn btn-xs"
            :class="{ 'btn-primary': showEvents }"
            :title="t('Corporate actions')"
            @click="showEvents = !showEvents"
          >A</button>
          <select v-model="drawTool" class="select-sm" :title="t('Drawing tool')">
            <option value="none">{{ t('Draw off') }}</option>
            <option value="hline">{{ t('Horizontal line') }}</option>
            <option value="trendline">{{ t('Trend line') }}</option>
            <option value="rect">{{ t('Rectangle') }}</option>
          </select>
          <button v-if="drawings.length" class="btn btn-xs" :title="t('Undo drawing')" @click="undoDrawing">↶</button>
          <button v-if="drawings.length" class="btn btn-xs" :title="t('Clear drawings')" @click="clearDrawings">⨯</button>
          <button class="btn btn-xs" :title="t('Export CSV')" @click="exportCsv">CSV</button>
          <button
            class="btn btn-xs"
            :title="t('Create a strategy from this chart')"
            @click="sendToStrategy"
          >→ {{ t('Strategy') }}</button>
        </div>
        <div class="compare-box">
          <input
            v-model="compareSymbol"
            class="param-input mono compare-input"
            :placeholder="t('Compare…')"
            @keyup.enter="loadCompare"
          />
          <button class="btn btn-xs" :disabled="compareLoading" @click="loadCompare">
            {{ compareLoading ? '…' : '↗' }}
          </button>
          <button
            v-if="compareActive"
            class="btn btn-xs"
            :title="t('Clear comparison')"
            @click="compareSymbol = ''; compareData = null; renderChart()"
          >×</button>
        </div>
        <div class="compare-box">
          <input
            v-model="factorName"
            class="param-input mono compare-input"
            :placeholder="t('Factor…')"
            @keyup.enter="loadFactor"
          />
          <button class="btn btn-xs" :disabled="factorLoading" @click="loadFactor">
            {{ factorLoading ? '…' : 'ƒ' }}
          </button>
          <button v-if="factorData" class="btn btn-xs" :title="t('Clear factor')" @click="clearFactor">×</button>
        </div>

        <div class="toolbar-live">
          <template v-if="replayMode">
            <span class="live-dot"></span>
            <span class="sub">{{ t('Live quotes pause during replay') }}</span>
          </template>
          <template v-else>
            <span class="live-dot" :class="{ on: quotePrice !== null }"></span>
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
          </template>
        </div>
        <div class="chart-actions">
          <button class="btn btn-xs" :disabled="!chartData" @click="openReplay">{{ t('Replay') }}</button>
          <button
            class="btn btn-xs"
            :class="{ 'btn-primary': showAlerts }"
            @click="toggleAlerts"
          >{{ t('Alerts') }}</button>
          <button class="btn btn-xs" @click="toggleFullscreen">{{ t('Fullscreen') }}</button>
          <button
            class="btn btn-xs"
            :class="{ 'btn-primary': overlayData }"
            :disabled="overlayLoading"
            :title="t('Overlay a completed backtest run')"
            @click="openOverlayPicker"
          >{{ t('Backtest') }}</button>
          <button v-if="overlayData" class="btn btn-xs" @click="clearOverlay">×</button>
          <button class="btn btn-xs" :class="{ 'btn-primary': showStats }" @click="showStats = !showStats">{{ t('Stats') }}</button>
          <PythonIndicatorScripts @refresh="loadCatalog" />
          <button class="btn btn-xs btn-primary" @click="openLibrary('all')">
            {{ t('Indicators') }}
          </button>
          <button
            class="btn btn-xs"
            :title="t('Reset layout')"
            :aria-label="t('Reset layout')"
            @click="resetLayout"
          >↺</button>
        </div>
      </div>
    </Teleport>

    <div ref="chartCard" class="card indicator-main">
      <div class="chart-stage">
      <div class="chart-legend">
        <div v-if="!activeIndicators.length" class="legend-empty">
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

      </div>

      <div v-if="legendMenuId" class="menu-scrim" @click="legendMenuId = ''"></div>

        <div v-if="loading" class="placeholder">
          <p>{{ syncingHistory ? t('Fetching bars for this interval…') : t('Computing…') }}</p>
        </div>
        <div v-else-if="!chartData" class="placeholder">
          <p>{{ catalogError ? t('The indicator library could not be loaded.') : t('No data loaded.') }}</p>
        </div>
        <div v-else ref="chartEl" class="indicator-chart"></div>
      </div>

        <div v-if="active" class="formula">
          <span class="chip-name">{{ t('Formula') }}</span>
          <span class="mono">{{ active.formula }}</span>
        </div>
    </div>

    <div v-if="showStats && chartStats" class="card chart-stats">
      <div class="stat">
        <span class="stat-label">{{ t('Total return') }}</span>
        <span class="stat-value mono" :class="chartStats.totalReturn >= 0 ? 'up' : 'down'">
          {{ (chartStats.totalReturn * 100).toFixed(2) }}%
        </span>
      </div>
      <div class="stat">
        <span class="stat-label">{{ t('Annualized vol') }}</span>
        <span class="stat-value mono">{{ (chartStats.annualVol * 100).toFixed(1) }}%</span>
      </div>
      <div class="stat">
        <span class="stat-label">{{ t('Sharpe') }}</span>
        <span class="stat-value mono">{{ chartStats.sharpe === null ? '—' : chartStats.sharpe.toFixed(2) }}</span>
      </div>
      <div class="stat">
        <span class="stat-label">{{ t('Max drawdown') }}</span>
        <span class="stat-value mono down">{{ (chartStats.maxDrawdown * 100).toFixed(1) }}%</span>
      </div>
      <div class="stat">
        <span class="stat-label">{{ t('Skew') }}</span>
        <span class="stat-value mono">{{ chartStats.skew === null ? '—' : chartStats.skew.toFixed(2) }}</span>
      </div>
      <div class="stat">
        <span class="stat-label">{{ t('Excess kurtosis') }}</span>
        <span class="stat-value mono">{{ chartStats.kurt === null ? '—' : chartStats.kurt.toFixed(2) }}</span>
      </div>
      <div class="stat">
        <span class="stat-label">{{ t('Autocorr (1)') }}</span>
        <span class="stat-value mono">{{ chartStats.autocorr === null ? '—' : chartStats.autocorr.toFixed(3) }}</span>
      </div>
      <div class="stat">
        <span class="stat-label">{{ t('Bars') }}</span>
        <span class="stat-value mono">{{ chartStats.bars }}</span>
      </div>
      <div v-if="compareActive" class="stat">
        <span class="stat-label">{{ t('Compared with') }}</span>
        <span class="stat-value mono">{{ compareSymbol.trim() }}</span>
      </div>
    </div>

      </template>

    </WorkbenchLayout>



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
          :intervals="marketsStore.intervalsFor(market)"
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
      v-if="showTable"
      :title="t('Data table')"
      size="lg"
      @close="showTable = false"
    >
      <div class="table-scroll" style="max-height: 65vh">
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Date') }}</th>
              <th class="num">O</th>
              <th class="num">H</th>
              <th class="num">L</th>
              <th class="num">C</th>
              <th class="num">V</th>
              <th v-for="column in tableSeries" :key="column.label" class="num">{{ column.label }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in tableRows" :key="row.date">
              <td class="mono">{{ row.date }}</td>
              <td class="num mono">{{ fmtCell(row.open) }}</td>
              <td class="num mono">{{ fmtCell(row.high) }}</td>
              <td class="num mono">{{ fmtCell(row.low) }}</td>
              <td class="num mono">{{ fmtCell(row.close) }}</td>
              <td class="num mono">{{ fmtCell(row.volume) }}</td>
              <td v-for="(cell, index) in row.cells" :key="index" class="num mono">{{ fmtCell(cell) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </AfModal>

    <AfModal
      v-if="showOverlayPicker"
      :title="t('Overlay a backtest run')"
      size="lg"
      @close="showOverlayPicker = false"
    >
      <div v-if="overlayRunsLoading" class="placeholder"><p>{{ t('Loading…') }}</p></div>
      <div v-else-if="!overlayRuns.length" class="placeholder">
        <p>{{ t('No completed runs for this symbol.') }}</p>
      </div>
      <div v-else class="table-scroll">
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Run') }}</th>
              <th>{{ t('Strategy') }}</th>
              <th>{{ t('Period') }}</th>
              <th class="num">{{ t('Return') }}</th>
              <th class="num">{{ t('Sharpe') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="run in overlayRuns" :key="run.run_id" class="row-click" @click="pickOverlay(run)">
              <td class="mono">{{ String(run.run_id).slice(0, 8) }}</td>
              <td>{{ run.name || run.strategy_id }}</td>
              <td class="mono">{{ run.start_date }} → {{ run.end_date }}</td>
              <td class="num mono">{{ run.metrics?.total_return != null ? (run.metrics.total_return * 100).toFixed(1) + '%' : '—' }}</td>
              <td class="num mono">{{ run.metrics?.sharpe != null ? run.metrics.sharpe.toFixed(2) : '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </AfModal>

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
      :custom-total="customTotal"
      :initial-tab="pickerTab"
      @close="showLibrary = false"
      @add-indicator="addIndicator"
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
/* The workbench fills its parent, so this wrapper must have a height of its
   own; without it the chart's fit loop measures an auto-height parent and
   grows the canvas on every resize. */
.chart-page {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.chart-page > :deep(.workbench) { flex: 1; min-height: 0; }

.chart-browser { display: flex; flex-direction: column; gap: 8px; height: 100%; min-height: 0; }
.chart-browser-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex: none;
}
.chart-browser-title { font-size: 12px; font-weight: 600; color: var(--text); }
.chart-browser-list { flex: 1; min-height: 0; overflow: auto; display: flex; flex-direction: column; gap: 1px; }
.chart-browser-row {
  display: flex;
  align-items: baseline;
  gap: 6px;
  width: 100%;
  padding: 5px 6px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text);
  font-size: 11.5px;
  text-align: left;
  cursor: pointer;
}
.chart-browser-row:hover { background: var(--hover); }
.chart-browser-row.active { background: color-mix(in srgb, var(--primary) 9%, transparent); }
.chart-browser-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chart-browser-meta { margin-left: auto; font-size: 9.5px; color: var(--text2); white-space: nowrap; }
.chart-browser-close {
  width: 14px;
  height: 14px;
  display: inline-grid;
  place-items: center;
  border-radius: 3px;
  color: var(--text2);
  font-size: 12px;
  line-height: 1;
  opacity: 0.5;
}
.chart-browser-close:hover { opacity: 1; background: var(--hover); }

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
  min-width: 240px;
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
.symbol-row .mono { flex: 0 0 auto; }
.symbol-row .result-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.symbol-row:hover { background: var(--hover); }
.symbol-empty {
  cursor: default;
  color: var(--text2);
  line-height: 1.4;
}
.symbol-empty:hover { background: transparent; }
.alert-symbol {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 2px 8px;
  border: 1px solid var(--border);
  border-radius: 5px;
  font-size: 11px;
}
.indicator-main { padding: 12px; flex: none; display: flex; flex-direction: column; position: relative; }
.indicator-chart { width: 100%; height: 520px; min-height: 320px; }
.chart-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.alerts-backdrop { position: fixed; inset: 0; z-index: 70; background: rgba(15, 23, 42, 0.28); display: flex; justify-content: flex-end; }
.alerts-drawer { width: min(760px, 96vw); height: 100%; overflow-y: auto; background: var(--bg); padding: 12px; border-left: 1px solid var(--border); box-shadow: -12px 0 30px rgba(15, 23, 42, 0.18); }
.alerts-drawer-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.alerts-drawer-head h3 { margin: 0; font-size: 14px; }
.alerts-drawer :deep(.card) { box-shadow: none; }
.chart-toolbar {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  align-content: center;
  gap: 8px;
  padding: 6px 0 6px 12px;
}
.chart-toolbar .symbol-name { font-size: 11px; }
.chart-symbol { font-size: 11px; color: var(--text2); }
.chart-symbol.warn { color: #b45309; }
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
.chart-stage { position: relative; }
.chart-legend {
  position: absolute;
  top: 4px;
  left: 10px;
  z-index: 20;
  display: flex;
  flex-direction: column;
  gap: 0;
  max-width: calc(100% - 80px);
  padding: 0;
  background: transparent;
  border: none;
  border-radius: 0;
  box-shadow: none;
  color: var(--text);
  text-shadow: 0 0 3px rgba(255, 255, 255, 0.9);
}
.legend-head { display: flex; align-items: center; justify-content: flex-end; gap: 6px; min-height: 13px; }
.legend-head .link-btn { border: none; background: transparent; color: var(--text2); font-size: 9px; cursor: pointer; padding: 0; opacity: 0.55; }
.legend-head .link-btn:hover { opacity: 1; color: var(--primary); }
.legend-empty { display: flex; align-items: center; gap: 10px; padding: 2px 0; }
.legend-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 18px;
  padding: 0 2px;
  font-size: 11px;
  border-radius: 3px;
}
.legend-row:hover { background: rgba(255, 255, 255, 0.62); }
.legend-row.muted { opacity: 0.45; }
.legend-dot { width: 6px; height: 6px; border-radius: 1px; flex: none; }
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
.legend-params { font-weight: 400; color: var(--text2); font-size: 10px; margin-left: 2px; }
.legend-val { font-size: 10px; color: var(--text2); white-space: nowrap; }
.legend-note { font-size: 9px; color: var(--text2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 220px; }
.legend-icon { border: none; background: transparent; color: var(--text2); cursor: pointer; font-size: 10px; padding: 0 1px; opacity: 0; transition: opacity 0.1s; }
.legend-row:hover .legend-icon { opacity: 0.8; }
.legend-icon:hover { opacity: 1; color: var(--text); }
.legend-more { position: relative; display: inline-flex; opacity: 0; transition: opacity 0.1s; }
.legend-row:hover .legend-more { opacity: 1; }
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
.alerts-drawer :deep(.card) { box-shadow: none; }.replay-bar { display: flex; flex-direction: column; gap: 6px; margin-bottom: 10px; padding: 8px 12px; }
.replay-controls { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.replay-date-input { width: 140px; }
.replay-date { font-size: 11px; color: var(--text2); }
.replay-pnl { font-size: 11px; color: var(--text2); }
.replay-pnl .up { color: var(--red); }
.replay-pnl .down { color: var(--green); }
.chart-range { display: flex; align-items: center; gap: 4px; }
.compare-box { display: flex; align-items: center; gap: 4px; }
.compare-input { width: 110px; }
.chart-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 22px;
  padding: 8px 12px;
  margin-top: 8px;
}
.chart-stats .stat { display: flex; align-items: baseline; gap: 6px; }
.chart-stats .stat-label { font-size: 10px; color: var(--text2); }
.chart-stats .stat-value { font-size: 12px; font-weight: 600; }
.chart-stats .up { color: var(--red); }
.chart-stats .down { color: var(--green); }
</style>
