<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { jobsApi } from '../services/jobs'
import { onRealtime } from '../composables/useRealtime'
import { backtestApi } from '../services/backtest'
import SweepResults from '../components/strategies/SweepResults.vue'
import type { BacktestRun } from '../services/backtest'
import { strategiesApi } from '../services/strategies'
import type { StrategyRow } from '../services/strategies'
import { useToast } from '../stores/toast'
import { t } from '../i18n'
import { useRoute, useRouter } from 'vue-router'
import AsyncState from '../components/AsyncState.vue'
import TablePager from '../components/TablePager.vue'
import BacktestBatches from '../components/backtest/BacktestBatches.vue'
import BacktestMetricsGrid from '../components/backtest/BacktestMetricsGrid.vue'
import BacktestMonthlyReturns from '../components/backtest/BacktestMonthlyReturns.vue'
import BacktestTradesTable from '../components/backtest/BacktestTradesTable.vue'
import BacktestRiskPanels from '../components/backtest/BacktestRiskPanels.vue'

const { addToast } = useToast()
const route = useRoute()
const router = useRouter()

const strategies = ref<StrategyRow[]>([])
const runs = ref<BacktestRun[]>([])
const strategyRuns = ref<BacktestRun[]>([])
const strategyRunsTotal = ref(0)
const runsQuery = ref('')
function strategyLabel(id: string) {
  return strategies.value.find(item => item.strategy_id === id)?.strategy_name || id || '—'
}
const batchFilter = computed(() => String(route.query.batch || ''))
const batchDetail = ref<any>(null)
const runsPage = ref(1)
const runsPageSize = ref(25)
const runsLoading = ref(false)
let runsTimer: number | undefined
const strategyId = ref('')
const runFormEl = ref<HTMLElement | null>(null)
const openRunId = ref('')
const startDate = ref('')
const endDate = ref('')
const initialCash = ref(1_000_000)
const running = ref(false)
const loadingRun = ref(false)
const loading = ref(false)
const loadError = ref('')
const pageTitle = computed(() => {
  if (openRunId.value) return 'Backtest run'
  return view.value === 'batches' ? 'Parameter sweeps' : 'All backtests'
})
const detail = ref<any>(null)
const chartEl = ref<HTMLElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null
let unsubscribeJobs: (() => void) | null = null

const activeJob = ref<any>(null)
const failedJob = ref<any>(null)
const queueJobs = ref<any[]>([])
const showBatch = ref(false)
const batchTopN = ref('10, 20, 50')
const batchWeights = ref('0.05, 0.1, 0.2')
const batchId = ref('')
const batchInfo = ref<any>(null)
const batchRows = ref<any[]>([])
const batchListPage = ref(1)
const batchListPageSize = 10
const batchListTotal = ref(0)
const batchListLoading = ref(false)

async function loadBatches() {
  batchListLoading.value = true
  try {
    const res: any = await backtestApi.batches(
      batchListPageSize,
      (batchListPage.value - 1) * batchListPageSize
    )
    batchRows.value = res.batches || []
    batchListTotal.value = Number(res.total || batchRows.value.length)
  } catch {
    batchRows.value = []
  } finally {
    batchListLoading.value = false
  }
}

function changeBatchListPage(page: number) {
  batchListPage.value = page
  void loadBatches()
}
const dismissedFailures = new Set<string>()
const reportedFailures = new Set<string>()
const compareIds = ref<string[]>([])
const comparison = ref<any[]>([])
const compareEl = ref<HTMLElement | null>(null)
let compareChart: echarts.ECharts | null = null
let openToken = 0
let activeJobId = ''
const metrics = computed<Record<string, number>>(() => detail.value?.run?.metrics || {})
const hasEquity = computed(() => (detail.value?.equity || []).length > 0)
const strategy = computed(
  () => strategies.value.find(s => s.strategy_id === strategyId.value) || null,
)
const isCodeStrategy = computed(() => (strategy.value as any)?.engine === 'code')
const view = computed(() => {
  const raw = String(route.query.view || '')
  return raw === 'batches' || raw === 'batch' ? 'batches' : 'runs'
})
const runsByStrategy = computed(() => {
  const map: Record<string, BacktestRun[]> = {}
  for (const run of runs.value) (map[run.strategy_id] ||= []).push(run)
  return map
})

function timeValue(value: any): number {
  const stamp = Date.parse(String(value || ''))
  return Number.isFinite(stamp) ? stamp : 0
}

function mergeRuns(list: BacktestRun[]) {
  const keep = runs.value.filter(run => run.strategy_id !== strategyId.value)
  runs.value = [...list, ...keep].sort((a, b) => timeValue(b.created_at) - timeValue(a.created_at))
}

async function loadStrategyRuns(id = strategyId.value, resetPage = false) {
  if (resetPage) runsPage.value = 1
  runsLoading.value = true
  try {
    const res = (await backtestApi.runs(
      runsPageSize.value,
      id,
      (runsPage.value - 1) * runsPageSize.value,
      runsQuery.value
    )) as unknown as {
      runs: BacktestRun[]
      total: number
    }
    if (id !== strategyId.value) return
    strategyRuns.value = res.runs || []
    strategyRunsTotal.value = Number(res.total || strategyRuns.value.length)
    mergeRuns(strategyRuns.value)
  } catch {
    if (id === strategyId.value) strategyRuns.value = []
  } finally {
    runsLoading.value = false
  }
}

function onRunsSearch() {
  if (runsTimer) window.clearTimeout(runsTimer)
  runsTimer = window.setTimeout(() => loadStrategyRuns(strategyId.value, true), 250)
}

function changeRunsPage(page: number) {
  runsPage.value = page
  void loadStrategyRuns()
}

function changeRunsSize(size: number) {
  runsPageSize.value = size
  runsPage.value = 1
  void loadStrategyRuns()
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const [s, r] = await Promise.all([
      strategiesApi.list() as unknown as Promise<{ strategies: StrategyRow[] }>,
      backtestApi.runs(500) as unknown as Promise<{ runs: BacktestRun[] }>,
    ])
    strategies.value = s.strategies || []
    runs.value = r.runs || []
    if (batchFilter.value) {
      const [batchRuns, batchInfo] = await Promise.all([
        backtestApi.runs(500, '', 0, '', '', '', batchFilter.value) as unknown as Promise<any>,
        jobsApi.batch(batchFilter.value) as unknown as Promise<any>,
      ])
      batchDetail.value = batchInfo
      strategyRuns.value = batchRuns.runs || []
      strategyRunsTotal.value = Number(batchRuns.total || strategyRuns.value.length)
    } else {
      await loadStrategyRuns(strategyId.value)
    }
  } catch (e: any) {
    loadError.value = e?.response?.data?.detail || t('Failed to load backtests')
  } finally {
    loading.value = false
  }
}

function rememberFailure(job: any) {
  if (
    !job ||
    job.status !== 'failed' ||
    dismissedFailures.has(job.id) ||
    reportedFailures.has(job.id)
  ) {
    return
  }
  reportedFailures.add(job.id)
  failedJob.value = job
  addToast(
    t('Backtest failed: {error}', { error: job.error || t('unknown error') }),
    'error',
    8000
  )
}

function dismissFailure() {
  if (failedJob.value) dismissedFailures.add(failedJob.value.id)
  failedJob.value = null
}

function jobIsActive(job: any) {
  return !!job && (job.status === 'queued' || job.status === 'running')
}

async function pollJob() {
  const sid = strategyId.value
  if (!sid) return
  try {
    const res = (await backtestApi.jobs(50, sid)) as any
    if (sid !== strategyId.value) return
    const jobs = (res.jobs || []) as any[]
    jobs.forEach((job: any) => knownJobStatus.set(job.id, job.status))
    const hadActive = queueJobs.value.length > 0
    queueJobs.value = jobs.filter(jobIsActive)
    if (hadActive && !queueJobs.value.length) {
      await loadStrategyRuns(sid)
    }
    if (batchId.value) {
      try {
        const batchRes = (await backtestApi.batchDetail(batchId.value)) as any
        if (sid === strategyId.value) batchInfo.value = batchRes
      } catch {
        /* the batch may have been pruned */
      }
    }
    const wasTracking = !!activeJob.value || !!activeJobId
    const current = activeJobId
      ? jobs.find(job => job.id === activeJobId)
      : jobs.find(job => jobIsActive(job))
    if (jobIsActive(current)) {
      activeJobId = current.id
      activeJob.value = current
      return
    }
    activeJob.value = null
    if (wasTracking && !current) return
    if (wasTracking) {
      activeJobId = ''
      if (current?.status === 'failed') {
        rememberFailure(current)
      } else if (current?.status === 'cancelled') {
        addToast(t('Backtest cancelled'), 'info')
      } else if (current?.status === 'completed') {
        failedJob.value = null
        addToast(t('Backtest completed'), 'success')
      }
      await load()
      return
    }
    const latest = jobs[0]
    const newestRun = strategyRuns.value[0]
    const failureIsNewer =
      !newestRun || timeValue(latest?.created_at) > timeValue(newestRun.created_at)
    if (failureIsNewer) rememberFailure(latest)
  } catch {
    /* transient */
  }
}

async function startRun() {
  if (!strategyId.value) {
    addToast(t('Pick a strategy first'), 'error')
    return
  }
  running.value = true
  try {
    const res = (await backtestApi.run({
      strategy_id: strategyId.value,
      start_date: startDate.value,
      end_date: endDate.value,
      initial_cash: initialCash.value,
    })) as any
    failedJob.value = null
    if (res?.id) activeJobId = res.id
    addToast(t('Backtest queued'), 'success')
    await pollJob()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not queue the backtest'), 'error')
  } finally {
    running.value = false
  }
}

async function cancelJob(job?: any) {
  try {
    await backtestApi.cancel(job?.id || activeJobId)
    addToast(t('Cancellation requested'), 'info')
    await pollJob()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not cancel the run'), 'error')
  }
}

function numberList(value: string): number[] {
  return value
    .split(',')
    .map(part => Number(part.trim()))
    .filter(part => Number.isFinite(part) && part > 0)
}

function openBatch(id: string) {
  void router.push({ query: { ...route.query, view: 'runs', batch: id } })
}

async function cancelBatch(id: string) {
  if (!window.confirm(t('Cancel this batch and its queued jobs?'))) return
  try {
    await backtestApi.cancelBatch(id)
    await loadBatches()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not cancel the batch'), 'error')
  }
}

async function startBatch() {
  if (!strategyId.value) {
    addToast(t('Pick a strategy first'), 'error')
    return
  }
  const grid: Record<string, number[]> = {}
  const topN = numberList(batchTopN.value)
  const weights = numberList(batchWeights.value)
  if (topN.length) grid.top_n = topN.map(value => Math.round(value))
  if (weights.length) grid.max_weight = weights
  if (!Object.keys(grid).length) {
    addToast(t('Enter at least one value for the grid'), 'error')
    return
  }
  running.value = true
  try {
    const res = (await backtestApi.batch({
      strategy_id: strategyId.value,
      start_date: startDate.value,
      end_date: endDate.value,
      initial_cash: initialCash.value,
      grid,
    })) as any
    batchId.value = String(res.batch_id || '')
    showBatch.value = false
    addToast(t('Batch queued: {n} runs', { n: res.total || 0 }), 'success')
    await pollJob()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not queue the batch'), 'error')
  } finally {
    running.value = false
  }
}

function focusRunForm() {
  runFormEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function onStrategySelect(event: Event) {
  void selectStrategy((event.target as HTMLSelectElement).value)
}

async function selectStrategy(id: string) {
  strategyId.value = id
  activeJobId = ''
  activeJob.value = null
  queueJobs.value = []
  batchId.value = ''
  batchInfo.value = null
  failedJob.value = null
  detail.value = null
  openRunId.value = ''
  if (route.query.run) {
    const query: Record<string, any> = { ...route.query }
    delete query.run
    void router.replace({ query })
  }
  strategyRuns.value = []
  runsQuery.value = ''
  runsPage.value = 1
  closeComparison()
  const query: Record<string, any> = { ...route.query, strategy: id || '' }
  delete query.run
  if (!id) delete query.strategy
  void router.replace({ query })
  await loadStrategyRuns(id)
}

function closeRun() {
  document.title = `${t('Backtests')} · AlphaForge`
  openRunId.value = ''
  detail.value = null
  failedJob.value = null
  const query: Record<string, any> = { ...route.query }
  delete query.run
  void router.replace({ query })
}

watch(
  () => route.query.run,
  value => {
    const id = String(value || '')
    if (!id && openRunId.value) {
      openRunId.value = ''
      detail.value = null
    } else if (id && id !== openRunId.value) {
      void openRun(id)
    }
  }
)

function toggleCompare(runId: string) {
  const index = compareIds.value.indexOf(runId)
  if (index >= 0) compareIds.value.splice(index, 1)
  else if (compareIds.value.length < 4) compareIds.value.push(runId)
  else {
    addToast(t('Compare up to 4 runs'), 'warning')
    compareIds.value = [...compareIds.value]
  }
}

async function openComparison() {
  if (compareIds.value.length < 2) return
  const sid = strategyId.value
  const ids = [...compareIds.value]
  comparison.value = []
  try {
    const payloads = await Promise.all(
      ids.map(id => backtestApi.get(id) as unknown as Promise<any>)
    )
    if (sid !== strategyId.value) return
    comparison.value = payloads
    await nextTick()
    if (!compareEl.value) return
    if (!compareChart || compareChart.getDom() !== compareEl.value) {
      compareChart?.dispose()
      compareChart = echarts.init(compareEl.value)
    }
    compareChart.setOption({
      animation: false,
      tooltip: { trigger: 'axis' },
      legend: { top: 0, textStyle: { fontSize: 10 } },
      grid: { left: 52, right: 18, top: 30, bottom: 28 },
      xAxis: { type: 'time', axisLabel: { fontSize: 10 } },
      yAxis: { type: 'value', scale: true, axisLabel: { fontSize: 10 } },
      series: comparison.value.map((item, index) => {
        const equity = item.equity || []
        const base = Number(equity[0]?.equity || 1) || 1
        return {
          name: item.run?.name || item.run?.run_id,
          type: 'line',
          showSymbol: false,
          data: equity.map((point: any) => [
            point.trade_date,
            (Number(point.equity) / base) * 100,
          ]),
          lineStyle: { width: 1.2 },
        }
      }),
    })
    compareChart.resize()
    compareEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    addToast(t('Comparison ready'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not compare the runs'), 'error')
  }
}

function closeComparison() {
  comparison.value = []
  compareChart?.dispose()
  compareChart = null
  compareIds.value = []
}

function openRunInWorkbench(runId: string) {
  const sid = strategyId.value || String(batchDetail.value?.params?.strategy_id || '')
  if (!sid) return
  void router.push({ path: '/strategies', query: { id: sid, tab: 'overview', run: runId } })
}

async function openRun(runId: string) {
  openRunId.value = runId
  if (String(route.query.run || '') !== runId) {
    void router.push({ query: { ...route.query, run: runId } })
  }
  const token = ++openToken
  loadingRun.value = true
  detail.value = null
  try {
    const res: any = await backtestApi.get(runId, 1200, 5000)
    if (token !== openToken || openRunId.value !== runId) return
    detail.value = res
    document.title = `${res.run?.name || openRunId} · AlphaForge`
    tradesTotal.value = Number(res.trades_total || (res.trades || []).length)
    tradesCounts.value = res.trades_counts || {}
    tradeLimit.value = 60
    const run = res.run || {}
    if (run.start_date) startDate.value = String(run.start_date).slice(0, 10)
    if (run.end_date) endDate.value = String(run.end_date).slice(0, 10)
    if (typeof run.initial_cash === 'number') initialCash.value = run.initial_cash
    // Clear the loading state before the next tick: the chart container is
    // hidden while loading, and ECharts cannot measure a hidden element.
    loadingRun.value = false
    await nextTick()
    if (token !== openToken) return
    render(res)
  } catch (e: any) {
    if (token === openToken) {
      addToast(e?.response?.data?.detail || t('Could not load the run'), 'error')
    }
  } finally {
    if (token === openToken) loadingRun.value = false
  }
}

function render(data: any) {
  if (!chartEl.value) return
  if (!chart || chart.getDom() !== chartEl.value) {
    chart?.dispose()
    chart = echarts.init(chartEl.value)
    observer?.disconnect()
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(chartEl.value)
  }
  const equity = data.equity || []
  const dates = equity.map((r: any) => String(r.trade_date).slice(0, 16))
  const values = equity.map((r: any) => Number(r.equity))
  const bench = equity.map((r: any) => Number(r.benchmark))
  const drawdown = equity.map((r: any) => Number(r.drawdown) * 100)

  chart.setOption(
    {
      animation: false,
      backgroundColor: 'transparent',
      grid: [
        { left: 62, right: 18, top: 24, height: '54%' },
        { left: 62, right: 18, top: '72%', height: '20%' },
      ],
      legend: { top: 0, left: 62, itemWidth: 14, itemHeight: 8, textStyle: { fontSize: 10, color: '#6b7280' } },
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#1a1a2e',
        borderWidth: 0,
        textStyle: { color: '#fff', fontSize: 11 },
        axisPointer: { type: 'cross' },
      },
      xAxis: [
        {
          type: 'category',
          data: dates,
          gridIndex: 0,
          axisLabel: { show: false },
          axisTick: { show: false },
          axisLine: { lineStyle: { color: '#e5e7eb' } },
        },
        {
          type: 'category',
          data: dates,
          gridIndex: 1,
          axisLabel: { fontSize: 9, color: '#6b7280' },
          axisTick: { show: false },
          axisLine: { lineStyle: { color: '#e5e7eb' } },
        },
      ],
      yAxis: [
        {
          type: 'value',
          gridIndex: 0,
          scale: true,
          axisLabel: { fontSize: 9, color: '#6b7280' },
          splitLine: { lineStyle: { color: '#f0f2f5' } },
        },
        {
          type: 'value',
          gridIndex: 1,
          axisLabel: { fontSize: 9, color: '#6b7280', formatter: '{value}%' },
          splitLine: { lineStyle: { color: '#f0f2f5' } },
        },
      ],
      series: [
        {
          name: t('Strategy'),
          type: 'line',
          data: values,
          showSymbol: false,
          lineStyle: { width: 1.6, color: '#3b82f6' },
          itemStyle: { color: '#3b82f6' },
        },
        {
          name: t('Benchmark'),
          type: 'line',
          data: bench,
          showSymbol: false,
          lineStyle: { width: 1.1, color: '#94a3b8', type: 'dashed' },
          itemStyle: { color: '#94a3b8' },
        },
        {
          name: t('Drawdown'),
          type: 'line',
          data: drawdown,
          xAxisIndex: 1,
          yAxisIndex: 1,
          showSymbol: false,
          areaStyle: { color: 'rgba(220, 38, 38, 0.16)' },
          lineStyle: { width: 1, color: '#dc2626' },
          itemStyle: { color: '#dc2626' },
        },
      ],
    },
    true,
  )
  // The card may still be laying out when the chart is created.
  requestAnimationFrame(() => chart?.resize())
}

function pct(value: number | undefined) {
  return value === undefined || value === null || Number.isNaN(value) ? '—' : (value * 100).toFixed(2) + '%'
}
function num(value: number | undefined, digits = 2) {
  return value === undefined || value === null || Number.isNaN(value) ? '—' : value.toFixed(digits)
}
function money(value: number | undefined) {
  return value === undefined || value === null ? '—' : Math.round(value).toLocaleString()
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

interface MonthRow {
  year: string
  months: (number | null)[]
  total: number | null
}

/** Month-over-month returns from the equity curve, one row per year. */
const monthlyRows = computed<MonthRow[]>(() => {
  const points: { key: string; year: string; month: number; equity: number }[] = []
  for (const row of detail.value?.equity || []) {
    const date = String(row.trade_date).slice(0, 10)
    const equity = Number(row.equity)
    if (!Number.isFinite(equity)) continue
    points.push({
      key: date.slice(0, 7),
      year: date.slice(0, 4),
      month: Number(date.slice(5, 7)) - 1,
      equity,
    })
  }
  if (!points.length) return []

  const closes = new Map<string, { year: string; month: number; equity: number }>()
  for (const point of points) closes.set(point.key, point)

  const keys = [...closes.keys()].sort()
  const rows = new Map<string, MonthRow>()
  let previous: number | null = null
  let yearStart: Record<string, number | null> = {}

  for (const key of keys) {
    const cell = closes.get(key)!
    const ret = previous && previous !== 0 ? cell.equity / previous - 1 : null
    if (!rows.has(cell.year)) rows.set(cell.year, { year: cell.year, months: Array(12).fill(null), total: null })
    rows.get(cell.year)!.months[cell.month] = ret
    if (yearStart[cell.year] == null) yearStart[cell.year] = ret == null ? cell.equity : null
    previous = cell.equity
  }

  // The year total compounds the months actually present in that year.
  const out: MonthRow[] = []
  for (const row of [...rows.values()].sort((a, b) => a.year.localeCompare(b.year))) {
    const present = row.months.filter((v): v is number => v != null)
    row.total = present.length ? present.reduce((acc, v) => acc * (1 + v), 1) - 1 : null
    out.push(row)
  }
  return out
})

function heatClass(value: number | null): string {
  if (value == null) return 'm-empty'
  const magnitude = Math.abs(value)
  const level = magnitude >= 0.1 ? 3 : magnitude >= 0.03 ? 2 : 1
  return `${value >= 0 ? 'm-pos' : 'm-neg'} m-${level}`
}

const tradeFilter = ref<'all' | 'filled' | 'skipped'>('all')
const tradeLimit = ref(60)

const allTrades = computed<any[]>(() => detail.value?.trades || [])
const tradesTotal = ref(0)
const tradesCounts = ref<Record<string, number>>({})
const loadingTrades = ref(false)
const visibleTrades = computed(() => {
  const rows = allTrades.value.filter((t) =>
    tradeFilter.value === 'all' ? true : tradeFilter.value === 'filled' ? t.status === 'filled' : t.status !== 'filled',
  )
  return rows.slice(0, tradeLimit.value)
})
const skippedCount = computed(() =>
  tradesCounts.value.skipped != null
    ? Number(tradesCounts.value.skipped)
    : allTrades.value.filter((t) => t.status !== 'filled').length
)

function compareMetric(key: string, value: any) {
  if (value == null) return '—'
  if (key === 'trade_count') return String(value)
  if (['total_return', 'cagr', 'max_drawdown', 'win_rate', 'turnover_annual'].includes(key)) {
    return pct(value)
  }
  return num(value)
}

async function loadMoreTrades() {
  if (!openRunId.value || loadingTrades.value) return
  loadingTrades.value = true
  try {
    const offset = allTrades.value.length
    const res: any = await backtestApi.get(openRunId.value, 0, 5000, offset, false)
    if (detail.value) {
      detail.value.trades = [...(detail.value.trades || []), ...(res.trades || [])]
    }
    tradesTotal.value = Number(res.trades_total || tradesTotal.value)
    tradesCounts.value = res.trades_counts || tradesCounts.value
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load more trades'), 'error')
  } finally {
    loadingTrades.value = false
  }
}

function exportTrades() {
  const rows = allTrades.value
  if (!rows.length) return
  const header = ['trade_date', 'symbol', 'market', 'side', 'shares', 'price', 'amount', 'cost', 'status', 'reason']
  const lines = [header.join(',')]
  for (const row of rows) {
    lines.push(
      header
        .map((key) => {
          const value = row[key] ?? ''
          const text = String(value)
          return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
        })
        .join(','),
    )
  }
  const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `${detail.value?.run?.run_id || 'backtest'}-trades.csv`
  link.click()
  URL.revokeObjectURL(url)
}

/** The cost/selection knobs the run used, for the report header. */
const runSpec = computed<Record<string, any>>(() => {
  const spec = (detail.value?.run?.spec || {}) as Record<string, any>
  return {
    rebalance: spec.rebalance,
    weighting: spec.weighting,
    selection: spec.selection,
    constraints: spec.constraints,
    cost_model: spec.cost_model,
  }
})

function onResize() {
  chart?.resize()
}


function applyView() {
  if (view.value === 'batches') {
    if (openRunId.value) closeRun()
    void loadBatches()
  }
}

watch(view, applyView)
watch(
  () => route.query.strategy,
  value => {
    const id = String(value || '')
    if (id && id !== strategyId.value) void selectStrategy(id)
  },
)

watch(batchFilter, async (id) => {
  if (!id) return
  const [res, info] = await Promise.all([
    backtestApi.runs(500, '', 0, '', '', '', id) as unknown as Promise<any>,
    jobsApi.batch(id) as unknown as Promise<any>,
  ])
  batchDetail.value = info
  strategyRuns.value = res.runs || []
  strategyRunsTotal.value = Number(res.total || strategyRuns.value.length)
})

onMounted(async () => {
  const requestedStrategy = String(route.query.strategy || '')
  if (requestedStrategy) strategyId.value = requestedStrategy
  await load()
  applyView()
  if (String(route.query.sweep || '') === '1') {
    await nextTick()
    showBatch.value = true
    focusRunForm()
  }
  const requestedRun = String(route.query.run || '')
  if (requestedRun) {
    try {
      const res: any = await backtestApi.get(requestedRun, 0, 1, 0, false)
      const sid = String(res.run?.strategy_id || '')
      if (sid) {
        await selectStrategy(sid)
        await openRun(requestedRun)
      }
    } catch {
      /* keep the list view when the run is unavailable */
    }
  }
  await pollJob()
  unsubscribeJobs = onRealtime('job', onJobEvent)
  window.addEventListener('resize', onResize)
})

// Progress ticks update the card from the payload; only a transition (queued →
// running → finished, or a job we have not seen) costs a request.
const knownJobStatus = new Map<string, string>()

function onJobEvent(event: any) {
  if (event.job_type !== 'backtest') return
  if (strategyId.value && event.factor_name && event.factor_name !== strategyId.value) return
  const previous = knownJobStatus.get(event.id)
  knownJobStatus.set(event.id, event.status)
  if (previous === event.status) {
    if (activeJob.value?.id === event.id) {
      activeJob.value = { ...activeJob.value, progress: event.progress }
    }
    return
  }
  void pollJob()
}

onUnmounted(() => {
  unsubscribeJobs?.()
  unsubscribeJobs = null
  window.removeEventListener('resize', onResize)
  observer?.disconnect()
  observer = null
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div>
    <div class="page-toolbar">
      <div class="toolbar-title">{{ t(pageTitle) }}</div>
      <div class="header-actions">
        <button v-if="openRunId" class="btn btn-sm" @click="closeRun">← {{ t('Back to all backtests') }}</button>
        <button v-if="view === 'runs' && !openRunId" class="btn btn-primary btn-sm" @click="focusRunForm">
          + {{ t('New backtest') }}
        </button>
      </div>
    </div>

    <BacktestBatches
      v-if="view === 'batches'"
      :batches="batchRows"
      :total="batchListTotal"
      :page="batchListPage"
      :page-size="batchListPageSize"
      :strategy-id="strategyId"
      :strategies="strategies"
      :running="running"
      :show-batch="showBatch"
      :number-list="numberList"
      :start-batch="startBatch"
      :change-page="changeBatchListPage"
      :cancel-batch="cancelBatch"
      :open-batch="openBatch"
      v-model:top-n="batchTopN"
      v-model:weights="batchWeights"
      @update:show-batch="showBatch = $event"
      @strategy="selectStrategy"
    />

    <div v-if="view === 'runs' && !openRunId" ref="runFormEl" class="card run-bar">
      <div v-if="strategy" class="strategy-line">
        <div class="strategy-text">
          <div class="strategy-name">{{ strategy.strategy_name }}</div>
          <div class="sub mono">{{ strategy.expression }}</div>
        </div>
        <div class="strategy-meta">
          <span class="badge blue">{{ strategy.market }}</span>
          <span class="badge gray">{{ strategy.universe }}</span>
          <span class="badge gray">{{ strategy.interval }}</span>
        </div>
      </div>
      <div v-else class="sub" style="margin-bottom:8px">
        {{ t('Pick a strategy to run a backtest or parameter sweep.') }}
      </div>
      <div class="run-fields">
        <div class="field">
          <label>{{ t('Strategy') }}</label>
          <select :value="strategyId" class="select-sm wide" @change="onStrategySelect">
            <option value="">{{ t('Pick a strategy…') }}</option>
            <option v-for="s in strategies" :key="s.strategy_id" :value="s.strategy_id">
              {{ s.strategy_name }} · {{ s.market }}
            </option>
          </select>
        </div>
        <div class="field">
          <label>{{ t('Start date') }}</label>
          <input v-model="startDate" class="param-input" type="date" />
        </div>
        <div class="field">
          <label>{{ t('End date') }}</label>
          <input v-model="endDate" class="param-input" type="date" />
        </div>
        <div class="field">
          <label>{{ t('Initial cash') }}</label>
          <input v-model.number="initialCash" class="param-input" type="number" step="100000" />
        </div>
        <button class="btn btn-primary btn-sm" :disabled="running || !strategyId" @click="startRun">
          {{ t('Run backtest') }}
        </button>
        <button class="btn btn-sm" :disabled="running" @click="showBatch = !showBatch">
          {{ t('Batch…') }}
        </button>
      </div>
      <div v-if="showBatch && isCodeStrategy" class="batch-form">
        <span class="sub">
          {{ t('Code strategies sweep context.params. Add params.<name> overrides from the strategy source or API.') }}
        </span>
      </div>
      <div v-else-if="showBatch" class="batch-form">
        <div class="field">
          <label>{{ t('Start date') }}</label>
          <input v-model="startDate" class="param-input" type="date" />
        </div>
        <div class="field">
          <label>{{ t('End date') }}</label>
          <input v-model="endDate" class="param-input" type="date" />
        </div>
        <div class="field">
          <label>{{ t('Initial cash') }}</label>
          <input v-model.number="initialCash" class="param-input" type="number" step="100000" />
        </div>
        <div class="field">
          <label>{{ t('top_n values') }}</label>
          <input v-model="batchTopN" class="param-input" placeholder="10, 20, 50" />
        </div>
        <div class="field">
          <label>{{ t('max_weight values') }}</label>
          <input v-model="batchWeights" class="param-input" placeholder="0.05, 0.1, 0.2" />
        </div>
        <button class="btn btn-primary btn-sm" :disabled="running" @click="startBatch">
          {{ t('Queue {n} runs', { n: Math.max(1, numberList(batchTopN).length * numberList(batchWeights).length) }) }}
        </button>
        <span class="sub">{{ t('One backtest per grid combination (limit 200).') }}</span>
      </div>
      <div v-if="batchInfo" class="batch-summary">
        <span class="badge purple">{{ t('Batch') }}</span>
        <span class="mono">{{ batchInfo.batch_id }}</span>
        <div class="ic-bar-bg">
          <div
            class="ic-bar"
            :style="{ width: (batchInfo.total ? (100 * batchInfo.done) / batchInfo.total : 0) + '%', background: 'var(--primary)' }"
          ></div>
        </div>
        <span class="sub">{{ batchInfo.done }} / {{ batchInfo.total }}</span>
        <span class="badge green">{{ t('done') }} {{ batchInfo.completed }}</span>
        <span class="badge red">{{ t('failed') }} {{ batchInfo.failed }}</span>
        <button class="btn btn-xs" @click="batchId = ''; batchInfo = null">{{ t('Hide') }}</button>
      </div>
      <div v-if="queueJobs.length" class="job-queue">
        <div class="sub">{{ t('{n} active job(s) for this strategy', { n: queueJobs.length }) }}</div>
        <div v-for="job in queueJobs" :key="job.id" class="job-line">
          <span class="badge blue">{{ t(job.status) }}</span>
          <div class="ic-bar-bg"><div class="ic-bar" :style="{ width: job.progress + '%', background: 'var(--primary)' }"></div></div>
          <span class="sub">{{ job.progress }}% · {{ job.current_factor || job.id }}</span>
          <button class="btn btn-xs" @click="cancelJob(job)">{{ t('Cancel run') }}</button>
        </div>
      </div>
      <div v-if="failedJob" class="job-error">
        <div class="job-error-body">
          <span class="badge red">{{ t('Backtest failed') }}</span>
          <span class="mono">{{ failedJob.id }}</span>
          <span class="sub">{{ failedJob.error || t('unknown error') }}</span>
        </div>
        <button class="btn btn-xs" @click="dismissFailure">{{ t('Dismiss') }}</button>
      </div>
    </div>

    <div v-if="batchFilter" class="card batch-detail-card">
      <div class="detail-head">
        <div>
          <button class="btn btn-xs" @click="router.push({ query: { ...route.query, batch: undefined, view: 'batches' } })">← {{ t('Back to sweeps') }}</button>
          <h3 style="margin-top:6px">{{ batchDetail?.label || batchFilter }}</h3>
          <span class="sub mono">{{ batchFilter }}</span>
        </div>
        <div class="row-actions">
          <span class="badge blue">{{ batchDetail?.job_type || 'backtest' }}</span>
          <span class="badge gray">{{ batchDetail?.done ?? 0 }} / {{ batchDetail?.total ?? 0 }}</span>
          <button v-if="batchDetail?.running || batchDetail?.queued" class="btn btn-xs btn-danger" @click="cancelBatch(batchFilter)">{{ t('Cancel batch') }}</button>
        </div>
      </div>
      <div v-if="batchDetail?.params && Object.keys(batchDetail.params).length" class="batch-params">
        <span class="sub">{{ t('Parameter grid') }}</span>
        <pre class="mono">{{ JSON.stringify(batchDetail.params, null, 2) }}</pre>
      </div>
      <div v-if="batchDetail?.created_at" class="sub">{{ t('Created') }} {{ batchDetail.created_at }}</div>
    </div>

    <SweepResults
      v-if="batchFilter"
      class="sweep-mount"
      :batch="batchDetail"
      :strategy-id="strategyId"
      :loading="runsLoading"
      @open="openRun"
      @compare="toggleCompare"
      @workbench="openRunInWorkbench"
    />

    <div v-if="view === 'runs' && !openRunId && !batchFilter" class="card" style="margin-bottom:12px">
      <div class="detail-head">
        <div>
          <h3>{{ batchFilter ? t('Batch runs') : t('Runs') }}</h3>
          <span class="sub">
            <template v-if="batchFilter">{{ batchFilter }} · {{ t('{n} runs', { n: strategyRuns.length }) }}</template>
            <template v-else>{{ t('showing {n} of {total} runs · newest first', { n: strategyRuns.length, total: strategyRunsTotal }) }}</template>
          </span>
        </div>
        <div class="row-actions">
          <input
            v-model="runsQuery"
            class="param-input"
            style="max-width:220px"
            :placeholder="t('Search runs')"
            @input="onRunsSearch"
          />
          <button v-if="batchFilter" class="btn btn-sm" @click="router.push({ query: { ...route.query, batch: undefined } })">{{ t('Clear batch filter') }}</button>
          <button class="btn btn-sm" :disabled="compareIds.length < 2" @click="openComparison">
            {{ t('Compare ({n})', { n: compareIds.length }) }}
          </button>
        </div>
      </div>
      <div class="table-scroll">
      <table class="af table-actions">
        <thead>
          <tr>
            <th></th>
            <th>{{ t('Strategy') }}</th>
            <th>{{ t('Period') }}</th><th>{{ t('Status') }}</th>
            <th class="num">{{ t('Return') }}</th><th class="num">{{ t('Sharpe') }}</th>
            <th class="num">{{ t('Max DD') }}</th><th class="num">{{ t('Trades') }}</th><th></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="run in strategyRuns"
            :key="run.run_id"
            class="row-click"
            :class="{ selected: run.run_id === openRunId }"
            @click="openRun(run.run_id)"
          >
            <td @click.stop>
              <input
                type="checkbox"
                :checked="compareIds.includes(run.run_id)"
                @change="toggleCompare(run.run_id)"
              />
            </td>
            <td>{{ strategyLabel(run.strategy_id) }}</td>
            <td class="mono" :title="run.name">
              <div>{{ run.start_date || '—' }} → {{ run.end_date || t('latest') }}</div>
              <div v-if="run.name" class="sub-label">
                {{ run.name }}
                <span v-if="run.batch_id" class="badge purple">{{ t('Batch') }}</span>
              </div>
            </td>
            <td>
              <span class="badge" :class="run.status === 'completed' ? 'green' : run.status === 'failed' ? 'red' : 'amber'">
                {{ t(run.status) }}
              </span>
            </td>
            <td class="num" :class="(run.metrics?.total_return ?? 0) >= 0 ? 'pos' : 'neg'">
              {{ run.metrics?.total_return === undefined ? '—' : pct(run.metrics.total_return) }}
            </td>
            <td class="num">{{ num(run.metrics?.sharpe) }}</td>
            <td class="num">{{ run.metrics?.max_drawdown === undefined ? '—' : pct(run.metrics.max_drawdown) }}</td>
            <td class="num">{{ run.metrics?.trade_count ?? '—' }}</td>
            <td @click.stop><button class="btn btn-xs" @click="openRun(run.run_id)">{{ t('Open') }}</button></td>
          </tr>
          <tr v-if="!strategyRuns.length">
            <td colspan="9" class="empty">{{ t('No runs yet — start one above.') }}</td>
          </tr>
        </tbody>
      </table>
      </div>
      <TablePager
        :total="strategyRunsTotal"
        :page="runsPage"
        :page-size="runsPageSize"
        @update:page="changeRunsPage"
        @update:page-size="changeRunsSize"
      />
    </div>

    <div v-if="view === 'runs' && comparison.length && !openRunId" class="card" style="margin-bottom:12px">
      <div class="detail-head">
        <div>
          <h3>{{ t('Run comparison') }}</h3>
          <span class="sub">{{ t("Equity normalised to 100 at each run's first bar") }}</span>
        </div>
        <button class="btn btn-xs" @click="closeComparison">{{ t('Close') }}</button>
      </div>
      <div ref="compareEl" class="compare-chart"></div>
      <div class="table-scroll">
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Metric') }}</th>
              <th v-for="item in comparison" :key="item.run.run_id">{{ item.run.name }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="key in ['total_return','cagr','sharpe','max_drawdown','win_rate','trade_count','turnover_annual']" :key="key">
              <td class="mono">{{ t(key) }}</td>
              <td v-for="item in comparison" :key="item.run.run_id" class="num">
                {{ compareMetric(key, item.run.metrics?.[key]) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <AsyncState
      v-if="!strategy && !openRunId"
      :loading="loading"
      :error="loadError"
      :empty="!loading && !loadError && !strategies.length"
      :empty-text="t('No strategies yet — add one in the Strategies module, then come back to run it.')"
      :retry="load"
    />

    <template v-if="openRunId">
      <div class="card detail-bar">
        <div class="detail-run-title">
          <strong>{{ detail?.run?.name || t('Run') }}</strong>
          <span class="sub mono">{{ openRunId }}</span>
        </div>
        <div v-if="detail?.run?.strategy_id" class="row-actions">
          <router-link class="btn btn-xs" :to="`/strategies?id=${detail.run.strategy_id}`">
            {{ t('Open strategy') }}
          </router-link>
          <router-link
            v-if="detail?.run?.instance_id"
            class="btn btn-xs"
            :to="`/strategies?id=${detail.run.strategy_id}&tab=instances&instance=${detail.run.instance_id}`"
          >
            {{ t('Open instance') }}
          </router-link>
          <router-link
            v-else
            class="btn btn-xs btn-primary"
            :to="`/strategies?id=${detail.run.strategy_id}&tab=instances`"
          >
            {{ t('Deploy to paper') }}
          </router-link>
        </div>
      </div>
      <div v-if="loadingRun && !detail" class="async-state">
        <span class="spinner"></span><span>{{ t('Loading…') }}</span>
      </div>

    <div v-if="detail && !hasEquity" class="card empty-card">
      <h3>{{ t('No results in this run') }}</h3>
      <p class="sub">
        {{ t('This run produced no equity curve. The selected universe probably has no bars in this window.') }}
      </p>
      <p v-if="detail.run?.error" class="form-error mono">{{ detail.run.error }}</p>
    </div>

    <BacktestMetricsGrid
      v-if="detail && hasEquity"
      :metrics="metrics"
      :pct="pct"
      :num="num"
      :money="money"
    />

    <div v-if="detail && hasEquity" class="result-layout">
      <div class="card equity-card">
      <div class="detail-head">
          <div>
            <h3>{{ t('Equity curve') }}</h3>
            <span class="sub">
              {{ detail?.run?.start_date }} → {{ detail?.run?.end_date || t('latest') }} ·
              {{ t('benchmark {benchmark} · excess {excess}', { benchmark: pct(metrics.benchmark_return), excess: pct(metrics.excess_return) }) }}
            </span>
          </div>
          <span class="badge" :class="detail?.run?.status === 'completed' ? 'green' : 'amber'">
            {{ t(detail?.run?.status) }}
          </span>
        </div>
        <div v-if="loadingRun" class="placeholder"><p>{{ t('Loading run…') }}</p></div>
        <div v-show="!loadingRun" ref="chartEl" class="equity-chart"></div>
      </div>

      <BacktestRiskPanels
        :metrics="metrics"
        :spec="runSpec"
        :skipped="skippedCount"
        :money="money"
        :pct="pct"
        :num="num"
      />
    </div>

    <BacktestMonthlyReturns
      v-if="monthlyRows.length"
      :rows="monthlyRows"
      :months="MONTHS"
      :heat-class="heatClass"
    />

    <BacktestTradesTable
      v-if="detail && hasEquity"
      :trades="visibleTrades"
      :all-trades="allTrades"
      :total="tradesTotal"
      :skipped="skippedCount"
      :loading="loadingTrades"
      :export-trades="exportTrades"
      :load-more="loadMoreTrades"
      :num="num"
      :money="money"
      v-model:trade-filter="tradeFilter"
      v-model:trade-limit="tradeLimit"
    />
    </template>
  </div>
</template>

<style scoped>
.run-bar { padding: 12px; margin-bottom: 12px; }
.detail-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}
.detail-run-title { display: flex; align-items: baseline; gap: 8px; min-width: 0; flex: 1; }
.detail-run-title strong { font-size: 14px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.detail-run-title .mono { font-size: 11px; color: var(--text2); overflow: hidden; text-overflow: ellipsis; }
.strategy-line {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}
.strategy-name { font-size: 14px; font-weight: 600; }
.strategy-text .mono { font-size: 11px; color: var(--text2); margin-top: 2px; }
.strategy-meta { display: flex; gap: 6px; }
table.af { min-width: 520px; }
tr.row-click { cursor: pointer; }
tr.row-click:hover { background: var(--hover, rgba(0,0,0,0.03)); }
tr.row-click.selected { background: var(--selected-bg); }
tr.row-click.selected td { font-weight: 600; }
.run-fields { display: flex; gap: 10px; align-items: flex-end; flex-wrap: wrap; }
.field { min-width: 130px; }
.field label { display: block; font-size: 10px; color: var(--text2); margin-bottom: 2px; }
.job-line { display: flex; align-items: center; gap: 8px; margin-top: 10px; }
.batch-form {
  display: flex;
  gap: 10px;
  align-items: flex-end;
  flex-wrap: wrap;
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--border);
}
.batch-summary { display: flex; align-items: center; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
.batch-summary .ic-bar-bg { width: 120px; }
.job-queue { margin-top: 10px; display: flex; flex-direction: column; gap: 4px; }
.job-queue .job-line { margin-top: 0; }
.job-queue .ic-bar-bg { width: 100px; }
.job-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 10px;
  padding: 8px 10px;
  border: 1px solid #fecaca;
  background: #fef2f2;
  border-radius: 6px;
}
.job-error-body { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
.empty-card h3 { margin: 0 0 4px; }
.empty-card .sub { margin: 0; }
.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}
.equity-chart { width: 100%; height: 420px; }
.result-layout { display: grid; grid-template-columns: minmax(0, 2fr) minmax(260px, 1fr); gap: 12px; align-items: start; margin-bottom: 12px; }
.result-side { display: flex; flex-direction: column; gap: 10px; }
.result-side .card { padding: 10px 12px; }
.result-side h3 { font-size: 12px; margin: 0 0 4px; }
@media (max-width: 1100px) { .result-layout { grid-template-columns: 1fr; } }
@media (max-width: 700px) { .metric-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.compare-chart { width: 100%; height: 300px; margin-bottom: 10px; }
.two-col { display: grid; grid-template-columns: 1fr; gap: 12px; }
.report-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}
.kv td { padding: 4px 6px; }
.kv td:first-child { color: var(--text2); }
.kv td.num { text-align: right; font-variant-numeric: tabular-nums; }
.heat td { text-align: right; font-variant-numeric: tabular-nums; }
.heat .strong { font-weight: 600; }
.m-pos.m-1 { background: rgba(22,163,74,0.08); }
.m-pos.m-2 { background: rgba(22,163,74,0.16); }
.m-pos.m-3 { background: rgba(22,163,74,0.26); }
.m-neg.m-1 { background: rgba(220,38,38,0.08); }
.m-neg.m-2 { background: rgba(220,38,38,0.16); }
.m-neg.m-3 { background: rgba(220,38,38,0.26); }
.m-empty { color: var(--text2); }
.trade-tools { display: flex; align-items: center; gap: 6px; }
.more-line { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
.pos { color: var(--green); }
.neg { color: var(--red); }
.sub-label { font-size: 10px; color: var(--text2); }
.batch-detail-card { margin-bottom: 12px; }
.batch-params { margin-top: 8px; }
.batch-params pre { margin: 4px 0 0; font-size: 11px; }
</style>
