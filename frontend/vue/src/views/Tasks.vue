<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AsyncState from '../components/AsyncState.vue'
import TablePager from '../components/TablePager.vue'
import { jobsApi, type BatchRow, type JobRow } from '../services/jobs'
import { onRealtime } from '../composables/useRealtime'
import { useJobsStore } from '../stores/jobs'
import { useToast } from '../stores/toast'
import { t } from '../i18n'
import { statusTone } from '../utils/status'

const route = useRoute()
const router = useRouter()
const jobs = useJobsStore()
const toast = useToast()

const tab = ref('')
const typeFilter = ref('')
const searchQuery = ref('')
const fromDate = ref('')
const toDate = ref('')
const rows = ref<JobRow[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 25
const loading = ref(false)
const error = ref('')
const expanded = ref('')
const logs = ref<Record<string, JobRow['logs']>>({})
const batches = ref<BatchRow[]>([])
const selectedBatchId = computed(() => String(route.query.batch || ''))
const batchDetail = ref<any>(null)
const batchJobs = ref<any[]>([])
const batchDetailLoading = ref(false)
const batchTotal = ref(0)
const batchPage = ref(1)
const batchPageSize = 10
const view = computed(() => (String(route.query.view || '') === 'batches' ? 'batches' : 'tasks'))
const jobDetail = ref<JobRow | null>(null)
const jobDetailLoading = ref(false)
const jobDetailError = ref('')

async function loadJobDetail(id: string) {
  if (!id) {
    jobDetail.value = null
    return
  }
  jobDetailLoading.value = true
  try {
    const res: any = await jobsApi.get(id)
    jobDetail.value = res as JobRow
    document.title = `${jobDetail.value?.name || jobDetail.value?.id || 'Task'} · AlphaForge`
    jobDetailError.value = ''
  } catch (e: any) {
    jobDetail.value = null
    jobDetailError.value = e?.response?.data?.detail || e?.message || t('Could not load the job')
  } finally {
    jobDetailLoading.value = false
  }
}

function openJob(id: string) {
  void router.push({ query: { ...route.query, job: id } })
}

function closeJob() {
  document.title = `${t('All tasks')} · AlphaForge`
  const query: Record<string, any> = { ...route.query }
  delete query.job
  void router.replace({ query })
}

watch(() => route.query.job, id => { void loadJobDetail(String(id || '')) })
let timer: number | undefined
let unsubscribeJobs: (() => void) | null = null
let searchTimer: number | undefined

const tabs = [
  { key: 'active', label: 'Active' },
  { key: 'queued', label: 'Queued' },
  { key: 'running', label: 'Running' },
  { key: 'completed', label: 'Completed' },
  { key: 'failed', label: 'Failed' },
  { key: 'cancelled', label: 'Cancelled' },
  { key: '', label: 'All' },
]

const typeOptions = computed(() => {
  const names = new Set(Object.keys(jobs.summary?.by_type || {}))
  for (const row of rows.value) names.add(row.job_type)
  return Array.from(names).sort()
})

const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))

async function load(reset = false) {
  if (reset) page.value = 1
  loading.value = true
  try {
    const res: any = await jobsApi.list({
      status: tab.value,
      job_type: typeFilter.value,
      q: searchQuery.value,
      from_date: fromDate.value,
      to_date: toDate.value,
      limit: pageSize,
      offset: (page.value - 1) * pageSize,
    })
    rows.value = res.jobs
    total.value = res.total
    error.value = ''
  } catch (e: any) {
    error.value = e?.response?.data?.detail || e?.message || t('Could not load jobs')
  } finally {
    loading.value = false
  }
}

async function loadBatches() {
  try {
    const res: any = await jobsApi.batches(batchPageSize, (batchPage.value - 1) * batchPageSize)
    batches.value = res.batches
    batchTotal.value = res.total
  } catch {
    /* optional panel */
  }
}

async function refreshAll() {
  jobs.refreshNow()
  await load()
  await loadBatches()
  if (jobDetail.value?.id) await loadJobDetail(jobDetail.value.id)
}

// The queue pushes a job event on every transition; the page refreshes on those
// instead of polling. Progress-only repeats are coalesced into one request.
let pendingTerminal = false
function scheduleRefresh(terminal: boolean) {
  pendingTerminal = pendingTerminal || terminal
  if (timer) window.clearTimeout(timer)
  timer = window.setTimeout(async () => {
    timer = undefined
    const reloadBatches = pendingTerminal
    pendingTerminal = false
    await load()
    if (jobDetail.value?.id) await loadJobDetail(jobDetail.value.id)
    if (reloadBatches) await loadBatches()
  }, 400)
}

function selectTab(key: string) {
  tab.value = key
  void load(true)
}

function onSearch() {
  if (searchTimer) window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => void load(true), 250)
}

function clearFilters() {
  searchQuery.value = ''
  typeFilter.value = ''
  fromDate.value = ''
  toDate.value = ''
  void load(true)
}

function changePage(next: number) {
  page.value = Math.min(pageCount.value, Math.max(1, next))
  void load()
}

async function toggleLogs(job: JobRow) {
  if (expanded.value === job.id) {
    expanded.value = ''
    return
  }
  expanded.value = job.id
  try {
    const res: any = await jobsApi.logs(job.id)
    logs.value = { ...logs.value, [job.id]: res.logs }
  } catch {
    logs.value = { ...logs.value, [job.id]: [] }
  }
}

async function cancelJob(job: JobRow) {
  if (!window.confirm(t('Cancel job "{name}"?', { name: job.name || job.id }))) return
  try {
    await jobs.cancel(job.id)
    toast.addToast(t('Cancellation requested'), 'info')
    await load()
  } catch (e: any) {
    toast.addToast(e?.response?.data?.detail || t('Could not cancel the job'), 'error')
  }
}

async function retryJob(job: JobRow) {
  try {
    await jobs.retry(job.id)
    toast.addToast(t('Job requeued'), 'success')
    await load()
  } catch (e: any) {
    toast.addToast(e?.response?.data?.detail || t('Could not retry the job'), 'error')
  }
}

async function loadBatchDetail(id: string) {
  if (!id) {
    batchDetail.value = null
    batchJobs.value = []
    return
  }
  batchDetailLoading.value = true
  try {
    const [info, jobsRes] = await Promise.all([
      jobsApi.batch(id),
      jobsApi.list({ parent_id: id, limit: 200 }),
    ])
    batchDetail.value = info
    batchJobs.value = (jobsRes as any).jobs || []
  } catch {
    batchDetail.value = null
    batchJobs.value = []
  } finally {
    batchDetailLoading.value = false
  }
}

function openBatch(id: string) {
  void router.push({ query: { ...route.query, view: 'batches', batch: id } })
  void loadBatchDetail(id)
}

function closeBatch() {
  const query = { ...route.query }
  delete query.batch
  batchDetail.value = null
  batchJobs.value = []
  void router.replace({ query })
}

async function cancelBatch(batch: BatchRow) {
  if (!window.confirm(t('Cancel batch {id} with {n} jobs?', { id: batch.batch_id, n: batch.total ?? 0 }))) return
  try {
    await jobsApi.cancelBatch(batch.batch_id)
    toast.addToast(t('Batch cancellation requested'), 'info')
    await loadBatches()
  } catch (e: any) {
    toast.addToast(e?.response?.data?.detail || t('Could not cancel the batch'), 'error')
  }
}

function statusClass(status: string) {
  return statusTone(status, 'job')
}

function typeLabel(type: string) {
  const keys: Record<string, string> = {
    backtest: 'Backtest',
    sync: 'Data sync',
    market_sync: 'History sync',
    trading_tick: 'Paper tick',
    trading_step: 'Paper step',
    trading_match: 'Order match',
    plan_execute: 'Plan execution',
    indicator_alerts: 'Indicator alerts',
    strategy_preview: 'Strategy preview',
    single: 'Single factor compute',
    all: 'All-factor compute',
  }
  return t(keys[type] || type || 'Job')
}

function when(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value).slice(0, 19).replace('T', ' ') : date.toLocaleString()
}

function ago(value?: string | null) {
  if (!value) return '—'
  const seconds = Math.max(0, (Date.now() - new Date(value).getTime()) / 1000)
  if (seconds < 60) return `${Math.round(seconds)}s`
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`
  return `${Math.round(seconds / 3600)}h`
}

function duration(row: JobRow) {
  if (row.duration_seconds != null) {
    const seconds = Number(row.duration_seconds)
    if (!Number.isFinite(seconds)) return '—'
    if (seconds < 1) return `${seconds.toFixed(1)}s`
    if (seconds < 60) return `${Math.round(seconds)}s`
    if (seconds < 3600) return `${Math.round(seconds / 60)}m`
    return `${(seconds / 3600).toFixed(1)}h`
  }
  if (row.started_at) return ago(row.started_at)
  return '—'
}

function shortWorker(value?: string) {
  if (!value) return '—'
  const parts = value.split('-')
  return parts.length > 3 ? parts.slice(-2).join('-') : value
}

function changeBatchPage(page: number) {
  batchPage.value = page
  void loadBatches()
}

watch(selectedBatchId, (id) => { if (id) void loadBatchDetail(id) })
watch(view, value => {
  if (value === 'batches') void loadBatches()
  else void load()
})

onMounted(async () => {
  jobs.start()
  const focus = String(route.query.job || '')
  if (focus) {
    tab.value = ''
    page.value = 1
  }
  await Promise.all([load(), loadBatches()])
  if (selectedBatchId.value) await loadBatchDetail(selectedBatchId.value)
  if (focus) await loadJobDetail(focus)
  unsubscribeJobs = onRealtime('job', event => {
    const terminal =
      event.status === 'completed' || event.status === 'failed' || event.status === 'cancelled'
    scheduleRefresh(terminal)
  })
})

onUnmounted(() => {
  unsubscribeJobs?.()
  unsubscribeJobs = null
  if (timer) window.clearTimeout(timer)
})
</script>

<template>
  <section class="page">
    <div class="page-toolbar">
      <div v-if="jobDetail" class="toolbar-title">
        {{ jobDetail.name || jobDetail.target || jobDetail.id }}
        <span class="sub">{{ jobDetail.id }} · {{ typeLabel(jobDetail.job_type) }}</span>
      </div>
      <div class="header-actions">
        <template v-if="jobDetail">
          <button class="btn btn-xs" @click="closeJob">← {{ t('Back to tasks') }}</button>
          <button v-if="jobDetail.status === 'queued' || jobDetail.status === 'running'" class="btn btn-xs btn-danger" @click="cancelJob(jobDetail)">{{ t('Cancel') }}</button>
          <button v-else-if="jobDetail.status === 'failed' || jobDetail.status === 'cancelled'" class="btn btn-xs" @click="retryJob(jobDetail)">{{ t('Retry') }}</button>
        </template>
        <button class="btn btn-xs" @click="refreshAll">
          {{ t('Refresh') }}
        </button>
      </div>
    </div>

    <div v-if="jobDetail" class="card job-detail">
      <div class="stat-row job-stats">
        <div class="stat-card"><div class="stat-label">{{ t('Status') }}</div><div class="stat-value">{{ t(jobDetail.status) }}</div></div>
        <div class="stat-card"><div class="stat-label">{{ t('Progress') }}</div><div class="stat-value">{{ jobDetail.progress }}%</div></div>
        <div class="stat-card"><div class="stat-label">{{ t('Worker') }}</div><div class="stat-value mono">{{ shortWorker(jobDetail.worker_id) }}</div></div>
        <div class="stat-card"><div class="stat-label">{{ t('Age') }}</div><div class="stat-value">{{ ago(jobDetail.created_at) }}</div></div>
      </div>
      <div class="progress-line" style="margin-bottom:10px">
        <div class="job-bar"><span :style="{ width: `${jobDetail.progress}%` }"></span></div>
        <span class="pct">{{ jobDetail.progress }}%</span>
      </div>
      <div v-if="jobDetail.error" class="job-error"><span class="badge red">{{ t('Error') }}</span> {{ jobDetail.error }}</div>
      <div class="detail-grid">
        <div><div class="stat-label">{{ t('Target') }}</div><div>{{ jobDetail.target || '—' }}</div></div>
        <div><div class="stat-label">{{ t('Created') }}</div><div class="mono">{{ when(jobDetail.created_at) }}</div></div>
        <div><div class="stat-label">{{ t('Started') }}</div><div class="mono">{{ when(jobDetail.started_at) }}</div></div>
        <div><div class="stat-label">{{ t('Completed') }}</div><div class="mono">{{ when(jobDetail.completed_at) }}</div></div>
      </div>
      <div class="form-title">{{ t('Parameters') }}</div>
      <pre class="contract mono">{{ JSON.stringify(jobDetail.params || {}, null, 2) }}</pre>
      <div v-if="jobDetail.result && Object.keys(jobDetail.result).length" class="form-title">{{ t('Result') }}</div>
      <pre v-if="jobDetail.result && Object.keys(jobDetail.result).length" class="contract mono">{{ JSON.stringify(jobDetail.result, null, 2) }}</pre>
      <div class="form-title">{{ t('Logs') }}</div>
      <div class="job-logs">
        <div v-if="!(jobDetail.logs || []).length" class="sub">{{ t('No log lines yet.') }}</div>
        <div v-for="(line, index) in jobDetail.logs || []" :key="index" class="log-line">
          <span class="log-ts">{{ when(line.ts) }}</span>
          <span class="log-level" :class="line.level">{{ line.level }}</span>
          <span>{{ line.message }}</span>
        </div>
      </div>
    </div>
    <div v-if="jobDetailLoading" class="placeholder"><p>{{ t('Loading…') }}</p></div>
    <div v-if="jobDetailError" class="app-error-banner"><span>{{ jobDetailError }}</span></div>

    <template v-if="!jobDetail && view === 'tasks'">
    <div class="stat-row job-stats">
      <div class="stat-card">
        <div class="stat-label">{{ t('Running') }}</div>
        <div class="stat-value">{{ jobs.summary?.counts?.running || 0 }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">{{ t('Queued') }}</div>
        <div class="stat-value">{{ jobs.summary?.counts?.queued || 0 }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">{{ t('Failed (24h)') }}</div>
        <div class="stat-value">{{ jobs.summary?.counts?.failed_today || 0 }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">{{ t('Workers') }}</div>
        <div class="stat-value">{{ jobs.workerCount }}</div>
        <div class="stat-note">
          {{ jobs.summary?.oldest_queued_seconds || 0 ? t('Oldest queued {s}s', { s: Math.round(jobs.summary?.oldest_queued_seconds || 0) }) : t('Queue is clear') }}
        </div>
      </div>
    </div>

    <div class="card">
      <div class="toolbar filter-bar">
        <input
          v-model="searchQuery"
          class="search-input"
          :placeholder="t('Search name, target or job id')"
          @input="onSearch"
        />
        <label class="filter">
          <span>{{ t('Status') }}</span>
          <select :value="tab" @change="selectTab(($event.target as HTMLSelectElement).value)">
            <option v-for="item in tabs" :key="item.key" :value="item.key">{{ t(item.label) }}</option>
          </select>
        </label>
        <label class="filter">
          <span>{{ t('Type') }}</span>
          <select v-model="typeFilter" @change="load(true)">
            <option value="">{{ t('All types') }}</option>
            <option v-for="name in typeOptions" :key="name" :value="name">
              {{ typeLabel(name) }}
            </option>
          </select>
        </label>
        <label class="filter">
          <span>{{ t('From date') }}</span>
          <input v-model="fromDate" class="param-input" type="date" @change="load(true)" />
        </label>
        <label class="filter">
          <span>{{ t('To date') }}</span>
          <input v-model="toDate" class="param-input" type="date" @change="load(true)" />
        </label>
        <button class="btn btn-xs" @click="clearFilters">{{ t('Clear filters') }}</button>
      </div>

      <AsyncState :loading="loading && !rows.length" :error="error" :empty="!loading && !rows.length" @retry="load()">
        <div class="table-scroll">
          <table class="af job-table">
            <colgroup>
              <col style="width:84px" />
              <col style="width:220px" />
              <col style="width:180px" />
              <col style="width:140px" />
              <col style="width:84px" />
              <col style="width:70px" />
              <col style="width:70px" />
              <col style="width:112px" />
            </colgroup>
            <thead>
              <tr>
                <th>{{ t('Status') }}</th>
                <th>{{ t('Target') }}</th>
                <th>{{ t('Progress') }}</th>
                <th>{{ t('Type') }}</th>
                <th class="col-optional">{{ t('Worker') }}</th>
                <th class="col-optional">{{ t('Age') }}</th>
                <th class="col-optional">{{ t('Took') }}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              <template v-for="row in rows" :key="row.id">
                <tr :class="{ expanded: expanded === row.id }">
                  <td><span class="badge" :class="statusClass(row.status)">{{ t(row.status) }}</span></td>
                  <td class="target" :title="`${row.name || row.target || row.id}${row.run_id ? ` · ${row.run_id}` : ''}`">
                    {{ row.name || row.target || row.id }}
                  </td>
                  <td>
                    <div class="progress-line">
                      <div class="job-bar"><span :style="{ width: `${row.progress}%` }"></span></div>
                      <span class="pct">{{ row.progress }}%</span>
                    </div>
                    <div class="current">{{ row.current || row.error || '—' }}</div>
                  </td>
                  <td class="type-cell" :title="typeLabel(row.job_type)">
                    {{ typeLabel(row.job_type) }}
                    <span v-if="row.parent_id" class="badge gray" :title="row.parent_id">{{ t('batch') }}</span>
                  </td>
                  <td class="mono worker col-optional" :title="row.worker_id">{{ shortWorker(row.worker_id) }}</td>
                  <td class="col-optional">{{ ago(row.created_at) }}</td>
                  <td class="col-optional">{{ duration(row) }}</td>
                  <td class="row-actions job-actions" @click.stop>
                    <button class="btn btn-xs" @click="openJob(row.id)">{{ t('Open') }}</button>
                    <details class="row-menu">
                      <summary class="btn btn-xs" :title="t('Actions')">⋯</summary>
                      <div class="row-menu-pop">
                        <button class="btn btn-xs" @click="toggleLogs(row)">{{ t('Logs') }}</button>
                        <button
                          v-if="row.status === 'queued' || row.status === 'running'"
                          class="btn btn-xs btn-danger"
                          @click="cancelJob(row)"
                        >{{ t('Cancel') }}</button>
                        <button
                          v-else-if="row.status === 'failed' || row.status === 'cancelled'"
                          class="btn btn-xs"
                          @click="retryJob(row)"
                        >{{ t('Retry') }}</button>
                      </div>
                    </details>
                  </td>
                </tr>
                <tr v-if="expanded === row.id" class="log-row">
                  <td colspan="8">
                    <div class="job-logs">
                      <div v-if="!(logs[row.id] || []).length" class="sub">{{ t('No log lines yet.') }}</div>
                      <div v-for="(line, index) in logs[row.id] || []" :key="index" class="log-line">
                        <span class="log-ts">{{ when(line.ts) }}</span>
                        <span class="log-level" :class="line.level">{{ line.level }}</span>
                        <span>{{ line.message }}</span>
                      </div>
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </AsyncState>

      <div class="pager">
        <span class="sub">{{ t('Showing {from}-{to} of {total}', { from: total ? (page - 1) * pageSize + 1 : 0, to: Math.min(total, page * pageSize), total }) }}</span>
        <div class="pager-actions">
          <button class="btn btn-xs" :disabled="page <= 1" @click="changePage(1)">{{ t('First') }}</button>
          <button class="btn btn-xs" :disabled="page <= 1" @click="changePage(page - 1)">{{ t('Previous') }}</button>
          <span class="pager-count">{{ page }} / {{ pageCount }}</span>
          <button class="btn btn-xs" :disabled="page >= pageCount" @click="changePage(page + 1)">{{ t('Next') }}</button>
          <button class="btn btn-xs" :disabled="page >= pageCount" @click="changePage(pageCount)">{{ t('Last') }}</button>
        </div>
      </div>
    </div>

    </template>

    <div v-if="!jobDetail && view === 'batches' && selectedBatchId" class="card" style="margin-bottom:12px">
      <div class="detail-head">
        <div>
          <button class="btn btn-sm" @click="closeBatch">← {{ t('Back to batches') }}</button>
          <h3 style="margin-top:6px">{{ batchDetail?.label || selectedBatchId }}</h3>
          <span class="sub mono">{{ selectedBatchId }} · {{ batchDetail?.job_type || '—' }}</span>
        </div>
        <div class="row-actions">
          <span class="badge blue">{{ batchDetail?.done ?? 0 }} / {{ batchDetail?.total ?? 0 }}</span>
          <button v-if="batchDetail?.running || batchDetail?.queued" class="btn btn-xs danger" @click="cancelBatch(batchDetail)">{{ t('Cancel batch') }}</button>
        </div>
      </div>
      <div v-if="batchDetail?.params && Object.keys(batchDetail.params).length" class="batch-params">
        <span class="sub">{{ t('Parameters') }}</span>
        <pre class="mono">{{ JSON.stringify(batchDetail.params, null, 2) }}</pre>
      </div>
      <div v-if="batchDetailLoading" class="placeholder"><p>{{ t('Loading…') }}</p></div>
      <div v-else class="table-scroll">
        <table class="af">
          <thead><tr><th>{{ t('Job') }}</th><th>{{ t('Type') }}</th><th>{{ t('Status') }}</th><th class="num">{{ t('Progress') }}</th><th></th></tr></thead>
          <tbody>
            <tr v-for="job in batchJobs" :key="job.id">
              <td class="mono">{{ job.id }}</td>
              <td>{{ typeLabel(job.job_type) }}</td>
              <td><span class="badge" :class="job.status === 'completed' ? 'green' : job.status === 'failed' ? 'red' : job.status === 'running' ? 'amber' : 'gray'">{{ t(job.status) }}</span></td>
              <td class="num">{{ job.progress ?? 0 }}%</td>
              <td><button class="btn btn-xs" @click="openJob(job.id)">{{ t('Open') }}</button></td>
            </tr>
            <tr v-if="!batchJobs.length"><td colspan="5" class="empty">{{ t('No jobs in this batch.') }}</td></tr>
          </tbody>
        </table>
      </div>
    </div>

    <div v-if="!jobDetail && view === 'batches' && !selectedBatchId" class="card">
      <div class="card-head">
        <h2>{{ t('Recent batches') }}</h2>
        <span class="sub">{{ batchTotal }} {{ t('total') }}</span>
      </div>
      <div v-for="batch in batches" :key="batch.batch_id" class="batch-row">
        <div>
          <strong>{{ batch.label || batch.batch_id }}</strong>
          <div class="sub mono">{{ batch.batch_id }}</div>
        </div>
        <div class="batch-progress">
          <div class="job-bar"><span :style="{ width: `${batch.total ? (100 * batch.done) / batch.total : 0}%` }"></span></div>
          <span class="sub">{{ batch.done }} / {{ batch.total }}</span>
        </div>
        <div class="batch-counts">
          <span class="count done">{{ t('done') }} {{ batch.completed }}</span>
          <span class="count failed">{{ t('failed') }} {{ batch.failed }}</span>
          <span class="count cancelled">{{ t('cancelled') }} {{ batch.cancelled }}</span>
          <span class="count running">{{ t('running') }} {{ batch.running }}</span>
          <span class="count queued">{{ t('queued') }} {{ batch.queued }}</span>
        </div>
        <div class="batch-actions">
          <button class="btn btn-xs" @click="openBatch(batch.batch_id)">{{ t('Details') }}</button>
          <router-link
            v-if="batch.job_type === 'backtest'"
            class="btn btn-xs"
            :to="{ path: '/strategies/results', query: { view: 'runs', batch: batch.batch_id } }"
          >{{ t('View runs') }}</router-link>
          <button
            v-if="batch.running || batch.queued"
            class="btn btn-xs btn-danger"
            @click="cancelBatch(batch)"
          >
            {{ t('Cancel batch') }}
          </button>
        </div>
      </div>
      <div v-if="!batches.length" class="sub">{{ t('No batches yet.') }}</div>
      <TablePager
        :total="batchTotal"
        :page="batchPage"
        :page-size="batchPageSize"
        :page-sizes="[10, 25, 50]"
        @update:page="changeBatchPage"
      />
    </div>
  </section>
</template>

<style scoped>
/* Four fixed columns so the worker card does not wrap onto a row of its own. */
.job-stats { margin-bottom: 14px; display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
@media (max-width: 900px) { .job-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.job-table { width: 100%; min-width: 980px; table-layout: fixed; }
.job-table th, .job-table td { vertical-align: middle; }
.job-table th:last-child, .job-table td:last-child {
  position: sticky;
  right: 0;
  width: 112px;
  background: var(--card);
  z-index: 1;
  box-shadow: -6px 0 8px -8px rgba(15, 23, 42, 0.25);
}
.job-table tr.expanded td:last-child { background: var(--hover); }
.job-table .worker { max-width: 110px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.job-table .target,
.job-table .type-cell {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.job-table tr.expanded { background: var(--hover); }
.progress-line { display: flex; align-items: center; gap: 8px; }
.job-bar {
  flex: 1;
  height: 6px;
  border-radius: 999px;
  background: var(--border);
  overflow: hidden;
}
.job-bar span { display: block; height: 100%; background: var(--primary); transition: width 0.25s ease; }
.pct { font-variant-numeric: tabular-nums; color: var(--text2); font-size: 11px; }
.current { color: var(--text2); font-size: 11px; margin-top: 3px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mono { font-family: var(--mono, monospace); font-size: 11px; color: var(--text2); }
.row-actions { display: flex; gap: 4px; justify-content: flex-end; align-items: center; }
.row-menu { position: relative; display: inline-block; }
.row-menu summary { list-style: none; cursor: pointer; }
.row-menu summary::-webkit-details-marker { display: none; }
.row-menu-pop { position: absolute; right: 0; top: 100%; z-index: 30; display: flex; flex-direction: column; gap: 2px; padding: 4px; background: var(--card); border: 1px solid var(--border); border-radius: 6px; box-shadow: var(--shadow); }
.ghost.danger { color: var(--red); }
.log-row td { background: var(--hover); }
.job-logs { max-height: 220px; overflow: auto; font-family: var(--mono, monospace); font-size: 11px; }
.log-line { display: flex; gap: 8px; padding: 2px 0; }
.log-ts { color: var(--text2); }
.log-level { width: 52px; text-transform: uppercase; color: var(--text2); }
.log-level.error { color: var(--red); }
.log-level.warning { color: var(--amber); }
.pager { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 10px; flex-wrap: wrap; }
.pager-actions { display: flex; align-items: center; gap: 4px; }
.pager-count { font-size: 12px; color: var(--text2); padding: 0 4px; }
.batch-row {
  display: grid;
  grid-template-columns: minmax(150px, 1fr) 150px 150px 76px;
  align-items: center;
  gap: 12px;
  padding: 8px 0;
  border-top: 1px solid var(--border);
}
.batch-row strong { font-size: 12px; font-weight: 600; }
.batch-row .sub { font-size: 10px; }
.batch-actions { display: flex; flex-direction: column; gap: 3px; align-items: stretch; }
.batch-row:first-of-type { border-top: 0; }
.batch-progress { display: flex; align-items: center; gap: 8px; }
.batch-counts { display: flex; flex-wrap: wrap; gap: 1px 6px; font-size: 10px; }
.count.done { color: var(--green); }
.count.failed { color: var(--red); }
.count.cancelled { color: var(--text2); }
.count.running { color: var(--primary); }
.count.queued { color: var(--amber); }
.card-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
.card-head h2 { margin: 0; font-size: 14px; }
.stat-note { font-size: 11px; color: var(--text2); }
.job-detail { padding: 14px 16px; }
.detail-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px 14px; margin: 12px 0; font-size: 12px; }
.form-title { font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text2); margin: 14px 0 6px; }
.contract { max-height: 260px; overflow: auto; background: var(--hover); border-radius: 6px; padding: 8px 10px; font-size: 11px; }
.job-error { display: flex; gap: 6px; align-items: center; margin-bottom: 8px; padding: 8px 10px; border-radius: 6px; background: #fef2f2; color: var(--red); font-size: 12px; }
@media (max-width: 860px) {
  .batch-row { grid-template-columns: 1fr; }
}
</style>
