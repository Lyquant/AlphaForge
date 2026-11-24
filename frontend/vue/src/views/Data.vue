<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { t } from '../i18n'
import { dataApi } from '../services/data'
import { marketsApi } from '../services/markets'
import type { DataJobRow } from '../services/data'
import { useToast } from '../stores/toast'
import { useResearchStore } from '../stores/research'
import { useRoute, useRouter } from 'vue-router'
import QuoteFeeds from '../components/QuoteFeeds.vue'
import HistoryFeeds from '../components/HistoryFeeds.vue'
import type { MarketSpec } from '../services/markets'
import type { DataDataset, DataRun, DataSource } from '../types'

const { addToast } = useToast()
const research = useResearchStore()
const route = useRoute()
const router = useRouter()
const view = computed(() => {
  const raw = String(route.query.view || '')
  if (!raw || raw === 'overview' || raw === 'sources') return 'overview'
  if (raw === 'catalog') return 'datasets'
  return raw
})

const selectedDataset = computed(() =>
  datasets.value.find(item => item.name === String(route.query.dataset || '')) || null,
)

function openFromRun(name: string) {
  if (!datasets.value.some(item => item.name === name)) return
  void router.push({ path: '/settings/data', query: { view: 'datasets', dataset: name } })
}

function openDataset(name: string) {
  void router.replace({ query: { ...route.query, dataset: name } })
}

function closeDataset() {
  const query = { ...route.query }
  delete query.dataset
  void router.replace({ query })
}

const DATA_TABS = [
  { key: 'overview', label: 'Overview' },
  { key: 'datasets', label: 'Datasets' },
  { key: 'realtime', label: 'Realtime sources' },
  { key: 'history', label: 'Historical sources' },
  { key: 'runs', label: 'Sync runs' },
  { key: 'quality', label: 'Data quality' },
  { key: 'coverage', label: 'Instrument coverage' },
]

async function loadQualityCatalog() {
  if (qualityCatalog.value.length) return
  try {
    const res: any = await marketsApi.catalog()
    qualityCatalog.value = res.markets || []
  } catch {
    qualityCatalog.value = []
  }
}

async function loadQuality() {
  qualityLoading.value = true
  qualityError.value = ''
  try {
    quality.value = await marketsApi.quality(
      qualityMarket.value,
      qualityUniverse.value,
      '1d',
      Number(qualityDays.value) || 60,
    )
  } catch (e: any) {
    qualityError.value = e?.response?.data?.detail || t('Could not load the data quality report')
    quality.value = null
  } finally {
    qualityLoading.value = false
  }
}

function setDataView(key: string) {
  const query: Record<string, any> = { ...route.query, view: key }
  if (key !== 'datasets') delete query.dataset
  void router.replace({ path: '/settings/data', query })
}

function onQualityMarket() {
  const first = qualityUniverses.value[0] || 'all'
  if (!qualityUniverses.value.includes(qualityUniverse.value)) qualityUniverse.value = first
  void loadQuality()
}

const PAGE_TITLES: Record<string, string> = {
  overview: 'Data overview',
  datasets: 'Datasets',
  realtime: 'Realtime sources',
  history: 'Historical sources',
  runs: 'Sync runs',
  quality: 'Data quality',
}
const pageTitle = computed(() => PAGE_TITLES[view.value] || 'Data')

const VIEW_ANCHORS: Record<string, string> = {
  sources: 'data-sources',
  realtime: 'data-realtime',
  history: 'data-history',
  runs: 'data-runs',
}

function applyView() {
  const target = VIEW_ANCHORS[String(route.query.view || '')]
  if (!target) return
  nextTick(() => {
    const scroll = () =>
      document.getElementById(target)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    scroll()
    window.setTimeout(scroll, 300)
  })
}

watch(() => route.query.view, applyView)
watch(view, (value) => {
  if (value === 'coverage') void loadQualityCatalog()
  if (value === 'quality') void loadQualityCatalog().then(loadQuality)
})

function scrollTo(id: string) {
  document.getElementById('data-' + id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

const datasets = ref<DataDataset[]>([])
const sources = ref<DataSource[]>([])
const runs = ref<DataRun[]>([])
const jobs = ref<DataJobRow[]>([])
const health = ref<Record<string, any> | null>(null)
const quality = ref<any>(null)
const qualityLoading = ref(false)
const qualityError = ref('')
const qualityMarket = ref(String(research.market || 'cn_a'))
const qualityUniverse = ref(String(research.universe || 'csi300'))
const qualityDays = ref(60)
const qualityCatalog = ref<any[]>([])
const qualityUniverses = computed(() => {
  const item = qualityCatalog.value.find((m: any) => m.market === qualityMarket.value)
  return item?.universes?.length ? item.universes : ['all']
})
const loading = ref(true)
const loadError = ref('')
const busy = ref(false)
const loaded = ref(false)
let pollTimer: number | undefined
let refreshTimer: number | undefined

const activeJob = computed(() => jobs.value.find((j) => j.status === 'queued' || j.status === 'running'))
const summary = computed(() => health.value?.summary ?? {})

const statusBadge = (status: string) =>
  ({ ready: 'green', pending: 'amber', blocked: 'gray', ok: 'green', failed: 'red',
     running: 'blue', queued: 'blue', cancelled: 'amber', completed: 'green',
     never: 'gray' } as Record<string, string>)[status] || 'gray'

const DATA_STATUS_LABELS: Record<string, string> = {
  ready: 'Ready',
  ok: 'OK',
  pending: 'Pending',
  blocked: 'Blocked',
  running: 'Running',
  completed: 'Completed',
  failed: 'Failed',
  active: 'Active',
  inactive: 'Inactive',
  syncing: 'Syncing',
  queued: 'Queued',
  cancelled: 'Cancelled',
}

function dataLabel(value: string | null | undefined) {
  return value ? t(DATA_STATUS_LABELS[value] || value) : ''
}

function datasetLabel(d: any) {
  if (d.state?.last_status === 'failed') return t('Failed')
  if (!d.rows && d.status === 'ready') return t('No rows')
  return dataLabel(d.status)
}

function datasetTone(d: any) {
  if (d.state?.last_status === 'failed') return 'red'
  if (!d.rows && d.status === 'ready') return 'amber'
  return statusBadge(d.status)
}

const sourceBadge = (source: DataSource) => {
  if (!source.installed) return 'gray'
  if (!source.configured) return 'amber'
  if (source.last_error) return 'red'
  return 'green'
}

const marketBadge = (status: string) =>
  ({ live: 'green', ingestible: 'blue', planned: 'gray' } as Record<string, string>)[status] || 'gray'

const sourceState = (source: DataSource) => {
  if (!source.installed) return 'not installed'
  if (!source.configured) return 'not configured'
  if (source.last_error) return 'error'
  return 'ready'
}

async function loadAll() {
  try {
    loadError.value = ''
    const [ds, src, rn, jb, hl] = await Promise.all([
      dataApi.datasets() as unknown as Promise<{ datasets: DataDataset[] }>,
      dataApi.sources() as unknown as Promise<{ sources: DataSource[] }>,
      dataApi.runs(30) as unknown as Promise<{ runs: DataRun[] }>,
      dataApi.jobs(20) as unknown as Promise<{ jobs: DataJobRow[] }>,
      dataApi.health() as unknown as Promise<Record<string, any>>,
    ])
    datasets.value = ds.datasets || []
    sources.value = src.sources || []
    runs.value = rn.runs || []
    jobs.value = jb.jobs || []
    health.value = hl
  } catch (e: any) {
    loadError.value = e?.response?.data?.detail || t('Failed to load data module status')
  } finally {
    loading.value = false
    loaded.value = true
  }
}

async function pollJobs() {
  try {
    const jb = (await dataApi.jobs(20)) as unknown as { jobs: DataJobRow[] }
    jobs.value = jb.jobs || []
  } catch {
    /* transient: the page keeps the last state */
  }
}

function jobKind(job: DataJobRow) {
  return job.job_type === 'market_sync' ? t('Market history') : t('Dataset sync')
}

function jobProgressText(job: DataJobRow) {
  const key = job.job_type === 'market_sync'
    ? '{done} / {total} symbols · {current}'
    : '{done} / {total} datasets · {current}'
  return t(key, { done: job.computed, total: job.total, current: job.current_factor || '—' })
}

async function triggerSync(datasetsToSync: string[] = []) {
  busy.value = true
  try {
    await dataApi.sync({ datasets: datasetsToSync })
    addToast(t('Sync queued'), 'success')
    await loadAll()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Failed to queue the sync'), 'error')
  } finally {
    busy.value = false
  }
}

async function bootstrap() {
  if (!window.confirm(t('Create the mirror schema tables if they are missing?'))) return
  busy.value = true
  try {
    const res = (await dataApi.bootstrap()) as any
    addToast(t('Mirror schema ready: {n} tables', { n: (res.tables || []).length }), 'success')
    await loadAll()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not create the mirror schema'), 'error')
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  await loadAll()
  applyView()
  if (view.value === 'quality') {
    await loadQualityCatalog()
    await loadQuality()
  }
  if (view.value === 'coverage') await loadQualityCatalog()
  pollTimer = window.setInterval(pollJobs, 4000)
  refreshTimer = window.setInterval(loadAll, 30000)
})

onUnmounted(() => {
  if (pollTimer) window.clearInterval(pollTimer)
  if (refreshTimer) window.clearInterval(refreshTimer)
})
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>{{ t(pageTitle) }}</h2>
        <span class="sub">{{ t('Market and reference data acquisition · A-share mirror plus multi-market bars') }}</span>
      </div>
      <div class="header-actions">
        <details class="more-actions">
          <summary class="btn btn-sm">{{ t('More') }}</summary>
          <div class="more-menu">
            <button class="btn btn-sm" :disabled="busy" @click="bootstrap">{{ t('Bootstrap schema') }}</button>
          </div>
        </details>
        <button v-if="view === 'overview'" class="btn btn-primary btn-sm" :disabled="busy" @click="triggerSync([])">{{ t('Sync A-share datasets') }}</button>
      </div>
    </div>

    <div class="data-nav">
      <button
        v-for="item in DATA_TABS"
        :key="item.key"
        class="btn btn-xs"
        :class="{ 'btn-primary': view === item.key }"
        @click="setDataView(item.key)"
      >
        {{ t(item.label) }}
      </button>
    </div>

    <div v-if="loadError" class="app-error-banner">
      <span>{{ loadError }}</span>
      <button class="btn btn-xs" @click="loadAll">{{ t('Retry') }}</button>
    </div>


    <div v-if="loading" class="placeholder"><p>{{ t('Loading data module status…') }}</p></div>

    <template v-else>
      <template v-if="view === 'overview'">
      <div class="data-stats">
        <div class="card stat-card">
          <div class="stat-value">{{ (summary.adjusted_rows || 0).toLocaleString() }}</div>
          <div class="stat-label">{{ t('A-share adjusted bars') }}</div>
        </div>
        <div class="card stat-card">
          <div class="stat-value">{{ summary.adjusted_max_date || '—' }}</div>
          <div class="stat-label">{{ t('A-share latest trade date') }}</div>
        </div>
        <div class="card stat-card">
          <div class="stat-value">{{ summary.datasets_with_rows || 0 }} / {{ summary.datasets_ready || 0 }}</div>
          <div class="stat-label">{{ t('Mirror datasets with rows') }}</div>
          <div class="stat-note">{{ t('Mirror tables are optional; factors and backtests use the adjusted bar layer.') }}</div>
        </div>
        <div class="card stat-card">
          <div class="stat-value">{{ sources.filter(s => sourceState(s) === 'ready').length }} / {{ sources.length }}</div>
          <div class="stat-label">{{ t('Sources ready') }}</div>
        </div>
      </div>

      <div v-if="activeJob" class="card" style="margin-bottom:12px">
        <div class="detail-head">
          <h3>{{ t('Sync in progress') }}</h3>
          <div class="row-actions">
            <span class="badge gray">{{ jobKind(activeJob) }}</span>
            <span class="badge blue">{{ t(activeJob.status) }}</span>
          </div>
        </div>
        <div class="ic-bar-bg">
          <div class="ic-bar" :style="{ width: activeJob.progress + '%', background: 'var(--primary)' }"></div>
        </div>
        <div class="sub" style="margin-top:6px">
          {{ jobProgressText(activeJob) }}
        </div>
      </div>

      <div class="card" id="data-sources" style="margin-bottom:12px">
        <div class="detail-head">
          <h3>{{ t('Sources') }}</h3>
          <button class="btn btn-xs" @click="$router.push('/settings/data?view=coverage')">{{ t('Market coverage') }}</button>
        </div>
        <div class="table-scroll">
        <table class="af">
          <thead><tr><th>{{ t('Source') }}</th><th>{{ t('State') }}</th><th>{{ t('Provides') }}</th><th>{{ t('Note') }}</th></tr></thead>
          <tbody>
            <tr v-for="s in sources" :key="s.name">
              <td>{{ s.label }}</td>
              <td><span class="badge" :class="sourceBadge(s)">{{ dataLabel(sourceState(s)) }}</span></td>
              <td class="mono">{{ s.capabilities.join(', ') || '—' }}</td>
              <td>{{ s.last_error || s.detail }}</td>
            </tr>
            <tr v-if="!sources.length"><td colspan="4" class="empty">{{ t('No sources reported.') }}</td></tr>
          </tbody>
        </table>
        </div>
      </div>

      <div class="card">
        <div class="detail-head">
          <h3>{{ t('Recent sync runs') }}</h3>
          <button class="btn btn-xs" @click="$router.push('/settings/data?view=runs')">{{ t('View all') }}</button>
        </div>
        <div class="table-scroll">
        <table class="af">
          <thead><tr><th>{{ t('Dataset') }}</th><th>{{ t('Status') }}</th><th class="num">{{ t('Rows') }}</th><th>{{ t('Started') }}</th></tr></thead>
          <tbody>
            <tr v-for="r in runs.slice(0, 5)" :key="r.id">
              <td><button class="link-btn" @click="openFromRun(r.dataset)">{{ r.dataset }}</button></td>
              <td><span class="badge" :class="statusBadge(r.status)">{{ dataLabel(r.status) }}</span></td>
              <td class="num">{{ r.rows_loaded.toLocaleString() }}</td>
              <td class="mono">{{ r.started_at ? r.started_at.slice(0, 19) : '—' }}</td>
            </tr>
            <tr v-if="!runs.length"><td colspan="4" class="empty">{{ t('No sync has run yet.') }}</td></tr>
          </tbody>
        </table>
        </div>
      </div>

      </template>

      <div v-if="view === 'datasets' && selectedDataset" class="card" style="margin-bottom:12px">
        <div class="detail-head">
          <div>
            <button class="btn btn-xs" @click="closeDataset">← {{ t('Back to datasets') }}</button>
            <h3 style="margin-top:6px">{{ selectedDataset.name }}</h3>
            <span class="sub">{{ selectedDataset.description }}</span>
          </div>
          <div class="row-actions">
            <span class="badge" :class="datasetTone(selectedDataset)">{{ datasetLabel(selectedDataset) }}</span>
            <button v-if="selectedDataset.status === 'ready'" class="btn btn-sm" :disabled="busy" @click="triggerSync([selectedDataset.name])">{{ t('Sync this dataset') }}</button>
          </div>
        </div>
        <div class="detail-grid">
          <div><div class="stat-label">{{ t('TuShare API') }}</div><div class="mono">{{ selectedDataset.tushare_api || '—' }}</div></div>
          <div><div class="stat-label">{{ t('Rows') }}</div><div>{{ selectedDataset.rows.toLocaleString() }}</div></div>
          <div><div class="stat-label">{{ t('Coverage') }}</div><div>{{ selectedDataset.min_date || '—' }} → {{ selectedDataset.max_date || '—' }}</div></div>
          <div><div class="stat-label">{{ t('Primary key') }}</div><div class="mono">{{ (selectedDataset as any).primary_key || '—' }}</div></div>
        </div>
        <div class="form-title">{{ t('Last sync') }}</div>
        <div class="dataset-run">
          <span>{{ selectedDataset.state.last_run_at || t('Never synced') }}</span>
          <span v-if="selectedDataset.state.last_status" class="badge" :class="selectedDataset.state.last_status === 'failed' ? 'red' : 'green'">{{ dataLabel(selectedDataset.state.last_status) }}</span>
        </div>
        <div v-if="selectedDataset.state.last_error" class="err">{{ selectedDataset.state.last_error }}</div>
        <div v-if="selectedDataset.state.watermark" class="form-title">{{ t('Watermark') }}</div>
        <pre v-if="selectedDataset.state.watermark" class="contract mono">{{ JSON.stringify(selectedDataset.state.watermark, null, 2) }}</pre>
      </div>

      <div v-if="view === 'datasets'" class="card" id="data-datasets" style="margin-bottom:12px">
        <div class="detail-head">
          <div>
            <h3>{{ t('Datasets') }}</h3>
            <span class="sub">{{ t('Mirror tables and the adjusted daily_bar layer') }}</span>
          </div>
          <button class="btn btn-primary btn-sm" :disabled="busy" @click="triggerSync([])">{{ t('Sync A-share datasets') }}</button>
        </div>
        <div class="table-scroll">
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Dataset') }}</th><th class="col-optional">{{ t('TuShare API') }}</th><th>{{ t('Status') }}</th>
              <th class="num">{{ t('Rows') }}</th><th class="col-optional">{{ t('Coverage') }}</th><th>{{ t('Last sync') }}</th><th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in datasets" :key="d.name" class="row-click" @click="openDataset(d.name)">
              <td>
                <div>{{ d.name }}</div>
                <div class="sub-label">{{ d.description }}</div>
              </td>
              <td class="mono col-optional">{{ d.tushare_api || '—' }}</td>
              <td><span class="badge" :class="datasetTone(d)">{{ datasetLabel(d) }}</span></td>
              <td class="num">{{ d.rows.toLocaleString() }}</td>
              <td class="col-optional">{{ d.min_date || '—' }} → {{ d.max_date || '—' }}</td>
              <td>
                <div>{{ d.state.last_run_at ? d.state.last_run_at.slice(0, 19) : '—' }}</div>
                <div class="sub-label" :class="d.state.last_status === 'failed' ? 'neg' : ''">
                  {{ d.state.last_status ? dataLabel(d.state.last_status) : '' }}{{ d.state.last_error ? ' — ' + d.state.last_error : '' }}
                </div>
              </td>
              <td @click.stop>
                <button
                  v-if="d.status === 'ready'"
                  class="btn btn-xs"
                  :disabled="busy"
                  @click="triggerSync([d.name])"
                >{{ t('Sync') }}</button>
                <span v-else class="badge gray">{{ dataLabel(d.status) }}</span>
              </td>
            </tr>
            <tr v-if="!datasets.length"><td colspan="7" class="empty">{{ t('No datasets reported.') }}</td></tr>
          </tbody>
        </table>
        </div>
      </div>

      <div v-if="view === 'realtime'" class="card realtime-card" id="data-realtime" style="margin-bottom:12px">
        <QuoteFeeds />
      </div>

      <div v-if="view === 'history'" class="card realtime-card" id="data-history" style="margin-bottom:12px">
        <HistoryFeeds />
      </div>

      <div v-if="view === 'runs'" class="card" id="data-runs">
        <h3>{{ t('Recent runs') }}</h3>
        <div class="table-scroll">
        <table class="af">
          <thead>
            <tr><th>{{ t('Dataset') }}</th><th>{{ t('Source') }}</th><th>{{ t('Mode') }}</th><th>{{ t('Status') }}</th><th class="num">{{ t('Rows') }}</th><th>{{ t('Started') }}</th><th>{{ t('Error') }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in runs" :key="r.id">
              <td><router-link :to="{ path: '/settings/data', query: { view: 'datasets', dataset: r.dataset } }">{{ r.dataset }}</router-link></td>
              <td>{{ r.source }}</td>
              <td>{{ r.mode }}</td>
              <td><span class="badge" :class="statusBadge(r.status)">{{ dataLabel(r.status) }}</span></td>
              <td class="num">{{ r.rows_loaded.toLocaleString() }}</td>
              <td>{{ r.started_at ? r.started_at.slice(0, 19) : '—' }}</td>
              <td class="neg">{{ r.error || '—' }}</td>
            </tr>
            <tr v-if="!runs.length">
              <td colspan="7" class="empty">{{ t('No sync has run yet.') }}</td>
            </tr>
          </tbody>
        </table>
        </div>
      </div>

      <div v-if="view === 'coverage'" class="card" id="data-coverage">
        <div class="detail-head">
          <div>
            <h3>{{ t('Instrument coverage') }}</h3>
            <span class="sub">
              {{ t('Tradable symbols and stored bars per market') }}
            </span>
          </div>
        </div>
        <div class="table-scroll">
          <table class="af">
            <thead>
              <tr>
                <th>{{ t('Market') }}</th><th>{{ t('Status') }}</th>
                <th class="col-optional">{{ t('Source') }}</th>
                <th class="num">{{ t('Instruments') }}</th><th>{{ t('Coverage') }}</th>
                <th class="col-optional">{{ t('Rules') }}</th>
                <th class="col-optional">{{ t('Universes') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="m in qualityCatalog" :key="m.market">
                <td>
                  <div>{{ t(m.label) }}</div>
                  <div class="sub-label mono">{{ m.market }} · {{ m.currency }} · {{ m.timezone }}</div>
                </td>
                <td>
                  <span
                    class="badge"
                    :class="m.status === 'live' ? 'green' : m.status === 'ingestible' ? 'amber' : 'gray'"
                  >{{ t(m.status) }}</span>
                </td>
                <td class="mono col-optional">{{ m.data_source }}</td>
                <td class="num">{{ m.instruments || '—' }}</td>
                <td>
                  <div v-for="c in m.coverage" :key="c.interval" class="sub-label">
                    <span class="mono">{{ c.interval }}</span> · {{ t('{n} symbols', { n: c.symbols }) }} ·
                    {{ t('{n} rows', { n: c.rows.toLocaleString() }) }} · {{ c.first_date || '—' }} →
                    {{ c.last_date || '—' }}
                  </div>
                  <span v-if="!m.coverage.length" class="sub-label">{{ t('no bars stored') }}</span>
                </td>
                <td class="sub-label col-optional">
                  {{ t('Lot') }} {{ m.lot_size }} · {{ m.t_plus_one ? 'T+1' : 'T+0' }} ·
                  {{ m.price_limits ? t('price limits') : t('no price limits') }} ·
                  {{ m.bars_per_year }}/{{ t('year') }}
                </td>
                <td class="sub-label col-optional">{{ m.universes.join(', ') }}</td>
              </tr>
              <tr v-if="!qualityCatalog.length">
                <td colspan="7" class="empty">{{ t('Market catalog unavailable.') }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="view === 'quality'" class="card" id="data-quality">
        <div class="detail-head">
          <div>
            <h3>{{ t('Data quality') }}</h3>
            <span class="sub">{{ t('Coverage and integrity of the panel used by factors and backtests') }}</span>
          </div>
          <div class="row-actions">
            <select v-model="qualityMarket" class="select-sm" @change="onQualityMarket">
              <option v-for="m in qualityCatalog" :key="m.market" :value="m.market">{{ m.label }}</option>
            </select>
            <select v-model="qualityUniverse" class="select-sm" @change="loadQuality">
              <option v-for="u in qualityUniverses" :key="u" :value="u">{{ u }}</option>
            </select>
            <span class="sub">{{ t('Window (calendar days)') }}</span>
            <input v-model.number="qualityDays" class="param-input" type="number" min="10" max="250" style="max-width:80px" :title="t('Window (calendar days)')" />
            <button class="btn btn-sm" :disabled="qualityLoading" @click="loadQuality">{{ t('Refresh') }}</button>
          </div>
        </div>
        <div v-if="qualityError" class="form-warning">{{ qualityError }}</div>
        <div v-else-if="qualityLoading && !quality" class="placeholder"><p>{{ t('Loading…') }}</p></div>
        <template v-else-if="quality">
          <div class="data-stats" style="margin-top:10px">
            <div class="card stat-card"><div class="stat-value">{{ (quality.summary.coverage_ratio * 100).toFixed(1) }}%</div><div class="stat-label">{{ t('Coverage ratio') }}</div></div>
            <div class="card stat-card"><div class="stat-value">{{ quality.summary.covered_symbols }} / {{ quality.symbols }}</div><div class="stat-label">{{ t('Covered symbols') }}</div></div>
            <div class="card stat-card"><div class="stat-value">{{ quality.summary.stale_symbols }}</div><div class="stat-label">{{ t('Stale symbols') }}</div></div>
            <div class="card stat-card"><div class="stat-value">{{ quality.summary.zero_volume_days }}</div><div class="stat-label">{{ t('Zero-volume days') }}</div></div>
          </div>
          <div class="sub" style="margin-bottom:8px">
            {{ quality.summary.first_date }} → {{ quality.summary.last_date }} ·
            {{ quality.trading_days }} {{ t('trading days') }} · {{ t('bad factors') }} {{ quality.summary.bad_factor_days }}
          </div>
          <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Symbol') }}</th><th class="num">{{ t('Coverage') }}</th><th class="num">{{ t('Bars') }}</th><th class="num">{{ t('Missing') }}</th><th>{{ t('Last bar') }}</th><th class="num">{{ t('Zero volume') }}</th></tr></thead>
              <tbody>
                <tr v-for="row in quality.rows" :key="row.symbol">
                  <td class="mono">{{ row.symbol }}</td>
                  <td class="num" :class="row.coverage >= 0.8 ? 'pos' : 'neg'">{{ (row.coverage * 100).toFixed(1) }}%</td>
                  <td class="num">{{ row.bars }}</td>
                  <td class="num">{{ row.missing }}</td>
                  <td class="mono">{{ row.last_date || '—' }}</td>
                  <td class="num">{{ row.zero_volume_days }}</td>
                </tr>
                <tr v-if="!quality.rows.length"><td colspan="6" class="empty">{{ t('No bars in this window.') }}</td></tr>
              </tbody>
            </table>
          </div>
        </template>
      </div>

      <div v-if="view === 'runs'" class="card" style="margin-top:12px">
        <h3>{{ t('Recent sync jobs') }}</h3>
        <div class="table-scroll">
        <table class="af">
          <thead>
            <tr><th>{{ t('Kind') }}</th><th>{{ t('Status') }}</th><th class="num">{{ t('Progress') }}</th><th>{{ t('Current') }}</th><th>{{ t('Started') }}</th><th>{{ t('Error') }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="job in jobs" :key="job.id">
              <td><router-link :to="{ path: '/tasks', query: { job: job.id } }">{{ jobKind(job) }}</router-link></td>
              <td><span class="badge" :class="statusBadge(job.status)">{{ t(job.status) }}</span></td>
              <td class="num">{{ job.computed }} / {{ job.total }}</td>
              <td class="mono">{{ job.current_factor || '—' }}</td>
              <td>{{ job.started_at ? job.started_at.slice(0, 19) : '—' }}</td>
              <td class="neg">{{ job.error || '—' }}</td>
            </tr>
            <tr v-if="!jobs.length">
              <td colspan="6" class="empty">{{ t('No sync job has run yet.') }}</td>
            </tr>
          </tbody>
        </table>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.sub-label { font-size: 10px; color: var(--text2); opacity: 0.75; }
.neg { color: var(--red); }
.realtime-card :deep(.quote-feeds), .realtime-card :deep(.history-feeds) { margin-top: 0; border-top: none; padding-top: 0; }
.data-nav { display: flex; gap: 6px; flex-wrap: wrap; position: sticky; top: 0; z-index: 20; padding: 6px 0 8px; background: var(--bg); }
.data-nav .chip { font-size: 11px; }
.page-header { flex-wrap: wrap; gap: 8px 12px; align-items: flex-start; }
.header-actions { display: flex; flex-wrap: wrap; gap: 6px; justify-content: flex-end; }
@media (max-width: 720px) {
  .header-actions { width: 100%; justify-content: flex-start; }
}
.data-stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 12px; }
@media (max-width: 900px) { .data-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.more-actions { position: relative; }
.more-actions summary { list-style: none; cursor: pointer; }
.more-actions summary::-webkit-details-marker { display: none; }
.more-menu { position: absolute; right: 0; top: 100%; z-index: 20; margin-top: 4px; padding: 6px; background: var(--card); border: 1px solid var(--border); border-radius: 6px; box-shadow: var(--shadow); }
.link-btn { border: none; background: transparent; color: var(--primary); padding: 0; cursor: pointer; font: inherit; }
</style>
