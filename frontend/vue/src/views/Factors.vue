<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter, type LocationQueryRaw } from 'vue-router'
import * as echarts from 'echarts'
import MarketPicker from '../components/MarketPicker.vue'
import MarketScreener from '../components/markets/MarketScreener.vue'
import { PROCESSORS, TIERS, factorsApi } from '../services/factors'
import { jobsApi, type JobRow } from '../services/jobs'
import { useFactorStore } from '../stores/factors'
import { useResearchStore } from '../stores/research'
import { useMarketsStore } from '../stores/markets'
import { useToast } from '../stores/toast'
import { useLastEntity, onRealtime } from '../composables'
import { t } from '../i18n'
import AfModal from '../components/AfModal.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import FactorOverview from '../components/factors/FactorOverview.vue'
import FactorAnalysis from '../components/factors/FactorAnalysis.vue'
import FactorHealthPanel from '../components/factors/FactorHealthPanel.vue'
import FactorPools from '../components/factors/FactorPools.vue'
import FactorCompare from '../components/factors/FactorCompare.vue'
import FactorBrowser from '../components/factors/FactorBrowser.vue'
import FactorMining from '../components/factors/FactorMining.vue'
import FactorCreateModal from '../components/factors/FactorCreateModal.vue'
import FactorEditModal from '../components/factors/FactorEditModal.vue'
import WorkbenchLayout from '../components/WorkbenchLayout.vue'
import type {
  AlertRow,
  AnalysisResult,
  ComputeState,
  DecayPoint,
  FactorRow,
  FactorVersionRow,
  HealthOverviewRow,
  IcSeriesPoint,
  MonitoringHistoryRow,
} from '../types'

const store = useFactorStore()
const research = useResearchStore()
const marketsStore = useMarketsStore()
const { addToast } = useToast()
const route = useRoute()
const router = useRouter()
const { last: lastFactor, remember: rememberFactor, clear: clearLastFactor } = useLastEntity('factor')

let autoSelectDone = false

const view = computed(() => {
  const raw = String(route.query.view || '')
  if (raw === 'pools' || raw === 'mining' || raw === 'screen' || raw === 'compare') return raw
  return 'library'
})
const universes = computed(() => marketsStore.universesFor(market.value).map(item => item.value))

const detailTab = computed(() => {
  const tab = String(route.query.tab || '')
  if (tab === 'overview' || tab === 'health' || tab === 'activity' || tab === 'versions') return tab
  return 'analysis'
})

type SortKey = 'ic_mean' | 'ic_ir' | 'ic_positive_ratio' | 'factor' | 'category'
type SortDir = 'asc' | 'desc'

const PAGE_SIZES = [25, 50, 100, 200]
// Filter/paging state lives in the URL so a result set survives refresh,
// back/forward and sharing; detail keys (?factor=, ?tab=) are left untouched.
const VIEW_KEYS = ['q', 'status', 'tier', 'submission', 'author', 'cost', 'license', 'deleted', 'page', 'size', 'sort', 'dir'] as const

function queryText(value: unknown): string {
  return Array.isArray(value) ? String(value[0] ?? '') : String(value ?? '')
}
function queryList(value: unknown): string[] {
  const raw = Array.isArray(value) ? value.map(String).join(',') : String(value ?? '')
  return raw ? raw.split(',').filter(Boolean) : []
}
function defaultDir(key: SortKey): SortDir {
  return key === 'factor' || key === 'category' ? 'asc' : 'desc'
}
function parseSortKey(value: unknown): SortKey {
  const key = queryText(value) as SortKey
  return (['ic_mean', 'ic_ir', 'ic_positive_ratio', 'factor', 'category'] as SortKey[]).includes(key)
    ? key
    : 'ic_mean'
}
function parsePageSize(value: unknown): number {
  const size = Number(queryText(value))
  return PAGE_SIZES.includes(size) ? size : 50
}

interface ViewState {
  q: string
  status: string[]
  tier: string[]
  submission_status: string[]
  author: string[]
  computation_cost_hint: string[]
  license: string[]
  include_deleted: boolean
  page: number
  pageSize: number
  sortKey: SortKey
  sortDir: SortDir
}

function viewFromRoute(): ViewState {
  const sortKey = parseSortKey(route.query.sort)
  const rawDir = queryText(route.query.dir)
  return {
    q: queryText(route.query.q),
    status: queryList(route.query.status),
    tier: queryList(route.query.tier),
    submission_status: queryList(route.query.submission),
    author: queryList(route.query.author),
    computation_cost_hint: queryList(route.query.cost),
    license: queryList(route.query.license),
    include_deleted: queryText(route.query.deleted) === '1',
    page: Math.max(1, Number(queryText(route.query.page)) || 1),
    pageSize: parsePageSize(route.query.size),
    sortKey,
    sortDir: rawDir === 'asc' || rawDir === 'desc' ? rawDir : defaultDir(sortKey),
  }
}

const initialView = viewFromRoute()
const market = ref<string>(String(route.query.market || research.market || 'cn_a'))
const universe = ref<string>(String(route.query.universe || research.universe || 'all'))
const interval = ref<string>(String(route.query.interval || research.interval || '1d'))
const sortKey = ref<SortKey>(initialView.sortKey)
const sortDir = ref<SortDir>(initialView.sortDir)

/** Reload the list and its IC columns for the selected market and universe.
 *  The list itself is not filtered by universe (a factor can exist without IC
 *  for the selected pool), but the IC columns must never mix pools. */
let listTimer: ReturnType<typeof setTimeout> | null = null
function refreshList() {
  return store.refresh(market.value, universe.value, {
    interval: interval.value,
    limit: pageSize.value,
    offset: (page.value - 1) * pageSize.value,
    sort_by: sortKey.value,
    sort_dir: sortDir.value,
  })
}
function scheduleRefresh(reset = false) {
  if (reset) page.value = 1
  if (listTimer) clearTimeout(listTimer)
  listTimer = setTimeout(() => { void refreshList() }, 40)
}

const filters = reactive({
  q: initialView.q,
  status: initialView.status,
  tier: initialView.tier,
  submission_status: initialView.submission_status,
  author: initialView.author,
  computation_cost_hint: initialView.computation_cost_hint,
  license: initialView.license,
})

let searchDebounce: ReturnType<typeof setTimeout> | null = null
function onSearchInput() {
  if (searchDebounce) clearTimeout(searchDebounce)
  searchDebounce = setTimeout(() => {
    store.setFilters({ q: filters.q })
    page.value = 1
    scheduleRefresh()
  }, 250)
}

function toggleArrayFilter(key: 'status' | 'tier' | 'submission_status' | 'author' | 'computation_cost_hint' | 'license', value: string) {
  const cur = filters[key]
  const next = cur.includes(value) ? cur.filter(v => v !== value) : [...cur, value]
  filters[key] = next
  store.setFilters({ [key]: next })
  page.value = 1
  scheduleRefresh()
}

function changeSort(key: typeof sortKey.value) {
  if (sortKey.value === key) {
    sortDir.value = sortDir.value === 'asc' ? 'desc' : 'asc'
  } else {
    sortKey.value = key
    sortDir.value = key === 'factor' || key === 'category' ? 'asc' : 'desc'
  }
}

const authorOptions = computed(() => store.authors)

interface Row extends FactorRow {
  ic_mean: number | null
  ic_ir: number | null
  ic_positive_ratio: number | null
}

const rows = computed<Row[]>(() =>
  store.factors.map(f => ({
    ...f,
    ic_mean: f.ic_mean ?? null,
    ic_ir: f.ic_ir ?? null,
    ic_positive_ratio: f.ic_positive_ratio ?? null,
  })),
)

function toggleSort(key: typeof sortKey.value) {
  changeSort(key)
}

const page = ref(initialView.page)
const pageSize = ref(initialView.pageSize)
const pageCount = computed(() => Math.max(1, Math.ceil(store.total / pageSize.value)))
const rangeStart = computed(() => (store.total ? (page.value - 1) * pageSize.value + 1 : 0))
const rangeEnd = computed(() => Math.min((page.value - 1) * pageSize.value + rows.value.length, store.total))

// Applying a route view sets several refs at once; the individual watchers
// below must not then reset the page or fire a second, stale request.
let applyingRoute = false

watch(page, () => {
  if (applyingRoute) return
  if (page.value > pageCount.value) {
    page.value = pageCount.value
    return
  }
  scheduleRefresh()
})
watch(pageSize, () => { if (applyingRoute) return; page.value = 1; scheduleRefresh() })
watch([sortKey, sortDir], () => { if (applyingRoute) return; page.value = 1; scheduleRefresh() })
watch(pageCount, (count) => { if (page.value > count) page.value = count })

function currentViewState(): ViewState {
  return {
    q: filters.q,
    status: [...filters.status],
    tier: [...filters.tier],
    submission_status: [...filters.submission_status],
    author: [...filters.author],
    computation_cost_hint: [...filters.computation_cost_hint],
    license: [...filters.license],
    include_deleted: !!store.filters.include_deleted,
    page: page.value,
    pageSize: pageSize.value,
    sortKey: sortKey.value,
    sortDir: sortDir.value,
  }
}
function sameView(a: ViewState, b: ViewState) {
  return JSON.stringify(a) === JSON.stringify(b)
}
function applyView(view: ViewState) {
  filters.q = view.q
  filters.status = view.status
  filters.tier = view.tier
  filters.submission_status = view.submission_status
  filters.author = view.author
  filters.computation_cost_hint = view.computation_cost_hint
  filters.license = view.license
  page.value = view.page
  pageSize.value = view.pageSize
  sortKey.value = view.sortKey
  sortDir.value = view.sortDir
  store.setFilters({
    q: view.q,
    status: view.status,
    tier: view.tier,
    submission_status: view.submission_status,
    author: view.author,
    computation_cost_hint: view.computation_cost_hint,
    license: view.license,
    include_deleted: view.include_deleted,
  })
}
function currentViewQuery(): Record<string, string> {
  const params: Record<string, string> = {}
  if (filters.q) params.q = filters.q
  if (filters.status.length) params.status = filters.status.join(',')
  if (filters.tier.length) params.tier = filters.tier.join(',')
  if (filters.submission_status.length) params.submission = filters.submission_status.join(',')
  if (filters.author.length) params.author = filters.author.join(',')
  if (filters.computation_cost_hint.length) params.cost = filters.computation_cost_hint.join(',')
  if (filters.license.length) params.license = filters.license.join(',')
  if (store.filters.include_deleted) params.deleted = '1'
  if (page.value > 1) params.page = String(page.value)
  if (pageSize.value !== 50) params.size = String(pageSize.value)
  if (sortKey.value !== 'ic_mean') params.sort = sortKey.value
  if (sortDir.value !== defaultDir(sortKey.value)) params.dir = sortDir.value
  return params
}
function sameViewQuery(a: Record<string, unknown>, b: Record<string, unknown>): boolean {
  return VIEW_KEYS.every((key) => String(a[key] ?? '') === String(b[key] ?? ''))
}
function writeViewQuery() {
  const next: LocationQueryRaw = { ...route.query }
  for (const key of VIEW_KEYS) delete next[key]
  Object.assign(next, currentViewQuery())
  // A filter/page write can race the detail's own router.replace; keep the
  // selection rather than dropping the canvas back to its empty state.
  if (selected.value && !next.factor) next.factor = selected.value
  if (sameViewQuery(next, route.query)) return
  void router.replace({ query: next })
}
watch(
  () => [
    filters.q,
    filters.status,
    filters.tier,
    filters.submission_status,
    filters.author,
    filters.computation_cost_hint,
    filters.license,
    page.value,
    pageSize.value,
    sortKey.value,
    sortDir.value,
    store.filters.include_deleted,
  ],
  writeViewQuery,
)
watch(
  () => VIEW_KEYS.map((key) => route.query[key]),
  () => {
    const view = viewFromRoute()
    if (sameView(view, currentViewState())) return
    applyingRoute = true
    applyView(view)
    scheduleRefresh()
    void nextTick(() => { applyingRoute = false })
  },
)

// ── Saved views ────────────────────────────────────────────────────
interface SavedView {
  id: string
  name: string
  query: Record<string, string>
}
const VIEWS_KEY = 'alphaforge.factorViews'
function readSavedViews(): SavedView[] {
  try {
    const parsed = JSON.parse(localStorage.getItem(VIEWS_KEY) || '[]')
    return Array.isArray(parsed)
      ? parsed.filter((view) => view && typeof view.name === 'string' && view.query)
      : []
  } catch {
    return []
  }
}
const savedViews = ref<SavedView[]>(readSavedViews())
function persistSavedViews() {
  try {
    localStorage.setItem(VIEWS_KEY, JSON.stringify(savedViews.value))
  } catch {
    // Storage unavailable; the view applies for this session only.
  }
}
function saveCurrentView(name: string) {
  const trimmed = name.trim()
  if (!trimmed) return
  const query = currentViewQuery()
  const existing = savedViews.value.find((view) => view.name === trimmed)
  if (existing) existing.query = query
  else savedViews.value = [...savedViews.value, { id: `view-${Date.now()}`, name: trimmed, query }]
  persistSavedViews()
  addToast(t('Saved view "{name}"', { name: trimmed }), 'success')
}
function applySavedView(id: string) {
  const view = savedViews.value.find((item) => item.id === id)
  if (!view) return
  const next: LocationQueryRaw = { ...route.query }
  for (const key of VIEW_KEYS) delete next[key]
  Object.assign(next, view.query)
  void router.replace({ query: next })
}
function deleteSavedView(id: string) {
  savedViews.value = savedViews.value.filter((view) => view.id !== id)
  persistSavedViews()
}

// ── Create ──────────────────────────────────────────────────────────
const showEditor = ref(false)
const saving = ref(false)
const form = reactive({
  factor_name: '', expression: '', category: 'other', description: '', processors: [] as string[],
  expected_direction: 'higher_is_long', forward_period: 1, theoretical_basis: '', reference: '',
  tags: '', rebalance_frequency: 'daily', computation_cost_hint: 'low', license: 'internal',
})
const formError = ref('')

function openCreate() {
  form.factor_name = ''
  form.expression = ''
  form.category = 'other'
  form.description = ''
  form.processors = []
  form.expected_direction = 'higher_is_long'
  form.forward_period = 1
  form.theoretical_basis = ''
  form.reference = ''
  form.tags = ''
  form.rebalance_frequency = 'daily'
  form.computation_cost_hint = 'low'
  form.license = 'internal'
  formError.value = ''
  showEditor.value = true
}

async function submitForm() {
  if (!form.factor_name.trim() || !form.expression.trim()) {
    formError.value = t('Name and expression are required.')
    return
  }
  saving.value = true
  formError.value = ''
  try {
    const resp = (await factorsApi.register({
      factor_name: form.factor_name.trim(),
      expression: form.expression.trim(),
      category: form.category || 'other',
      description: form.description,
      processors: form.processors.join(','),
      expected_direction: form.expected_direction,
      forward_period: form.forward_period,
      theoretical_basis: form.theoretical_basis,
      reference: form.reference,
      tags: form.tags,
      rebalance_frequency: form.rebalance_frequency,
      computation_cost_hint: form.computation_cost_hint,
      license: form.license,
    })) as unknown as { status: string }
    if (resp.status === 'exists') addToast(t('Factor "{name}" already exists', { name: form.factor_name }), 'warning')
    else if (resp.status === 'restored') addToast(t('Restored {name} and applied the new definition', { name: form.factor_name }), 'success')
    else addToast(t('Registered {name}', { name: form.factor_name }), 'success')
    showEditor.value = false
    await refreshList()
  } catch (e: unknown) {
    formError.value = (e as any)?.response?.data?.detail || t('Registration failed')
  } finally {
    saving.value = false
  }
}

// ── Detail ──────────────────────────────────────────────────────────
const selected = ref<string | null>(null)
const analysis = ref<AnalysisResult | null>(null)
const decay = ref<DecayPoint[]>([])
const detailLoading = ref(false)
const detailError = ref('')
const detailMeta = ref<FactorRow | null>(null)
const batchId = computed(() => String((detailMeta.value as any)?.batch_id || ''))

// The factor's declared horizon is the default; changing it re-runs the
// analysis against that forward window (the stored IC uses the declared one).
const forwardPeriod = ref<number>(1)
const neutralize = ref<'none' | 'industry' | 'size' | 'both'>('none')
const forwardOptions = computed(() => {
  const values = new Set([1, 5, 10, 20])
  if (detailMeta.value?.forward_period) values.add(Number(detailMeta.value.forward_period))
  if (forwardPeriod.value) values.add(Number(forwardPeriod.value))
  return [...values].sort((a, b) => a - b)
})

interface ChangeLogEntry {
  id: number
  change_type: string
  old_value: Record<string, unknown>
  new_value: Record<string, unknown>
  changed_by: string
  created_at: string | null
}
const changeLog = ref<ChangeLogEntry[]>([])
const versions = ref<FactorVersionRow[]>([])
const versionsLoading = ref(false)
const restoringVersion = ref<number | null>(null)
const icStale = ref(false)

// Health state
const healthRow = ref<HealthOverviewRow | null>(null)
const healthByName = ref<Record<string, HealthOverviewRow>>({})
const healthIcSeries = ref<IcSeriesPoint[]>([])
const healthHistory = ref<MonitoringHistoryRow[]>([])
const healthAlerts = ref<AlertRow[]>([])
const healthLoading = ref(false)
const healthChecking = ref(false)

let icChart: echarts.ECharts | null = null
let decayChart: echarts.ECharts | null = null
let lsChart: echarts.ECharts | null = null
let healthChart: echarts.ECharts | null = null

async function loadHealthOverview() {
  try {
    const res = (await factorsApi.monitoringOverview(
      market.value,
      universe.value,
      interval.value,
    )) as unknown as { factors?: HealthOverviewRow[] }
    const map: Record<string, HealthOverviewRow> = {}
    for (const row of res.factors || []) map[row.factor_name] = row
    healthByName.value = map
  } catch {
    healthByName.value = {}
  }
}

async function openDetail(name: string) {
  selected.value = name
  rememberFactor(name)
  if (String(route.query.factor || '') !== name) {
    void router.replace({ query: { ...route.query, factor: name } })
  }
  analysis.value = null
  decay.value = []
  healthRow.value = null
  healthIcSeries.value = []
  healthHistory.value = []
  healthAlerts.value = []
  detailMeta.value = null
  changeLog.value = []
  versions.value = []
  icStale.value = false
  detailError.value = ''
  detailLoading.value = true
  healthLoading.value = true
  versionsLoading.value = true
  disposeCharts()

  // Load them independently: a monitoring or change-log failure must not hide
  // the metadata and stats that did load.
  const [metaR, overviewR, icR, historyR, alertsR, logR, versionsR] = await Promise.allSettled([
    factorsApi.detail(name, {
      market: market.value,
      universe: universe.value,
      interval: interval.value,
    }) as unknown as Promise<{
      factor: FactorRow
      libraries?: Array<{ ic_stale?: boolean }>
    }>,
    factorsApi.monitoringOverview(
      market.value,
      universe.value,
      interval.value,
    ) as unknown as Promise<{ factors?: HealthOverviewRow[] }>,
    factorsApi.icSeries(
      name,
      market.value,
      universe.value,
      interval.value,
      500,
    ) as unknown as Promise<{ series?: IcSeriesPoint[] }>,
    factorsApi.monitoringHistory(
      name,
      market.value,
      universe.value,
      interval.value,
      20,
    ) as unknown as Promise<{ history?: MonitoringHistoryRow[] }>,
    factorsApi.listAlerts({
      market: market.value,
      universe: universe.value,
      interval: interval.value,
      status: 'all',
      limit: 50,
    }) as unknown as Promise<{ alerts?: AlertRow[] }>,
    factorsApi.changeLog(name, 50) as unknown as Promise<{ changes?: ChangeLogEntry[] }>,
    factorsApi.versions(name) as unknown as Promise<{ versions?: FactorVersionRow[] }>,
  ])
  if (selected.value !== name) return

  if (metaR.status === 'fulfilled') {
    detailMeta.value = metaR.value.factor
    forwardPeriod.value = Number(detailMeta.value?.forward_period || 1)
    icStale.value = Boolean(metaR.value.libraries?.some(lib => lib.ic_stale))
    document.title = `${detailMeta.value?.factor || name} · AlphaForge`
  }
  if (overviewR.status === 'fulfilled') {
    const list = overviewR.value.factors || []
    const map: Record<string, HealthOverviewRow> = {}
    for (const row of list) map[row.factor_name] = row
    healthByName.value = map
    healthRow.value = list.find(r =>
      r.factor_name === name
      && r.market === market.value
      && (r.universe || '') === universe.value
      && (r.interval || '1d') === interval.value,
    ) ?? list.find(r => r.factor_name === name) ?? null
  }
  if (icR.status === 'fulfilled') healthIcSeries.value = icR.value.series || []
  if (historyR.status === 'fulfilled') healthHistory.value = historyR.value.history || []
  if (alertsR.status === 'fulfilled') {
    healthAlerts.value = (alertsR.value.alerts || []).filter(a =>
      a.factor_name === name
      && (!a.market || a.market === market.value)
      && (!a.universe || a.universe === universe.value)
      && (!a.interval || a.interval === interval.value),
    )
  }
  if (logR.status === 'fulfilled') changeLog.value = logR.value.changes || []
  if (versionsR.status === 'fulfilled') versions.value = versionsR.value.versions || []
  versionsLoading.value = false
  healthLoading.value = false
  await nextTick()
  if (selected.value === name) renderHealthChart()

  await loadAnalysis(name)
}

async function loadAnalysis(name: string) {
  detailLoading.value = true
  detailError.value = ''
  try {
    const a = (await factorsApi.analysis(
      name,
      market.value,
      universe.value,
      interval.value,
      forwardPeriod.value,
      neutralize.value,
    )) as unknown as AnalysisResult
    if (selected.value !== name) return
    analysis.value = a
    decay.value = (a.decay || []).map(d => ({
      period: d.lag,
      ic_mean: d.ic ?? 0,
      rank_ic_mean: 0,
      n_dates: 0,
    }))
  } catch (e: unknown) {
    if (selected.value !== name) return
    detailError.value = (e as any)?.response?.data?.detail || t('Analysis failed')
  } finally {
    if (selected.value === name) {
      detailLoading.value = false
      await nextTick()
      renderDetailCharts()
    }
  }
}

function reloadAnalysis() {
  if (selected.value) void loadAnalysis(selected.value)
}

function closeDetail() {
  document.title = `${t('Factor library')} · AlphaForge`
  clearLastFactor()
  selected.value = null
  analysis.value = null
  healthRow.value = null
  disposeCharts()
  const query = { ...route.query }
  delete query.factor
  delete query.tab
  void router.replace({ query })
}

function setDetailTab(tab: 'overview' | 'analysis' | 'health' | 'activity' | 'versions') {
  if (!selected.value) return
  void router.replace({ query: { ...route.query, factor: selected.value, tab } })
}

async function restoreVersion(version: number) {
  const name = selected.value
  if (!name || restoringVersion.value !== null) return
  restoringVersion.value = version
  try {
    const result = (await factorsApi.restoreVersion(name, version)) as unknown as {
      version: number
      changed: boolean
    }
    addToast(
      result.changed
        ? t('Restored v{n} as v{m}', { n: version, m: result.version })
        : t('This definition is already current'),
      'success',
    )
    await refreshList()
    await openDetail(name)
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Restore failed'), 'error')
  } finally {
    restoringVersion.value = null
  }
}

function createStrategyFromFactor() {
  const expression = detailMeta.value?.expression || analysis.value?.formula || ''
  void router.push({
    path: '/strategies',
    query: {
      view: 'new',
      ...(expression ? { expression } : {}),
      factor: selected.value || '',
      market: market.value,
      universe: universe.value,
      interval: interval.value,
    },
  })
}

async function ackAlert(al: AlertRow) {
  try {
    await factorsApi.acknowledgeAlert(al.factor_name, al.alert_type, interval.value)
    for (const row of healthAlerts.value) {
      if (row.factor_name === al.factor_name && row.alert_type === al.alert_type) {
        row.acknowledged = true
      }
    }
    addToast(t('Alert acknowledged'), 'success')
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Acknowledge failed'), 'error')
  }
}

// ── Expression editing ──────────────────────────────────────────────
const editOpen = ref(false)
const editSaving = ref(false)
const editError = ref('')
const editExpression = ref('')

function openEdit() {
  if (!selected.value) return
  editExpression.value = detailMeta.value?.expression || analysis.value?.formula || ''
  editError.value = ''
  editOpen.value = true
}

async function saveExpression() {
  const name = selected.value
  if (!name) return
  if (!editExpression.value.trim()) {
    editError.value = t('Expression is required.')
    return
  }
  editSaving.value = true
  editError.value = ''
  try {
    await factorsApi.updateExpression(name, editExpression.value.trim())
    editOpen.value = false
    addToast(t('Expression updated'), 'success')
    await refreshList()
    await openDetail(name)
  } catch (e: unknown) {
    editError.value = (e as any)?.response?.data?.detail || t('Failed to update the expression')
  } finally {
    editSaving.value = false
  }
}

async function checkHealth() {
  if (!selected.value) return
  healthChecking.value = true
  try {
    await factorsApi.checkMonitoring(
      selected.value,
      market.value,
      universe.value,
      interval.value,
    )
    const [h, hist] = await Promise.all([
      factorsApi.monitoringOverview(
        market.value,
        universe.value,
        interval.value,
      ) as unknown as Promise<{ factors?: HealthOverviewRow[] }>,
      factorsApi.monitoringHistory(
        selected.value,
        market.value,
        universe.value,
        interval.value,
        20,
      ) as unknown as Promise<{ history?: MonitoringHistoryRow[] }>,
    ])
    const list = h.factors || []
    healthRow.value = list.find(r =>
      r.factor_name === selected.value
      && r.market === market.value
      && (r.universe || '') === universe.value
      && (r.interval || '1d') === interval.value,
    ) ?? list.find(r => r.factor_name === selected.value) ?? null
    healthHistory.value = hist.history || []
  } catch {
    /* noop */
  } finally {
    healthChecking.value = false
  }
}

function renderDetailCharts() {
  const a = analysis.value
  if (!a) return

  const icEl = document.getElementById('factor-ic-chart')
  if (icEl && a.ic_series?.length) {
    icChart?.dispose()
    icChart = echarts.init(icEl)
    const series = a.ic_series.slice(-120)
    const rolling = new Map(
      ((a as any).rolling_ic || []).map((point: any) => [point.date, point.ic]),
    )
    icChart.setOption({
      grid: { left: 44, right: 12, top: 16, bottom: 24 },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: series.map(d => d.date), axisLabel: { fontSize: 9, hideOverlap: true } },
      yAxis: { type: 'value', axisLabel: { fontSize: 9 } },
      series: [
        {
          type: 'bar',
          data: series.map(d => ({ value: +(d.ic * 100).toFixed(3), itemStyle: { color: d.ic >= 0 ? '#059669' : '#dc2626' } })),
          barMaxWidth: 4,
        },
        {
          name: t('Rolling mean'),
          type: 'line',
          showSymbol: false,
          data: series.map((d) => {
            const value = rolling.get(d.date)
            return value == null ? null : +(Number(value) * 100).toFixed(4)
          }),
          lineStyle: { color: '#f59e0b', width: 1.6 },
        },
      ],
    })
  }

  const decayEl = document.getElementById('factor-decay-chart')
  if (decayEl && decay.value.length) {
    decayChart?.dispose()
    decayChart = echarts.init(decayEl)
    decayChart.setOption({
      grid: { left: 44, right: 12, top: 16, bottom: 24 },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: decay.value.map(d => `${d.period}D`), axisLabel: { fontSize: 9 } },
      yAxis: { type: 'value', axisLabel: { fontSize: 9, formatter: '{value}%' } },
      series: [{
        type: 'bar',
        data: decay.value.map(d => ({ value: +((d.ic_mean ?? 0) * 100).toFixed(3), itemStyle: { color: (d.ic_mean ?? 0) >= 0 ? '#059669' : '#dc2626' } })),
        barMaxWidth: 26,
      }],
    })
  }

  const lsEl = document.getElementById('factor-ls-chart')
  if (lsEl && a.ls_cumulative?.length) {
    lsChart?.dispose()
    lsChart = echarts.init(lsEl)
    const ls = a.ls_cumulative
    lsChart.setOption({
      grid: { left: 52, right: 12, top: 16, bottom: 24 },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: ls.map(d => d.date), axisLabel: { fontSize: 9, hideOverlap: true } },
      yAxis: { type: 'value', axisLabel: { fontSize: 9, formatter: (v: number) => `${(v * 100).toFixed(0)}%` } },
      series: [{
        type: 'line',
        showSymbol: false,
        data: ls.map(d => d.cumulative),
        lineStyle: { color: '#3b82f6', width: 1.6 },
        areaStyle: { color: 'rgba(59,130,246,0.08)' },
      }],
    })
  }
}

function disposeCharts() {
  icChart?.dispose(); icChart = null
  decayChart?.dispose(); decayChart = null
  lsChart?.dispose(); lsChart = null
  healthChart?.dispose(); healthChart = null
}

function renderHealthChart() {
  const el = document.getElementById('factor-health-chart')
  if (!el || !healthIcSeries.value.length) return
  healthChart?.dispose()
  healthChart = echarts.init(el)
  healthChart.setOption({
    grid: { left: 44, right: 12, top: 16, bottom: 24 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: healthIcSeries.value.map(d => d.date), axisLabel: { fontSize: 9, hideOverlap: true } },
    yAxis: { type: 'value', axisLabel: { fontSize: 9 } },
    series: [{
      type: 'bar',
      data: healthIcSeries.value.map(d => ({ value: +d.ic.toFixed(4), itemStyle: { color: d.ic >= 0 ? '#059669' : '#dc2626' } })),
      barMaxWidth: 4,
    }],
  })
}

function resizeCharts() {
  icChart?.resize(); decayChart?.resize(); lsChart?.resize(); healthChart?.resize()
}

function fmtIC(v: number | null | undefined) { return v == null ? '—' : v.toFixed(4) }
function fmtDrift(v: number | null | undefined) { return v == null ? '—' : (v >= 0 ? '+' : '') + v.toFixed(4) }
function fmtDate(d: string | null | undefined) { return d ? d.slice(0, 19).replace('T', ' ') : '—' }
function statusBadge(s: string) { return { healthy: 'green', warning: 'amber', critical: 'red', unknown: 'gray' }[s] || 'gray' }

// ── Compute ─────────────────────────────────────────────────────────
const progress = ref<ComputeState | null>(null)
const computeBusy = ref(false)

const computeRunning = computed(() => progress.value?.status === 'running' || progress.value?.status === 'queued')

// A factor compute is a job like any other: the backend pushes its transitions,
// so the bar tracks the event instead of polling /compute/progress.
async function pollProgressOnce() {
  try {
    const p = (await factorsApi.computeProgress()) as unknown as ComputeState
    progress.value = p
    if (p.status !== 'running' && p.status !== 'queued') {
      computeBusy.value = false
      await refreshList()
      if (selected.value) await openDetail(selected.value)
    }
  } catch {
    computeBusy.value = false
  }
}

const stopComputeWatch = onRealtime('job', event => {
  if (event.job_type !== 'factor') return
  if (event.status === 'queued' || event.status === 'running') {
    computeBusy.value = true
    void pollProgressOnce()
    return
  }
  void pollProgressOnce()
})
onUnmounted(stopComputeWatch)
function startPolling() {
  void pollProgressOnce()
}
function stopPolling() {
  /* the subscription lives with the page */
}

async function refreshProgress() {
  try {
    progress.value = (await factorsApi.computeProgress()) as unknown as ComputeState
  } catch { /* idle */ }
}

async function startCompute(factorName?: string) {
  computeBusy.value = true
  try {
    const resp = (factorName
      ? await factorsApi.computeSingle(factorName, market.value, universe.value, interval.value)
      : await factorsApi.computeAll(market.value, universe.value, interval.value)) as unknown as { status: string }
    if (resp.status === 'started' || resp.status === 'already_running') {
      await refreshProgress()
      startPolling()
      }
  } catch (e: unknown) {
    computeBusy.value = false
    addToast((e as any)?.response?.data?.detail || t('Failed to start compute'), 'error')
  }
}

async function cancelCompute() {
  try {
    await factorsApi.cancelCompute()
    await refreshProgress()
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Nothing to cancel'), 'warning')
  }
}

// ── Row actions ─────────────────────────────────────────────────────
const deleteTarget = ref<string | null>(null)

async function toggleStatus(row: Row) {
  try {
    await store.toggleStatus(row.factor)
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Status update failed'), 'error')
  }
}

async function changeTier(row: Row, tier: string) {
  try {
    await store.setTier(row.factor, tier)
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Tier update failed'), 'error')
  }
}

async function confirmDelete() {
  const name = deleteTarget.value
  deleteTarget.value = null
  if (!name) return
  try {
    await store.remove(name)
    if (selected.value === name) closeDetail()
    await refreshList()
    addToast(t('Deleted {name}', { name }), 'success')
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Delete failed'), 'error')
  }
}

async function restoreFactor(row: Row) {
  try {
    await store.restore(row.factor)
    await refreshList()
    addToast(t('Restored {name}', { name: row.factor }), 'success')
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Restore failed'), 'error')
  }
}

function toggleShowDeleted() {
  void store.setFilters({ include_deleted: !store.filters.include_deleted })
  page.value = 1
  scheduleRefresh()
}

// ── Submission workflow ─────────────────────────────────────────────
async function submitFactor(name: string) {
  try {
    await factorsApi.submit(name)
    addToast(t('{name} submitted for review', { name }), 'success')
    await refreshList()
    if (selected.value === name) await openDetail(name)
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Submit failed'), 'error')
  }
}

async function reviewFactor(name: string, decision: 'approve' | 'reject') {
  const notes = window.prompt(decision === 'approve' ? t('Approval notes (optional):') : t('Rejection reason:'), '')
  if (notes === null) return
  try {
    await factorsApi.review(name, decision, notes)
    addToast(decision === 'approve' ? t('{name} approved', { name }) : t('{name} rejected', { name }), 'success')
    await refreshList()
    if (selected.value === name) await openDetail(name)
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Review failed'), 'error')
  }
}

function submissionBadge(s?: string) {
  return { draft: 'gray', pending: 'amber', approved: 'green', rejected: 'red' }[s || ''] || 'gray'
}

function submissionEventLabel(kind: string): string {
  const labels: Record<string, string> = {
    submission_submit: 'submitted for review',
    submission_approve: 'approved',
    submission_reject: 'rejected',
    tier: 'tier changed',
    status: 'status changed',
    expression: 'expression updated',
    metadata: 'metadata updated',
  }
  return labels[kind] ? t(labels[kind]) : kind
}

function submissionNotes(c: ChangeLogEntry): string {
  const n = (c.new_value || {}) as { notes?: string; submission_status?: string }
  return n.notes ? `— ${n.notes}` : ''
}

// ── Formatting ──────────────────────────────────────────────────────
function fmtPct(v: number | null, digits = 2) {
  return v == null ? '—' : `${(v * 100).toFixed(digits)}%`
}
function fmtNum(v: number | null, digits = 2) {
  return v == null ? '—' : v.toFixed(digits)
}
function icClass(v: number | null) {
  if (v == null) return ''
  return v > 0.03 ? 'pos' : v < -0.03 ? 'neg' : ''
}

onMounted(async () => {
  research.apply({ market: market.value, universe: universe.value, interval: interval.value })
  applyView(initialView)
  syncContextQuery()
  await refreshList()
  void loadHealthOverview()
  await refreshProgress()
  const factor = String(route.query.factor || '')
  if (factor) {
    autoSelectDone = true
    await openDetail(factor)
  } else if (!autoSelectDone && view.value === 'library') {
    autoSelectDone = true
    const candidate = [lastFactor.value, rows.value[0]?.factor].find(
      name => name && rows.value.some(row => row.factor === name),
    )
    if (candidate) await openDetail(candidate)
  }
  if (progress.value?.status === 'running' || progress.value?.status === 'queued') {
    startPolling()
  }
  window.addEventListener('resize', resizeCharts)
})

watch([market, universe], () => {
  page.value = 1
  void refreshList()
  void loadHealthOverview()
  // The detail pane is scoped to the picker; leaving stale IC under a new
  // market/universe would misrepresent what is on screen.
  if (selected.value) void openDetail(selected.value)
})
watch(interval, () => {
  page.value = 1
  void refreshList()
  void loadHealthOverview()
  if (selected.value) void openDetail(selected.value)
})

// Keep the research context (persisted per browser) and the URL in step with
// the picker, so Markets → Factors → Indicators open on the same market.
function syncContextQuery() {
  if (
    String(route.query.market || '') === market.value
    && String(route.query.universe || '') === universe.value
    && String(route.query.interval || '') === interval.value
  ) {
    return
  }
  void router.replace({
    query: {
      ...route.query,
      ...(selected.value ? { factor: selected.value } : {}),
      market: market.value,
      universe: universe.value,
      interval: interval.value,
    },
  })
}
watch([market, universe, interval], ([m, u, i]) => {
  research.apply({ market: m, universe: u, interval: i })
  syncContextQuery()
})
watch(
  () => route.query.factor,
  (value) => {
    const factor = String(value || '')
    if (factor && factor !== selected.value) void openDetail(factor)
    // Context/filter navigations can carry a query snapshot taken before the
    // selection was made; restore it instead of dropping the canvas.
    else if (!factor && selected.value) {
      void router.replace({ query: { ...route.query, factor: selected.value } })
    }
  },
)
watch(detailTab, async () => {
  await nextTick()
  if (selected.value) {
    renderDetailCharts()
    renderHealthChart()
  }
})

// ── Compute jobs ────────────────────────────────────────────────────
const COMPUTE_TYPES = new Set(['all', 'single', 'missing'])
const computeJobs = ref<JobRow[]>([])
const computeJobsLoading = ref(false)

async function loadComputeJobs() {
  computeJobsLoading.value = true
  try {
    const resp = (await jobsApi.list({ types: 'all,single,missing', limit: 100 })) as unknown as { jobs?: JobRow[] }
    computeJobs.value = (resp.jobs || []).filter(job => COMPUTE_TYPES.has(job.job_type))
  } catch {
    computeJobs.value = []
  } finally {
    computeJobsLoading.value = false
  }
}

function computeJobType(type: string) {
  return { all: 'All factors', single: 'Single factor', missing: 'Missing IC' }[type] || type
}

function jobStatusBadge(status: string) {
  return { queued: 'gray', running: 'amber', completed: 'green', failed: 'red', cancelled: 'gray' }[status] || 'gray'
}

function jobAgo(value?: string | null) {
  if (!value) return '—'
  const stamp = new Date(value.replace(' ', 'T')).getTime()
  if (Number.isNaN(stamp)) return value
  const seconds = Math.max(0, Math.round((Date.now() - stamp) / 1000))
  if (seconds < 60) return `${seconds}s`
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h`
  return `${Math.round(seconds / 86400)}d`
}

async function cancelComputeJob(job: JobRow) {
  try {
    await jobsApi.cancel(job.id)
    await loadComputeJobs()
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Nothing to cancel'), 'warning')
  }
}

function openJob(id: string) {
  void router.push({ path: '/settings/jobs', query: { job: id } })
}

watch(view, value => {
})

onUnmounted(() => {
  window.removeEventListener('resize', resizeCharts)
  disposeCharts()
})
</script>

<template>
  <div>
    <div v-if="view !== 'library' && view !== 'pools'" class="page-toolbar">
      <MarketPicker
        v-model:market="market"
        v-model:universe="universe"
        v-model:interval="interval"
        compact
        :disabled="computeRunning"
      />
    </div>

    <WorkbenchLayout
      v-if="view === 'library'"
      browser-label="Factor list"
      flush
    >
      <template #browser>
        <div class="factor-browser-tools">
          <MarketPicker
            v-model:market="market"
            v-model:universe="universe"
            v-model:interval="interval"
            compact
            :disabled="computeRunning"
          />
          <div class="row-actions">
            <button class="btn btn-xs" :disabled="computeBusy || computeRunning" @click="startCompute()">{{ t('Compute All') }}</button>
            <button class="btn btn-xs btn-primary" @click="openCreate">{{ t('+ New Factor') }}</button>
          </div>
        </div>
        <FactorBrowser
          :rows="rows"
          :total="store.total"
          :loading="store.loading"
          :page-count="pageCount"
          :health="healthByName"
          :filters="filters"
          :tiers="TIERS"
          :sort-key="sortKey"
          :sort-dir="sortDir"
          :selected="selected"
          :fmt-pct="fmtPct"
          :fmt-num="fmtNum"
          :ic-class="icClass"
          :open-detail="openDetail"
          :on-search-input="onSearchInput"
          :toggle-array-filter="toggleArrayFilter"
          :toggle-sort="toggleSort"
          v-model:page="page"
        />
      </template>

      <template #canvas>
        <!-- Compute progress -->
        <div v-if="progress && (computeRunning || computeBusy)" class="card compute-bar">
          <div class="compute-head">
            <span class="compute-title">{{ t('Computing — {status}', { status: t(progress.status) }) }}</span>
            <span class="compute-pct">{{ progress.progress }}%</span>
            <button class="btn btn-xs" @click="cancelCompute">{{ t('Cancel') }}</button>
          </div>
          <div class="ic-bar-bg"><div class="ic-bar" :style="{ width: progress.progress + '%', background: 'var(--primary)' }"></div></div>
          <div v-if="progress.logs?.length" class="compute-log">{{ progress.logs[progress.logs.length - 1].msg }}</div>
          <div v-if="progress.error" class="compute-err">{{ progress.error }}</div>
        </div>

        <div v-if="!selected" class="card factor-canvas-empty">
          <h3>{{ t('Select a factor') }}</h3>
          <p class="sub">{{ t('Pick a factor from the browser to see its expression, IC analysis and health without leaving the list.') }}</p>
        </div>

        <template v-else>
          <div class="card factor-canvas-head">
            <div class="detail-head">
              <div>
                <h3>
                  {{ selected }}
                  <span class="badge gray">{{ detailMeta?.category || analysis?.category || '—' }}</span>
                  <span v-if="detailMeta?.current_version" class="badge blue">v{{ detailMeta.current_version }}</span>
                  <span v-if="icStale" class="badge amber" :title="t('IC from an older definition')">{{ t('stale IC') }}</span>
                </h3>
                <span class="sub mono">{{ detailMeta?.expression || analysis?.formula || '—' }}</span>
              </div>
              <div class="row-actions">
                <button class="btn btn-xs" :disabled="computeBusy" @click="startCompute(selected!)">{{ t('Compute') }}</button>
                <button class="btn btn-xs" @click="openEdit">{{ t('Edit expression') }}</button>
                <button class="btn btn-xs" @click="createStrategyFromFactor">{{ t('Create strategy') }}</button>
              </div>
            </div>
            <div class="tab-bar factor-tabs">
              <button class="tab-btn" :class="{ active: detailTab === 'analysis' }" @click="setDetailTab('analysis')">{{ t('IC analysis') }}</button>
              <button class="tab-btn" :class="{ active: detailTab === 'overview' }" @click="setDetailTab('overview')">{{ t('Overview') }}</button>
              <button class="tab-btn" :class="{ active: detailTab === 'health' }" @click="setDetailTab('health')">{{ t('Health') }}</button>
              <button class="tab-btn" :class="{ active: detailTab === 'versions' }" @click="setDetailTab('versions')">{{ t('Versions') }}</button>
              <button class="tab-btn" :class="{ active: detailTab === 'activity' }" @click="setDetailTab('activity')">{{ t('Activity') }}</button>
              <label v-if="detailTab === 'analysis'" class="forward-pick">
                {{ t('Forward') }}
                <select v-model.number="forwardPeriod" class="select-sm" @change="reloadAnalysis">
                  <option v-for="p in forwardOptions" :key="p" :value="p">{{ t('{n}d', { n: p }) }}</option>
                </select>
              </label>
              <label v-if="detailTab === 'analysis' && market === 'cn_a'" class="forward-pick">
                {{ t('Neutralize') }}
                <select v-model="neutralize" class="select-sm" @change="reloadAnalysis">
                  <option value="none">{{ t('None') }}</option>
                  <option value="industry">{{ t('Industry') }}</option>
                  <option value="size">{{ t('Size') }}</option>
                  <option value="both">{{ t('Both') }}</option>
                </select>
              </label>
            </div>
          </div>

          <FactorOverview
            v-if="detailTab === 'overview'"
            :selected="selected"
            :detail-meta="detailMeta"
            :analysis="analysis"
            :change-log="changeLog"
            @strategy="createStrategyFromFactor"
            @tier="(tier) => detailMeta && changeTier(detailMeta as any, tier)"
          />

          <FactorAnalysis
            v-else-if="detailTab === 'analysis'"
            :analysis="analysis"
            :loading="detailLoading"
            :error="detailError"
          />

          <FactorHealthPanel
            v-else-if="detailTab === 'health'"
            :selected="selected"
            :health-row="healthRow"
            :health-loading="healthLoading"
            :health-checking="healthChecking"
            :health-ic-series="healthIcSeries"
            :health-history="healthHistory"
            :health-alerts="healthAlerts"
            @check="checkHealth"
            @ack="ackAlert"
          />

          <div v-else-if="detailTab === 'versions'" class="card factor-versions">
            <div class="detail-head">
              <div>
                <h3>{{ t('Definition versions') }}</h3>
                <span class="sub">{{ t('{n} versions', { n: versions.length }) }}</span>
              </div>
            </div>
            <div v-if="versionsLoading" class="placeholder"><p>{{ t('Loading versions…') }}</p></div>
            <div v-else-if="!versions.length" class="sub">{{ t('No versions recorded yet.') }}</div>
            <div v-else class="table-scroll">
              <table class="af">
                <thead>
                  <tr>
                    <th>{{ t('Version') }}</th>
                    <th>{{ t('Expression') }}</th>
                    <th>{{ t('Forward') }}</th>
                    <th>{{ t('Note') }}</th>
                    <th>{{ t('By') }}</th>
                    <th>{{ t('Created') }}</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="v in versions" :key="v.version">
                    <td class="mono">
                      v{{ v.version }}
                      <span v-if="v.version === detailMeta?.current_version" class="badge green">{{ t('current') }}</span>
                    </td>
                    <td class="mono ver-expr" :title="v.expression">{{ v.expression || '—' }}</td>
                    <td>{{ t('{n}d', { n: v.forward_period }) }}</td>
                    <td>{{ v.note || '—' }}</td>
                    <td>{{ v.created_by || '—' }}</td>
                    <td class="mono">{{ String(v.created_at || '').slice(0, 16).replace('T', ' ') || '—' }}</td>
                    <td>
                      <button
                        class="btn btn-xs"
                        :disabled="v.version === detailMeta?.current_version || restoringVersion !== null"
                        @click="restoreVersion(v.version)"
                      >
                        {{ restoringVersion === v.version ? t('Restoring…') : t('Restore') }}
                      </button>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <div v-else class="card factor-activity">
            <div class="detail-head">
              <div>
                <h3>{{ t('Activity') }}</h3>
                <span class="sub">{{ changeLog.length }} {{ t('changes') }}</span>
              </div>
            </div>
            <div v-if="!changeLog.length" class="sub">{{ t('No activity yet.') }}</div>
            <div v-for="entry in changeLog" :key="entry.id" class="fa-row">
              <div class="fa-top">
                <span class="fa-type">{{ t(entry.change_type) }}</span>
                <span class="fa-when mono">{{ String(entry.created_at || '').slice(0, 16).replace('T', ' ') }}</span>
              </div>
              <div class="fa-by">{{ entry.changed_by || '—' }}</div>
            </div>
          </div>
        </template>
      </template>
    </WorkbenchLayout>

    <FactorMining
      v-else-if="view === 'mining'"
      :market="market"
      :universe="universe"
      :interval="interval"
    />

    <MarketScreener
      v-else-if="view === 'screen'"
      :market="market"
      :interval="interval"
      :universes="universes"
    />

    <FactorPools v-else-if="view === 'pools'" />

    <FactorCompare
      v-else-if="view === 'compare'"
      :market="market"
      :universe="universe"
      :interval="interval"
    />

    <!-- ═══ Create ═══ -->
    <FactorCreateModal
      v-if="showEditor"
      :saving="saving"
      :form-error="formError"
      :submit="submitForm"
      v-model:form="form"
      @close="showEditor = false"
    />

    <FactorEditModal
      v-if="editOpen"
      :saving="editSaving"
      :error="editError"
      :save="saveExpression"
      v-model:expression="editExpression"
      @close="editOpen = false"
    />
    <ConfirmDialog
      :visible="!!deleteTarget"
      :title="t('Delete factor')"
      :message="t('Soft-delete {name}? It is hidden from the list but can be restored by registering it again or with Show deleted → Restore.', { name: deleteTarget! })"
      :confirmText="t('Delete')"
      danger
      @confirm="confirmDelete"
      @cancel="deleteTarget = null"
    />
  </div>
</template>

<style scoped>
.factor-browser-tools { display: flex; flex-direction: column; gap: 6px; margin-bottom: 8px; }
.factor-browser-tools :deep(.market-picker) { display: flex; flex-wrap: wrap; gap: 6px; width: 100%; }
.factor-browser-tools :deep(.mp-field) { flex: 1 1 78px; min-width: 0; }
.factor-browser-tools :deep(.mp-field select) { width: 100%; min-width: 0; }
.factor-activity { display: flex; flex-direction: column; gap: 8px; }
.fa-row { border-bottom: 1px solid var(--border); padding-bottom: 6px; }
.fa-top { display: flex; justify-content: space-between; gap: 8px; }
.fa-type { font-size: 11px; font-weight: 600; }
.fa-when { font-size: 10px; color: var(--text2); }
.fa-by { font-size: 10px; color: var(--text2); margin-top: 2px; }
.factor-canvas-head { padding: 10px 12px; }
.factor-canvas-head .detail-head { margin-bottom: 4px; }
.factor-tabs { margin-top: 4px; }
.forward-pick { display: inline-flex; align-items: center; gap: 4px; font-size: 10px; color: var(--text2); }
.forward-pick:first-of-type { margin-left: auto; }
.ver-expr { max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.factor-canvas-empty { padding: 28px 20px; text-align: center; }
.factor-context { display: flex; flex-direction: column; gap: 5px; }
.factor-context .wb-kv .select-sm { max-width: 110px; }
.wb-title { font-size: 11px; font-weight: 600; margin-bottom: 4px; }
.wb-kv { display: flex; justify-content: space-between; gap: 8px; font-size: 11px; color: var(--text2); }
.wb-kv b { color: var(--text); font-weight: 600; text-align: right; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 60%; }
.wb-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.wb-tags { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
.back-link { border: none; background: transparent; color: var(--text2); font-size: 11px; padding: 0; cursor: pointer; }
.back-link:hover { color: var(--primary); }
.pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding-top: 8px;
}
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 12px; }
.header-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; justify-content: flex-start; margin-top: 8px; }
.page-header { display: block; }
.compute-bar { padding: 10px 12px; margin-bottom: 12px; }
.compute-head { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
.compute-title { font-size: 12px; font-weight: 600; }
.compute-pct { font-size: 12px; color: var(--text2); margin-left: auto; }
.compute-log { margin-top: 6px; font-size: 11px; color: var(--text2); font-family: var(--mono); }
.compute-err { margin-top: 6px; font-size: 11px; color: var(--red); }
.detail-head { display: flex; align-items: center; gap: 10px; }
.detail-name { font-size: 14px; font-weight: 600; }
.expr {
  margin-top: 8px; font-family: var(--mono); font-size: 12px;
  background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 8px 10px;
  overflow-x: auto; white-space: nowrap;
}
.expr-cell { max-width: 260px; overflow: hidden; text-overflow: ellipsis; font-family: var(--mono); font-size: 10px; color: var(--text2); }
.meta-strip { display: flex; flex-wrap: wrap; gap: 6px 14px; margin-top: 8px; font-size: 11px; color: var(--text2); }
.meta-strip b { color: var(--text); font-weight: 500; margin-right: 3px; }
.basis { margin-top: 6px; font-size: 11px; color: var(--text2); line-height: 1.5; }
.basis b { color: var(--text); font-weight: 500; margin-right: 4px; }
.timeline ul { list-style: none; padding-left: 0; margin: 6px 0 0 0; }
.timeline li { display: flex; gap: 10px; padding: 3px 0; border-bottom: 1px dashed var(--border); font-size: 11px; align-items: baseline; }
.ev-type { font-weight: 600; min-width: 130px; color: var(--text); }
.ev-submission_approve .ev-type { color: #2ea043; }
.ev-submission_reject .ev-type { color: #d73a49; }
.ev-submission_submit .ev-type { color: #b58800; }
.ev-actor { color: var(--primary); min-width: 100px; }
.ev-when { color: var(--text2); min-width: 140px; }
.ev-notes { color: var(--text2); flex: 1; }
.row { cursor: pointer; }
.row.deleted { opacity: 0.6; }
.muted { color: var(--text2); }
.edit-field { display: flex; flex-direction: column; gap: 4px; font-size: 11px; color: var(--text2); }
.name { font-weight: 500; }
.num { text-align: right; font-variant-numeric: tabular-nums; }
.sortable { cursor: pointer; user-select: none; }
.sortable:hover { color: var(--text); }
.actions { display: flex; gap: 4px; }
.tier-cell { width: 1%; white-space: nowrap; }
.tier-select {
  font-size: 11px; font-weight: 600; padding: 2px 6px; border-radius: 4px; cursor: pointer;
  border: 1px solid var(--border); background: var(--card); color: var(--text2);
}
.tier-select.tier-candidate { color: var(--primary); border-color: var(--primary); }
.tier-select.tier-live { color: var(--green); border-color: var(--green); }
.factors-table th:first-child, .factors-table td:first-child {
  position: sticky;
  left: 0;
  background: var(--card);
  z-index: 1;
}
.factors-table th:first-child { z-index: 2; }
.factors-table th:last-child,
.factors-table td:last-child {
  position: sticky;
  right: 0;
  background: var(--card);
  z-index: 1;
}
.factors-table th:last-child { z-index: 2; }
.factors-table tr:hover td:last-child { background: var(--hover); }
.chart { height: 240px; }
.lbl { color: var(--text2); width: 140px; }
.pos { color: var(--green); }
.neg { color: var(--red); }
.hint { font-size: 11px; color: var(--text2); margin-top: 6px; }
.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.form-grid label { display: flex; flex-direction: column; gap: 4px; font-size: 11px; color: var(--text2); }
.form-grid .span-2 { grid-column: span 2; }
.field-label { font-size: 11px; color: var(--text2); }
.proc-list { display: flex; flex-wrap: wrap; gap: 8px 14px; margin-top: 6px; }
.proc { display: flex; flex-direction: row; align-items: center; gap: 4px; font-size: 11px; color: var(--text); }
.err { margin-top: 8px; font-size: 12px; }
.placeholder { text-align: center; padding: 32px; color: var(--text2); font-size: 13px; }
.sub-label { font-size: 11px; font-weight: 600; margin-bottom: 6px; color: var(--text2); }
.sub-table { font-size: 10px; }
.mono { font-family: var(--mono); font-size: 10px; }
.detail-tabs { margin-bottom: 10px; }
.list-head { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; }
.list-head h3 { margin: 0; }
.list-head .sub { flex: 1; }
.progress-cell { display: flex; align-items: center; gap: 8px; min-width: 150px; }
.job-bar { flex: 1; height: 6px; border-radius: 999px; background: var(--border); overflow: hidden; }
.job-bar span { display: block; height: 100%; background: var(--primary); transition: width 0.25s ease; }
.pct { font-variant-numeric: tabular-nums; color: var(--text2); font-size: 10px; }
.current-cell { font-size: 11px; color: var(--text2); max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.row-actions { display: flex; gap: 6px; }
.flip { color: var(--amber); font-size: 9px; margin-left: 4px; text-transform: uppercase; }
.alerts-cell { max-width: 180px; }
.alert-chip { display: block; font-size: 10px; color: var(--amber); }
.alerts-list { display: flex; flex-direction: column; gap: 4px; }
.alert-line { display: flex; align-items: center; gap: 6px; font-size: 10px; }
.empty-inline { color: var(--text2); font-size: 11px; padding: 8px 0; }
.metric-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.metric-grid .stat-card { margin: 0; }
@media (max-width: 900px) { .metric-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 560px) { .metric-grid { grid-template-columns: 1fr; } }
</style>
