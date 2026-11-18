<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref } from 'vue'
import * as echarts from 'echarts'
import MarketPicker from '../components/MarketPicker.vue'
import { PROCESSORS, TIERS, factorsApi } from '../services/factors'
import { useFactorStore } from '../stores/factors'
import { useToast } from '../stores/toast'
import { usePolling } from '../composables'
import AfModal from '../components/AfModal.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import type {
  AlertRow,
  AnalysisResult,
  ComputeState,
  DecayPoint,
  FactorRow,
  HealthOverviewRow,
  IcSeriesPoint,
  MonitoringHistoryRow,
} from '../types'

const store = useFactorStore()
const { addToast } = useToast()

const market = ref<string>('cn_a')
const universe = ref<string>('all')
const interval = ref<string>('1d')
const sortKey = ref<'ic_mean' | 'ic_ir' | 'ic_positive_ratio' | 'factor' | 'category'>('ic_mean')
const sortDir = ref<'asc' | 'desc'>('desc')

const filters = reactive({
  q: '',
  status: [] as string[],
  tier: [] as string[],
  submission_status: [] as string[],
  author: [] as string[],
  computation_cost_hint: [] as string[],
  license: [] as string[],
})

let searchDebounce: ReturnType<typeof setTimeout> | null = null
function onSearchInput() {
  if (searchDebounce) clearTimeout(searchDebounce)
  searchDebounce = setTimeout(() => {
    store.setFilters({ q: filters.q })
  }, 250)
}

function toggleArrayFilter(key: 'status' | 'tier' | 'submission_status' | 'author' | 'computation_cost_hint' | 'license', value: string) {
  const cur = filters[key]
  const next = cur.includes(value) ? cur.filter(v => v !== value) : [...cur, value]
  filters[key] = next
  store.setFilters({ [key]: next })
}

function changeSort(key: typeof sortKey.value) {
  if (sortKey.value === key) {
    sortDir.value = sortDir.value === 'asc' ? 'desc' : 'asc'
  } else {
    sortKey.value = key
    sortDir.value = key === 'factor' || key === 'category' ? 'asc' : 'desc'
  }
}

const authorOptions = computed(() => [...new Set(store.factors.map(f => f.author).filter((a): a is string => !!a))].sort())

interface Row extends FactorRow {
  ic_mean: number | null
  ic_ir: number | null
  ic_positive_ratio: number | null
}

const rows = computed<Row[]>(() => {
  let out: Row[] = store.factors.map(f => {
    const m = store.metrics[f.factor]
    return { ...f, ic_mean: m?.ic_mean ?? null, ic_ir: m?.ic_ir ?? null, ic_positive_ratio: m?.ic_positive_ratio ?? null }
  })

  const dir = sortDir.value === 'asc' ? 1 : -1
  out.sort((a, b) => {
    const av = a[sortKey.value]
    const bv = b[sortKey.value]
    if (typeof av === 'string' || typeof bv === 'string') {
      return String(av ?? '').localeCompare(String(bv ?? '')) * dir
    }
    const an = av == null ? -Infinity : Number(av)
    const bn = bv == null ? -Infinity : Number(bv)
    return (an - bn) * dir
  })
  return out
})

function toggleSort(key: typeof sortKey.value) {
  changeSort(key)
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
    formError.value = 'Name and expression are required.'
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
    if (resp.status === 'exists') addToast(`Factor "${form.factor_name}" already exists`, 'warning')
    else addToast(`Registered ${form.factor_name}`, 'success')
    showEditor.value = false
    await store.refresh()
  } catch (e: unknown) {
    formError.value = (e as any)?.response?.data?.detail || 'Registration failed'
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

interface ChangeLogEntry {
  id: number
  change_type: string
  old_value: Record<string, unknown>
  new_value: Record<string, unknown>
  changed_by: string
  created_at: string | null
}
const changeLog = ref<ChangeLogEntry[]>([])

// Health state
const healthRow = ref<HealthOverviewRow | null>(null)
const healthIcSeries = ref<IcSeriesPoint[]>([])
const healthHistory = ref<MonitoringHistoryRow[]>([])
const healthAlerts = ref<AlertRow[]>([])
const healthLoading = ref(false)
const healthChecking = ref(false)

let icChart: echarts.ECharts | null = null
let decayChart: echarts.ECharts | null = null
let lsChart: echarts.ECharts | null = null
let healthChart: echarts.ECharts | null = null

async function openDetail(name: string) {
  selected.value = name
  analysis.value = null
  decay.value = []
  healthRow.value = null
  healthIcSeries.value = []
  healthHistory.value = []
  healthAlerts.value = []
  detailMeta.value = null
  changeLog.value = []
  detailError.value = ''
  detailLoading.value = true
  healthLoading.value = true
  disposeCharts()

  // Load factor metadata, health data and change log. A monitoring failure
  // must not blank the metadata pane.
  let metaLoaded = false
  try {
    const [meta, h, ic, hist, al, cl] = await Promise.all([
      factorsApi.detail(name) as unknown as Promise<{ factor: FactorRow }>,
      factorsApi.monitoringOverview(market.value, universe.value) as unknown as Promise<{ factors?: HealthOverviewRow[] }>,
      factorsApi.icSeries(name, market.value, universe.value, 500) as unknown as Promise<{ series?: IcSeriesPoint[] }>,
      factorsApi.monitoringHistory(name, market.value, universe.value, 20) as unknown as Promise<{ history?: MonitoringHistoryRow[] }>,
      factorsApi.listAlerts({ market: market.value, universe: universe.value, status: 'all', limit: 50 }) as unknown as Promise<{ alerts?: AlertRow[] }>,
      factorsApi.changeLog(name, 50) as unknown as Promise<{ changes?: ChangeLogEntry[] }>,
    ])
    if (selected.value !== name) return
    detailMeta.value = meta.factor
    healthRow.value = h.factors?.find(r => r.factor_name === name) ?? null
    healthIcSeries.value = ic.series || []
    healthHistory.value = hist.history || []
    healthAlerts.value = (al.alerts || []).filter(a => a.factor_name === name)
    changeLog.value = cl.changes || []
    metaLoaded = true
    await nextTick()
    renderHealthChart()
  } catch (e: unknown) {
    if (selected.value === name) {
      detailError.value = (e as any)?.response?.data?.detail || 'Failed to load factor'
    }
  } finally {
    healthLoading.value = false
  }

  if (!metaLoaded || selected.value !== name) {
    detailLoading.value = false
    return
  }

  try {
    const a = (await factorsApi.analysis(name, market.value, universe.value, interval.value)) as unknown as AnalysisResult
    if (selected.value !== name) return
    analysis.value = a
    decay.value = (a.decay || []).map(d => ({
      period: d.lag,
      ic_mean: d.ic ?? 0,
      rank_ic_mean: 0,
      n_dates: 0,
    }))
  } catch (e: unknown) {
    if (selected.value === name) {
      detailError.value = (e as any)?.response?.data?.detail || 'Analysis failed'
    }
  } finally {
    detailLoading.value = false
    await nextTick()
    renderDetailCharts()
  }
}

function closeDetail() {
  selected.value = null
  analysis.value = null
  healthRow.value = null
  disposeCharts()
}

async function checkHealth() {
  if (!selected.value) return
  healthChecking.value = true
  try {
    await factorsApi.checkMonitoring(selected.value, market.value, universe.value)
    const [h, hist] = await Promise.all([
      factorsApi.monitoringOverview(market.value, universe.value) as unknown as Promise<{ factors?: HealthOverviewRow[] }>,
      factorsApi.monitoringHistory(selected.value, market.value, universe.value, 20) as unknown as Promise<{ history?: MonitoringHistoryRow[] }>,
    ])
    healthRow.value = h.factors?.find(r => r.factor_name === selected.value) ?? null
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
    icChart.setOption({
      grid: { left: 44, right: 12, top: 16, bottom: 24 },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: series.map(d => d.date), axisLabel: { fontSize: 9, hideOverlap: true } },
      yAxis: { type: 'value', axisLabel: { fontSize: 9 } },
      series: [{
        type: 'bar',
        data: series.map(d => ({ value: +(d.ic * 100).toFixed(3), itemStyle: { color: d.ic >= 0 ? '#059669' : '#dc2626' } })),
        barMaxWidth: 4,
      }],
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

const { start: startPolling, stop: stopPolling } = usePolling(async () => {
  try {
    const p = (await factorsApi.computeProgress()) as unknown as ComputeState
    progress.value = p
    if (p.status !== 'running' && p.status !== 'queued') {
      stopPolling()
      computeBusy.value = false
      await store.refresh()
      if (selected.value) await checkHealth()
    }
  } catch {
    stopPolling()
    computeBusy.value = false
  }
}, 2000)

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
    addToast((e as any)?.response?.data?.detail || 'Failed to start compute', 'error')
  }
}

async function cancelCompute() {
  try {
    await factorsApi.cancelCompute()
    await refreshProgress()
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || 'Nothing to cancel', 'warning')
  }
}

// ── Row actions ─────────────────────────────────────────────────────
const deleteTarget = ref<string | null>(null)

async function toggleStatus(row: Row) {
  try {
    await store.toggleStatus(row.factor)
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || 'Status update failed', 'error')
  }
}

async function changeTier(row: Row, tier: string) {
  try {
    await store.setTier(row.factor, tier)
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || 'Tier update failed', 'error')
  }
}

async function confirmDelete() {
  const name = deleteTarget.value
  deleteTarget.value = null
  if (!name) return
  try {
    await store.remove(name)
    if (selected.value === name) closeDetail()
    addToast(`Deleted ${name}`, 'success')
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || 'Delete failed', 'error')
  }
}

// ── Submission workflow ─────────────────────────────────────────────
async function submitFactor(name: string) {
  try {
    await factorsApi.submit(name)
    addToast(`${name} submitted for review`, 'success')
    await store.refresh()
    if (selected.value === name) await openDetail(name)
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || 'Submit failed', 'error')
  }
}

async function reviewFactor(name: string, decision: 'approve' | 'reject') {
  const notes = window.prompt(decision === 'approve' ? 'Approval notes (optional):' : 'Rejection reason:', '') || ''
  try {
    await factorsApi.review(name, decision, notes)
    addToast(`${name} ${decision === 'approve' ? 'approved' : 'rejected'}`, 'success')
    await store.refresh()
    if (selected.value === name) await openDetail(name)
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || 'Review failed', 'error')
  }
}

function submissionBadge(s?: string) {
  return { draft: 'gray', pending: 'amber', approved: 'green', rejected: 'red' }[s || ''] || 'gray'
}

function submissionEventLabel(t: string): string {
  return ({
    submission_submit: 'submitted for review',
    submission_approve: 'approved',
    submission_reject: 'rejected',
    tier: 'tier changed',
    status: 'status changed',
    expression: 'expression updated',
    metadata: 'metadata updated',
  } as Record<string, string>)[t] || t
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
  await store.refresh()
  await refreshProgress()
  if (progress.value?.status === 'running' || progress.value?.status === 'queued') {
    startPolling()
  }
  window.addEventListener('resize', resizeCharts)
})

onUnmounted(() => {
  window.removeEventListener('resize', resizeCharts)
  disposeCharts()
})
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Factors</h2>
        <span class="sub">{{ store.factors.length }} registered · expressions</span>
      </div>
      <div class="header-actions">
        <MarketPicker
          v-model:market="market"
          v-model:universe="universe"
          v-model:interval="interval"
          compact
          :disabled="computeRunning"
        />
        <button class="btn btn-sm" :disabled="computeBusy" @click="startCompute()">Compute All</button>
        <button class="btn btn-primary btn-sm" @click="openCreate">+ New Factor</button>
      </div>
    </div>

    <!-- Compute progress -->
    <div v-if="progress && (computeRunning || computeBusy)" class="card compute-bar">
      <div class="compute-head">
        <span class="compute-title">Computing — {{ progress.status }}</span>
        <span class="compute-pct">{{ progress.progress }}%</span>
        <button class="btn btn-xs" @click="cancelCompute">Cancel</button>
      </div>
      <div class="ic-bar-bg"><div class="ic-bar" :style="{ width: progress.progress + '%', background: 'var(--primary)' }"></div></div>
      <div v-if="progress.logs?.length" class="compute-log">{{ progress.logs[progress.logs.length - 1].msg }}</div>
      <div v-if="progress.error" class="compute-err">{{ progress.error }}</div>
    </div>

    <!-- ═══ Detail ═══ -->
    <template v-if="selected">
      <div class="card">
        <div class="detail-head">
          <button class="btn btn-sm" @click="closeDetail">← Back to list</button>
          <span class="detail-name">{{ selected }}</span>
          <span class="badge gray">{{ analysis?.category || detailMeta?.category || '—' }}</span>
          <span class="badge" :class="submissionBadge(detailMeta?.submission_status)">
            {{ detailMeta?.submission_status || 'pending' }}
          </span>
          <button v-if="detailMeta?.submission_status === 'draft' || detailMeta?.submission_status === 'rejected'"
                  class="btn btn-sm btn-primary" @click="submitFactor(selected!)">Submit</button>
          <button v-if="detailMeta?.submission_status === 'pending'"
                  class="btn btn-sm btn-primary" @click="reviewFactor(selected!, 'approve')">Approve</button>
          <button v-if="detailMeta?.submission_status === 'pending'"
                  class="btn btn-xs btn-danger" @click="reviewFactor(selected!, 'reject')">Reject</button>
          <button class="btn btn-sm" :disabled="computeBusy" @click="startCompute(selected)">Compute</button>
        </div>
        <div class="expr">{{ analysis?.formula || '—' }}</div>
        <div v-if="detailMeta" class="meta-strip">
          <span><b>author:</b> {{ detailMeta.author || '—' }}</span>
          <span><b>direction:</b> {{ detailMeta.expected_direction || 'higher_is_long' }}</span>
          <span><b>forward:</b> {{ detailMeta.forward_period || 1 }}d</span>
          <span><b>rebalance:</b> {{ detailMeta.rebalance_frequency || 'daily' }}</span>
          <span><b>cost:</b> {{ detailMeta.computation_cost_hint || 'low' }}</span>
          <span><b>license:</b> {{ detailMeta.license || 'internal' }}</span>
          <span v-if="detailMeta.tags?.length"><b>tags:</b> {{ detailMeta.tags.join(', ') }}</span>
        </div>
        <div v-if="detailMeta?.theoretical_basis" class="basis">
          <b>Theoretical basis:</b> {{ detailMeta.theoretical_basis }}
        </div>
        <div v-if="detailMeta?.reference" class="basis">
          <b>Reference:</b> {{ detailMeta.reference }}
        </div>
        <div v-if="detailMeta?.review_notes" class="basis">
          <b>Review notes ({{ detailMeta.reviewer || '—' }}):</b> {{ detailMeta.review_notes }}
        </div>
        <div v-if="changeLog.length" class="basis timeline">
          <b>Submission history</b>
          <ul>
            <li v-for="c in changeLog" :key="c.id" :class="'ev-' + c.change_type">
              <span class="ev-type">{{ submissionEventLabel(c.change_type) }}</span>
              <span class="ev-actor">{{ c.changed_by }}</span>
              <span class="ev-when">{{ c.created_at || '—' }}</span>
              <span v-if="submissionNotes(c)" class="ev-notes">{{ submissionNotes(c) }}</span>
            </li>
          </ul>
        </div>
      </div>

      <div v-if="detailLoading" class="placeholder"><p>Running analysis…</p></div>
      <div v-else-if="detailError" class="placeholder"><p class="neg">{{ detailError }}</p></div>

      <template v-else-if="analysis">
        <div class="grid grid-4">
          <div class="card stat-card"><div class="stat-value" :class="icClass(analysis.ic_stats.ic_mean)">{{ fmtPct(analysis.ic_stats.ic_mean) }}</div><div class="stat-label">IC Mean</div></div>
          <div class="card stat-card"><div class="stat-value">{{ fmtNum(analysis.ic_stats.ic_ir) }}</div><div class="stat-label">ICIR</div></div>
          <div class="card stat-card"><div class="stat-value">{{ fmtPct(analysis.ic_stats.ic_positive_ratio, 1) }}</div><div class="stat-label">Positive Ratio</div></div>
          <div class="card stat-card"><div class="stat-value">{{ fmtNum(analysis.ic_stats.quality_score, 1) }}</div><div class="stat-label">Quality Score</div></div>
        </div>

        <div class="grid grid-2">
          <div class="card">
            <h3>IC over time</h3>
            <div id="factor-ic-chart" class="chart"></div>
          </div>
          <div class="card">
            <h3>IC decay by horizon</h3>
            <div id="factor-decay-chart" class="chart"></div>
          </div>
        </div>

        <div class="grid grid-2">
          <div class="card">
            <h3>Long / short cumulative</h3>
            <div id="factor-ls-chart" class="chart"></div>
          </div>
          <div class="card">
            <h3>Summary</h3>
            <table class="af">
              <tbody>
                <tr><td class="lbl">IC Std</td><td>{{ fmtPct(analysis.ic_stats.ic_std) }}</td></tr>
                <tr><td class="lbl">IC Range</td><td>{{ fmtPct(analysis.ic_stats.ic_min) }} ~ {{ fmtPct(analysis.ic_stats.ic_max) }}</td></tr>
                <tr><td class="lbl">t-stat</td><td>{{ fmtNum(analysis.ic_stats.t_stat) }}</td></tr>
                <tr><td class="lbl">Trading Days</td><td>{{ analysis.stats.total_dates }}</td></tr>
                <tr><td class="lbl">Universe</td><td>{{ analysis.symbol_count }} symbols</td></tr>
                <tr><td class="lbl">LS Sharpe</td><td>{{ fmtNum(analysis.stats.ls_sharpe) }}</td></tr>
                <tr><td class="lbl">Max Drawdown</td><td class="neg">{{ fmtPct(analysis.stats.max_drawdown) }}</td></tr>
              </tbody>
            </table>
          </div>
        </div>

        <div v-if="analysis.group_summary?.length" class="card">
          <h3>Leg performance</h3>
          <table class="af">
            <thead><tr><th>Leg</th><th>Mean</th><th>Annualized</th><th>Sharpe</th></tr></thead>
            <tbody>
              <tr v-for="g in analysis.group_summary" :key="g.group">
                <td>{{ g.group }}</td>
                <td :class="icClass(g.mean_return)">{{ fmtPct(g.mean_return) }}</td>
                <td :class="icClass(g.annualized)">{{ fmtPct(g.annualized) }}</td>
                <td>{{ fmtNum(g.sharpe) }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- ═══ Health ═══ -->
        <div class="card">
          <div class="detail-head">
            <h3>Factor health</h3>
            <button class="btn btn-sm" :disabled="healthChecking" @click="checkHealth">
              {{ healthChecking ? 'Checking…' : 'Check' }}
            </button>
          </div>

          <div v-if="healthLoading" class="placeholder"><p>Loading health…</p></div>

          <template v-else-if="healthRow">
            <div class="grid grid-4" style="margin-bottom:12px">
              <div class="card stat-card">
                <div class="stat-value" :class="healthRow.status === 'healthy' ? 'pos' : healthRow.status === 'critical' ? 'neg' : ''">
                  {{ healthRow.status }}
                </div>
                <div class="stat-label">Status</div>
              </div>
              <div class="card stat-card">
                <div class="stat-value">{{ fmtIC(healthRow.windows['20']?.ic_mean) }}</div>
                <div class="stat-label">IC · 20d</div>
              </div>
              <div class="card stat-card">
                <div class="stat-value">{{ fmtIC(healthRow.windows['60']?.ic_mean) }}</div>
                <div class="stat-label">IC · 60d</div>
              </div>
              <div class="card stat-card">
                <div class="stat-value" :class="(healthRow.drift['60'] ?? 0) >= 0 ? 'pos' : 'neg'">
                  {{ fmtDrift(healthRow.drift['60']) }}
                </div>
                <div class="stat-label">Drift · 60d</div>
              </div>
            </div>

            <div class="grid grid-2" style="margin-bottom:12px">
              <div>
                <div class="sub-label">IC windows · historical IC {{ fmtIC(healthRow.ic_mean) }}</div>
                <table class="af sub-table">
                  <thead><tr><th>Window</th><th class="num">IC Mean</th><th class="num">ICIR</th><th class="num">Pos%</th><th class="num">Drift</th></tr></thead>
                  <tbody>
                    <tr v-for="w in ['20','60','120']" :key="w">
                      <td>{{ w }}d</td>
                      <td class="num">{{ fmtIC(healthRow.windows[w]?.ic_mean) }}</td>
                      <td class="num">{{ fmtIC(healthRow.windows[w]?.icir) }}</td>
                      <td class="num">{{ healthRow.windows[w]?.positive_ratio != null ? (healthRow.windows[w].positive_ratio * 100).toFixed(0) + '%' : '—' }}</td>
                      <td class="num" :class="(healthRow.drift[w] ?? 0) >= 0 ? 'pos' : 'neg'">
                        {{ fmtDrift(healthRow.drift[w]) }}
                        <span v-if="healthRow.sign_flip[w]" class="flip">flip</span>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <div>
                <div class="sub-label">IC trend · daily series ({{ healthIcSeries.length }})</div>
                <div id="factor-health-chart" style="height:160px"></div>
              </div>
            </div>

            <div class="grid grid-2">
              <div>
                <div class="sub-label">Check history ({{ healthHistory.length }})</div>
                <table v-if="healthHistory.length" class="af sub-table">
                  <thead><tr><th>Checked</th><th class="num">Recent IC</th><th class="num">Historical</th><th class="num">Drift</th><th>Status</th><th>Alerts</th></tr></thead>
                  <tbody>
                    <tr v-for="h in healthHistory" :key="h.id">
                      <td class="mono">{{ fmtDate(h.check_date) }}</td>
                      <td class="num">{{ fmtIC(h.recent_ic_mean) }}</td>
                      <td class="num">{{ fmtIC(h.historical_ic_mean) }}</td>
                      <td class="num">{{ fmtDrift(h.ic_drift) }}</td>
                      <td><span class="badge" :class="statusBadge(h.status)">{{ h.status }}</span></td>
                      <td class="alerts-cell">
                        <span v-if="!h.alerts?.length" class="muted">—</span>
                        <span v-for="(a, i) in h.alerts" :key="i" class="alert-chip">{{ a }}</span>
                      </td>
                    </tr>
                  </tbody>
                </table>
                <div v-else class="empty-inline">No checks yet — press <b>Check</b> to record one.</div>
              </div>
              <div>
                <div class="sub-label">Alerts ({{ healthAlerts.length }})</div>
                <div v-if="healthAlerts.length" class="alerts-list">
                  <div v-for="al in healthAlerts" :key="al.id" class="alert-line">
                    <span class="badge" :class="al.severity === 'critical' ? 'red' : 'amber'">{{ al.severity }}</span>
                    <span>{{ al.message || al.alert_type }}</span>
                    <span class="badge" :class="al.acknowledged ? 'gray' : 'amber'">{{ al.acknowledged ? 'acked' : 'open' }}</span>
                  </div>
                </div>
                <div v-else class="empty-inline">No alerts.</div>
              </div>
            </div>
          </template>

          <div v-else class="placeholder"><p>No health data for this universe — compute this factor or push an IC series first.</p></div>
        </div>
      </template>
    </template>

    <!-- ═══ List ═══ -->
    <template v-else>
      <div class="toolbar filter-bar">
        <input
          :value="filters.q"
          @input="filters.q = ($event.target as HTMLInputElement).value; onSearchInput()"
          type="text"
          class="search-input"
          placeholder="Search name / description / tags / basis / author…"
        />
        <div class="filter-group">
          <span class="filter-label">Status</span>
          <button v-for="opt in ['active','inactive']" :key="opt"
            class="chip" :class="{ on: filters.status.includes(opt) }"
            @click="toggleArrayFilter('status', opt)">{{ opt }}</button>
        </div>
        <div class="filter-group">
          <span class="filter-label">Tier</span>
          <button v-for="t in TIERS" :key="t.value"
            class="chip" :class="{ on: filters.tier.includes(t.value) }"
            @click="toggleArrayFilter('tier', t.value)">{{ t.label }}</button>
        </div>
        <div class="filter-group">
          <span class="filter-label">Submission</span>
          <button v-for="opt in ['pending','approved','rejected','draft']" :key="opt"
            class="chip" :class="{ on: filters.submission_status.includes(opt) }"
            @click="toggleArrayFilter('submission_status', opt)">{{ opt }}</button>
        </div>
        <div class="filter-group">
          <span class="filter-label">Cost</span>
          <button v-for="opt in ['low','medium','high']" :key="opt"
            class="chip" :class="{ on: filters.computation_cost_hint.includes(opt) }"
            @click="toggleArrayFilter('computation_cost_hint', opt)">{{ opt }}</button>
        </div>
        <div class="filter-group">
          <span class="filter-label">License</span>
          <button v-for="opt in ['internal','research','third_party']" :key="opt"
            class="chip" :class="{ on: filters.license.includes(opt) }"
            @click="toggleArrayFilter('license', opt)">{{ opt }}</button>
        </div>
        <div v-if="authorOptions.length" class="filter-group">
          <span class="filter-label">Author</span>
          <button v-for="opt in authorOptions" :key="opt"
            class="chip" :class="{ on: filters.author.includes(opt) }"
            @click="toggleArrayFilter('author', opt)">{{ opt }}</button>
        </div>
        <span class="total">{{ store.total }} factors</span>
      </div>

      <div class="card">
        <table class="af">
          <thead>
            <tr>
              <th class="sortable" @click="toggleSort('factor')">Factor</th>
              <th class="sortable" @click="toggleSort('category')">Category</th>
              <th>Expression</th>
              <th class="sortable num" @click="toggleSort('ic_mean')">IC Mean</th>
              <th class="sortable num" @click="toggleSort('ic_ir')">ICIR</th>
              <th class="sortable num" @click="toggleSort('ic_positive_ratio')">Pos Ratio</th>
              <th>Status</th>
              <th>Submission</th>
              <th>Tier</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="store.loading"><td colspan="10" class="empty">Loading…</td></tr>
            <tr v-else-if="!rows.length"><td colspan="10" class="empty">No factors match.</td></tr>
            <tr v-for="row in rows" :key="row.factor" class="row" @click="openDetail(row.factor)">
              <td class="name">{{ row.factor }}</td>
              <td><span class="badge gray">{{ row.category || '—' }}</span></td>
              <td class="expr-cell" :title="row.expression">{{ row.expression || '—' }}</td>
              <td class="num" :class="icClass(row.ic_mean)">{{ fmtPct(row.ic_mean) }}</td>
              <td class="num">{{ fmtNum(row.ic_ir) }}</td>
              <td class="num">{{ fmtPct(row.ic_positive_ratio, 1) }}</td>
              <td><span class="badge" :class="row.status === 'active' ? 'green' : 'gray'">{{ row.status }}</span></td>
              <td><span class="badge" :class="submissionBadge(row.submission_status)" :title="row.author ? `author: ${row.author}` : ''">{{ row.submission_status || 'pending' }}</span></td>
              <td class="tier-cell" @click.stop>
                <select
                  class="tier-select"
                  :class="'tier-' + row.tier"
                  :value="row.tier"
                  @change="changeTier(row, ($event.target as HTMLSelectElement).value)"
                >
                  <option v-for="t in TIERS" :key="t.value" :value="t.value">{{ t.label }}</option>
                </select>
              </td>
              <td class="actions" @click.stop>
                <button class="btn btn-xs" :disabled="computeBusy" @click="startCompute(row.factor)">Compute</button>
                <button class="btn btn-xs" @click="toggleStatus(row)">{{ row.status === 'active' ? 'Disable' : 'Enable' }}</button>
                <button class="btn btn-xs btn-danger" @click="deleteTarget = row.factor">Delete</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="!store.hydrated && store.factors.length" class="hint">Loading IC metrics…</div>
    </template>

    <!-- ═══ Create ═══ -->
    <AfModal v-if="showEditor" title="Register Factor" size="md" @close="showEditor = false">
      <div class="form-grid">
        <label>Name<input v-model="form.factor_name" class="input" placeholder="e.g. close_ma_ratio_20" /></label>
        <label>Category<input v-model="form.category" class="input" placeholder="other" /></label>
        <label class="span-2">Expression<textarea v-model="form.expression" class="input mono" rows="3" placeholder="$close / Mean($close, 20) - 1"></textarea></label>
        <label class="span-2">Description<input v-model="form.description" class="input" placeholder="optional" /></label>
        <label>Direction
          <select v-model="form.expected_direction" class="input">
            <option value="higher_is_long">higher_is_long</option>
            <option value="lower_is_long">lower_is_long</option>
            <option value="neutral">neutral</option>
          </select>
        </label>
        <label>Forward period (d)<input v-model.number="form.forward_period" type="number" min="1" class="input" /></label>
        <label>Rebalance
          <select v-model="form.rebalance_frequency" class="input">
            <option value="daily">daily</option><option value="weekly">weekly</option><option value="monthly">monthly</option>
          </select>
        </label>
        <label>Computation cost
          <select v-model="form.computation_cost_hint" class="input">
            <option value="low">low</option><option value="medium">medium</option><option value="high">high</option>
          </select>
        </label>
        <label class="span-2">Theoretical basis<textarea v-model="form.theoretical_basis" class="input" rows="2" placeholder="why this factor should work"></textarea></label>
        <label class="span-2">Reference<input v-model="form.reference" class="input" placeholder="paper URL / source factor" /></label>
        <label class="span-2">Tags (comma-separated)<input v-model="form.tags" class="input" placeholder="momentum, value" /></label>
        <label>License
          <select v-model="form.license" class="input">
            <option value="internal">internal</option><option value="research">research</option><option value="third_party">third_party</option>
          </select>
        </label>
        <div class="span-2">
          <span class="field-label">Processors</span>
          <div class="proc-list">
            <label v-for="p in PROCESSORS" :key="p" class="proc">
              <input type="checkbox" :value="p" v-model="form.processors" />{{ p }}
            </label>
          </div>
        </div>
      </div>
      <p v-if="formError" class="neg err">{{ formError }}</p>
      <template #footer>
        <button class="btn btn-sm" @click="showEditor = false">Cancel</button>
        <button class="btn btn-primary btn-sm" :disabled="saving" @click="submitForm">{{ saving ? 'Saving…' : 'Register' }}</button>
      </template>
    </AfModal>

    <ConfirmDialog
      :visible="!!deleteTarget"
      title="Delete factor"
      :message="`Soft-delete ${deleteTarget}? It can be restored with undo-delete.`"
      confirmText="Delete"
      danger
      @confirm="confirmDelete"
      @cancel="deleteTarget = null"
    />
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 12px; }
.header-actions { display: flex; gap: 8px; align-items: center; }
.toolbar { display: flex; gap: 8px; margin-bottom: 10px; }
.filter-bar { align-items: center; flex-wrap: wrap; gap: 10px; }
.filter-group { display: inline-flex; align-items: center; gap: 4px; padding: 3px 8px; background: var(--card); border: 1px solid var(--border); border-radius: 6px; }
.filter-label { font-size: 11px; color: var(--muted); margin-right: 2px; }
.chip { padding: 2px 8px; border-radius: 12px; border: 1px solid var(--border); background: transparent; color: var(--muted); font-size: 11px; cursor: pointer; }
.chip:hover { color: var(--text); }
.chip.on { background: var(--accent); color: white; border-color: var(--accent); }
.total { font-size: 11px; color: var(--muted); margin-left: auto; }
.search-input {
  flex: 1; padding: 6px 10px; border: 1px solid var(--border);
  border-radius: 6px; background: var(--card); color: var(--text); font-size: 12px;
}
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
.ev-actor { color: var(--accent); min-width: 100px; }
.ev-when { color: var(--muted); min-width: 140px; }
.ev-notes { color: var(--text2); flex: 1; }
.row { cursor: pointer; }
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
.chart { height: 240px; }
.stat-card { padding: 10px 12px; }
.stat-value { font-size: 20px; font-weight: 700; }
.stat-label { font-size: 11px; color: var(--text2); margin-top: 2px; }
.lbl { color: var(--text2); width: 140px; }
.pos { color: var(--green); }
.neg { color: var(--red); }
.hint { font-size: 11px; color: var(--text2); margin-top: 6px; }
.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.form-grid label { display: flex; flex-direction: column; gap: 4px; font-size: 11px; color: var(--text2); }
.form-grid .span-2 { grid-column: span 2; }
.input {
  padding: 6px 8px; border: 1px solid var(--border); border-radius: 6px;
  background: var(--bg); color: var(--text); font-size: 12px; width: 100%;
}
.input.mono { font-family: var(--mono); }
.field-label { font-size: 11px; color: var(--text2); }
.proc-list { display: flex; flex-wrap: wrap; gap: 8px 14px; margin-top: 6px; }
.proc { display: flex; flex-direction: row; align-items: center; gap: 4px; font-size: 11px; color: var(--text); }
.err { margin-top: 8px; font-size: 12px; }
.placeholder { text-align: center; padding: 32px; color: var(--text2); font-size: 13px; }
.sub-label { font-size: 11px; font-weight: 600; margin-bottom: 6px; color: var(--text2); }
.sub-table { font-size: 10px; }
.mono { font-family: var(--mono); font-size: 10px; }
.flip { color: var(--amber); font-size: 9px; margin-left: 4px; text-transform: uppercase; }
.alerts-cell { max-width: 180px; }
.alert-chip { display: block; font-size: 10px; color: var(--amber); }
.alerts-list { display: flex; flex-direction: column; gap: 4px; }
.alert-line { display: flex; align-items: center; gap: 6px; font-size: 10px; }
.empty-inline { color: var(--text2); font-size: 11px; padding: 8px 0; }
</style>
