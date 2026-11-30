<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { t } from '../../i18n'

const props = defineProps<{
  runs: any[]
  batches: any[]
  jobs: any[]
  strategyId: string
  /** A run to reveal (the assistant links to what it just produced). */
  focusRun?: string
  /** The run the comparison canvas is showing. */
  selectedRunId?: string
}>()

const emit = defineEmits<{
  sweep: []
  cancelJob: [job: any]
  selectRun: [runId: string]
  compare: [runIds: string[]]
  deploy: [runId: string]
}>()

type Mode = 'runs' | 'sweeps'
const mode = ref<Mode>('runs')
const versionFilter = ref<number | null>(null)
const statusFilter = ref('')
const batchFilter = ref('')
const query = ref('')
const sortKey = ref('finished_at')
const sortDir = ref<'asc' | 'desc'>('desc')
const selected = ref<string[]>([])
const highlighted = ref('')
let highlightTimer: number | undefined

const MAX_COMPARE = 4

const deployableRun = computed(
  () => props.runs.find(run => run.run_id === props.selectedRunId && run.status === 'completed') || null,
)

async function revealRun(runId: string) {
  if (!runId) return
  mode.value = 'runs'
  versionFilter.value = null
  batchFilter.value = ''
  statusFilter.value = ''
  query.value = ''
  highlighted.value = runId
  await nextTick()
  const row = document.querySelector(`[data-run-id="${runId}"]`)
  row?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  if (highlightTimer) window.clearTimeout(highlightTimer)
  highlightTimer = window.setTimeout(() => {
    highlighted.value = ''
  }, 4000)
}

watch(
  () => [props.focusRun, props.runs.length] as const,
  () => {
    if (props.focusRun) void revealRun(props.focusRun)
  },
  { immediate: true },
)

/** Research is many versions × many runs: the list stays flat but version-aware. */
const versions = computed(() => {
  const seen = new Set<number>()
  for (const run of props.runs) {
    const version = Number(run.source_version || 0)
    if (version > 0) seen.add(version)
  }
  return [...seen].sort((a, b) => b - a)
})

const versionSummary = computed(() => {
  const table = new Map<number, { runs: number; best: number | null }>()
  for (const run of props.runs) {
    const version = Number(run.source_version || 0)
    const entry = table.get(version) || { runs: 0, best: null }
    entry.runs += 1
    const value = run.metrics?.total_return
    if (typeof value === 'number' && (entry.best === null || value > entry.best)) entry.best = value
    table.set(version, entry)
  }
  return table
})

const filtered = computed(() => {
  const text = query.value.trim().toLowerCase()
  return props.runs.filter((run) => {
    if (versionFilter.value !== null && Number(run.source_version || 0) !== versionFilter.value) return false
    if (statusFilter.value && run.status !== statusFilter.value) return false
    if (batchFilter.value && run.batch_id !== batchFilter.value) return false
    if (!text) return true
    const haystack = `${run.name || ''} ${run.run_id} ${run.batch_id || ''} ${gridOf(run)}`.toLowerCase()
    return haystack.includes(text)
  })
})

function sortValue(run: any) {
  const key = sortKey.value
  if (key === 'version') return Number(run.source_version || 0)
  if (key === 'finished_at') return String(run.finished_at || run.created_at || '')
  return typeof run.metrics?.[key] === 'number' ? Number(run.metrics[key]) : null
}

const visibleRuns = computed(() => {
  const rows = [...filtered.value]
  const sign = sortDir.value === 'asc' ? 1 : -1
  return rows.sort((a, b) => {
    const left = sortValue(a)
    const right = sortValue(b)
    if (left === null) return 1
    if (right === null) return -1
    if (left < right) return -1 * sign
    if (left > right) return 1 * sign
    return 0
  })
})

const COLUMNS: Array<{ key: string; label: string; num?: boolean; sortable?: boolean; kind?: 'pct' | 'num' | 'int' }> = [
  { key: 'version', label: 'Version', num: true, sortable: true },
  { key: 'name', label: 'Name' },
  { key: 'params', label: 'Parameters' },
  { key: 'period', label: 'Period' },
  { key: 'total_return', label: 'Return', num: true, sortable: true, kind: 'pct' },
  { key: 'cagr', label: 'CAGR', num: true, sortable: true, kind: 'pct' },
  { key: 'sharpe', label: 'Sharpe', num: true, sortable: true, kind: 'num' },
  { key: 'sortino', label: 'Sortino', num: true, sortable: true, kind: 'num' },
  { key: 'max_drawdown', label: 'Max DD', num: true, sortable: true, kind: 'pct' },
  { key: 'calmar', label: 'Calmar', num: true, sortable: true, kind: 'num' },
  { key: 'trade_count', label: 'trade_count', num: true, sortable: true, kind: 'int' },
  { key: 'win_rate', label: 'win_rate', num: true, sortable: true, kind: 'pct' },
  { key: 'finished_at', label: 'Finished', sortable: true },
]

function toggleSort(key: string) {
  const column = COLUMNS.find(item => item.key === key)
  if (!column?.sortable) return
  if (sortKey.value === key) sortDir.value = sortDir.value === 'asc' ? 'desc' : 'asc'
  else {
    sortKey.value = key
    sortDir.value = 'desc'
  }
}

function sortMark(key: string) {
  if (sortKey.value !== key) return ''
  return sortDir.value === 'asc' ? '▲' : '▼'
}

const sortable = (key: string) => !!COLUMNS.find(item => item.key === key)?.sortable

function fmtPct(value: number | null | undefined) {
  return value === undefined || value === null ? '—' : `${(value * 100).toFixed(2)}%`
}

function fmtNum(value: number | null | undefined, digits = 2) {
  return typeof value === 'number' ? value.toFixed(digits) : '—'
}

function fmtInt(value: number | null | undefined) {
  return typeof value === 'number' ? String(Math.round(value)) : '—'
}

function cellValue(run: any, column: (typeof COLUMNS)[number]) {
  if (column.key === 'params') return gridOf(run)
  if (column.key === 'period') return period(run)
  if (column.key === 'finished_at') return when(run.finished_at || run.created_at)
  const value = run.metrics?.[column.key]
  if (column.kind === 'pct') return fmtPct(value)
  if (column.kind === 'int') return fmtInt(value)
  return fmtNum(value)
}

function period(run: any) {
  const start = String(run.start_date || '').slice(0, 10)
  const end = String(run.end_date || '').slice(0, 10)
  return start && end ? `${start} → ${end}` : '—'
}

function gridLabel(grid: Record<string, unknown> | null | undefined) {
  if (!grid) return '—'
  return Object.entries(grid)
    .map(([key, value]) => `${key.replace(/^params\./, '')}=${Array.isArray(value) ? value.join('/') : String(value)}`)
    .join(' · ')
}

function gridOf(run: any) {
  const params = run.params || {}
  const keys = Object.keys(params).filter(key => !['batch_id', 'grid'].includes(key))
  if (!keys.length) return '—'
  return keys.map(key => `${key.replace(/^params\./, '')}=${params[key]}`).join(' · ')
}

function when(value: string | null | undefined) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value).slice(0, 16).replace('T', ' ')
  return date.toLocaleString(undefined, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

const summary = computed(() => {
  const completed = props.runs.filter(run => run.status === 'completed')
  const failed = props.runs.filter(run => run.status === 'failed')
  const best = completed
    .filter(run => typeof run.metrics?.sharpe === 'number')
    .sort((a, b) => Number(b.metrics.sharpe) - Number(a.metrics.sharpe))[0]
  const returns = completed
    .map(run => run.metrics?.total_return)
    .filter((value): value is number => typeof value === 'number')
    .sort((a, b) => a - b)
  const median = returns.length ? returns[Math.floor((returns.length - 1) / 2)] : null
  const times = props.runs
    .map(run => run.finished_at || run.created_at)
    .filter(Boolean)
    .map(value => new Date(value).getTime())
    .filter(value => Number.isFinite(value))
  const last = times.length ? Math.max(...times) : null
  return {
    total: props.runs.length,
    completed: completed.length,
    failed: failed.length,
    best,
    median,
    last: last === null ? null : when(new Date(last).toISOString()),
  }
})

const sweepRows = computed(() =>
  [...props.batches]
    .sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')))
    .map((batch) => {
      const runs = props.runs.filter(run => run.batch_id === batch.batch_id && run.status === 'completed')
      const scored = runs
        .filter(run => typeof run.metrics?.sharpe === 'number')
        .sort((a, b) => Number(b.metrics.sharpe) - Number(a.metrics.sharpe))
      return {
        ...batch,
        best: scored[0] || null,
        done: Number(batch.completed || 0),
        failed: Number(batch.failed || 0),
      }
    }),
)

function openBatch(batchId: string) {
  batchFilter.value = batchId
  versionFilter.value = null
  statusFilter.value = ''
  mode.value = 'runs'
}

const batchLabel = computed(() => {
  const batch = props.batches.find(item => item.batch_id === batchFilter.value)
  return batch ? batch.label || batch.batch_id : batchFilter.value
})

function toggleSelected(runId: string) {
  const index = selected.value.indexOf(runId)
  if (index >= 0) selected.value.splice(index, 1)
  else if (selected.value.length < MAX_COMPARE) selected.value.push(runId)
}

function compareSelected() {
  if (selected.value.length < 1) return
  emit('compare', [...selected.value])
}

function selectVisible(event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  selected.value = checked
    ? visibleRuns.value.filter(run => run.status === 'completed').slice(0, MAX_COMPARE).map(run => run.run_id)
    : []
}

const allVisibleSelected = computed(() => {
  const completed = visibleRuns.value.filter(run => run.status === 'completed')
  return completed.length > 0 && completed.every(run => selected.value.includes(run.run_id))
})
</script>

<template>
  <div class="bt-page">
    <div v-if="jobs.length" class="bt-jobs">
      <div class="bt-jobs-head sub">{{ t('Running backtests') }}</div>
      <div v-for="job in jobs" :key="job.id" class="bt-job">
        <span class="badge blue">{{ t(job.status) }}</span>
        <div class="bt-job-bar"><div :style="{ width: `${job.progress || 0}%` }"></div></div>
        <span class="bt-job-meta mono">{{ job.progress || 0 }}%</span>
        <button class="btn btn-xs" @click="emit('cancelJob', job)">{{ t('Cancel') }}</button>
      </div>
    </div>

    <div class="bt-stats">
      <div class="bt-stat">
        <span class="bt-k">{{ t('Runs') }}</span>
        <span class="bt-v">{{ summary.total }}</span>
      </div>
      <div class="bt-stat">
        <span class="bt-k">{{ t('Completed') }}</span>
        <span class="bt-v">{{ summary.completed }}</span>
      </div>
      <div class="bt-stat">
        <span class="bt-k">{{ t('Failed') }}</span>
        <span class="bt-v" :class="{ neg: summary.failed > 0 }">{{ summary.failed }}</span>
      </div>
      <div class="bt-stat">
        <span class="bt-k">{{ t('Best Sharpe') }}</span>
        <span class="bt-v">
          {{ summary.best ? fmtNum(summary.best.metrics?.sharpe) : '—' }}
          <span v-if="summary.best" class="bt-sub" :title="summary.best.name || summary.best.run_id">
            v{{ summary.best.source_version }} · {{ summary.best.name || summary.best.run_id }}
          </span>
        </span>
      </div>
      <div class="bt-stat">
        <span class="bt-k">{{ t('Median return') }}</span>
        <span class="bt-v">{{ fmtPct(summary.median) }}</span>
      </div>
      <div class="bt-stat">
        <span class="bt-k">{{ t('Last run') }}</span>
        <span class="bt-v">{{ summary.last || '—' }}</span>
      </div>
    </div>

    <div class="bt-toolbar">
      <div class="bt-modes">
        <button class="bt-mode" :class="{ active: mode === 'runs' }" @click="mode = 'runs'">
          {{ t('Runs') }} <span class="bt-count">{{ filtered.length }}</span>
        </button>
        <button class="bt-mode" :class="{ active: mode === 'sweeps' }" @click="mode = 'sweeps'">
          {{ t('Sweeps') }} <span class="bt-count">{{ sweepRows.length }}</span>
        </button>
      </div>

      <template v-if="mode === 'runs'">
        <select v-if="versions.length > 1" v-model="versionFilter" class="select-sm" :aria-label="t('Version')">
          <option :value="null">{{ t('All versions') }}</option>
          <option v-for="version in versions" :key="version" :value="version">
            v{{ version }} · {{ versionSummary.get(version)?.runs || 0 }}
          </option>
        </select>
        <select v-model="statusFilter" class="select-sm" :aria-label="t('Status')">
          <option value="">{{ t('All statuses') }}</option>
          <option value="completed">{{ t('completed') }}</option>
          <option value="failed">{{ t('failed') }}</option>
          <option value="running">{{ t('running') }}</option>
        </select>
        <button v-if="batchFilter" class="bt-chip" @click="batchFilter = ''">
          {{ batchLabel }} <span class="bt-chip-x">×</span>
        </button>
        <input v-model="query" class="param-input bt-search" :placeholder="t('Search runs')" />
      </template>

      <div class="bt-actions">
        <span v-if="selected.length" class="bt-selected sub">
          {{ t('{n} selected', { n: selected.length }) }}
        </span>
        <button class="btn btn-xs" :disabled="!selected.length" @click="selected = []">
          {{ t('Clear') }}
        </button>
        <button class="btn btn-xs btn-primary" :disabled="!selected.length" @click="compareSelected">
          {{ t('Compare in overview') }}
        </button>
        <button
          class="btn btn-xs"
          :disabled="!deployableRun"
          :title="deployableRun ? t('Deploy this run to paper without editing the strategy') : t('Select a completed run')"
          @click="deployableRun && emit('deploy', deployableRun.run_id)"
        >
          {{ t('Deploy to paper') }}
        </button>
        <button class="btn btn-xs" @click="emit('sweep')">{{ t('Parameter sweep') }}</button>
        <router-link class="btn btn-xs" :to="{ path: '/strategies/results', query: { strategy: strategyId } }">
          {{ t('All runs') }}
        </router-link>
      </div>
    </div>

    <div v-if="mode === 'runs'" class="bt-scroll">
      <table class="af bt-table">
        <thead>
          <tr>
            <th class="bt-check">
              <input
                type="checkbox"
                :checked="allVisibleSelected"
                :aria-label="t('Select all')"
                @change="selectVisible"
              />
            </th>
            <th
              v-for="column in COLUMNS"
              :key="column.key"
              :class="{ num: column.num, sortable: column.sortable }"
              @click="column.sortable && toggleSort(column.key)"
            >{{ t(column.label) }} {{ sortMark(column.key) }}</th>
            <th>{{ t('Status') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="run in visibleRuns"
            :key="run.run_id"
            :data-run-id="run.run_id"
            :class="{
              'focus-run': run.run_id === highlighted,
              'selected-run': run.run_id === selectedRunId,
              picked: selected.includes(run.run_id),
              selectable: run.status === 'completed',
              failed: run.status === 'failed',
            }"
            :title="run.status === 'failed' ? run.error || t('failed') : run.name"
            @click="run.status === 'completed' && emit('selectRun', run.run_id)"
          >
            <td class="bt-check" @click.stop>
              <input
                type="checkbox"
                :disabled="run.status !== 'completed'"
                :checked="selected.includes(run.run_id)"
                @change="toggleSelected(run.run_id)"
              />
            </td>
            <td>
              <span class="badge gray">v{{ run.source_version || '?' }}</span>
              <span v-if="run.origin === 'agent'" class="badge purple" :title="t('Agent')">AI</span>
            </td>
            <td class="bt-name" :title="run.name">{{ run.name || run.run_id }}</td>
            <td class="mono bt-params" :title="gridOf(run)">{{ gridOf(run) }}</td>
            <td class="mono bt-period">{{ period(run) }}</td>
            <td class="num" :class="(run.metrics?.total_return ?? 0) >= 0 ? 'pos' : 'neg'">{{ fmtPct(run.metrics?.total_return) }}</td>
            <td class="num">{{ fmtPct(run.metrics?.cagr) }}</td>
            <td class="num">{{ fmtNum(run.metrics?.sharpe) }}</td>
            <td class="num">{{ fmtNum(run.metrics?.sortino) }}</td>
            <td class="num neg">{{ fmtPct(run.metrics?.max_drawdown) }}</td>
            <td class="num">{{ fmtNum(run.metrics?.calmar) }}</td>
            <td class="num">{{ fmtInt(run.metrics?.trade_count) }}</td>
            <td class="num">{{ fmtPct(run.metrics?.win_rate) }}</td>
            <td class="mono">{{ when(run.finished_at || run.created_at) }}</td>
            <td>
              <span
                class="badge"
                :class="run.status === 'completed' ? 'green' : run.status === 'failed' ? 'red' : 'amber'"
              >{{ t(run.status) }}</span>
            </td>
          </tr>
          <tr v-if="!visibleRuns.length">
            <td :colspan="COLUMNS.length + 2" class="empty">
              {{ query || statusFilter || versionFilter !== null || batchFilter ? t('No runs match these filters.') : t('No backtests for this source yet.') }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-else class="bt-scroll">
      <table class="af bt-table">
        <thead>
          <tr>
            <th>{{ t('Batch') }}</th>
            <th>{{ t('Grid') }}</th>
            <th class="num">{{ t('Runs') }}</th>
            <th class="num">{{ t('Best Sharpe') }}</th>
            <th>{{ t('Created') }}</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="batch in sweepRows" :key="batch.batch_id" class="selectable" @click="openBatch(batch.batch_id)">
            <td class="mono">{{ batch.label || batch.batch_id }}</td>
            <td class="mono bt-params" :title="gridLabel(batch.params?.grid)">{{ gridLabel(batch.params?.grid) }}</td>
            <td class="num">
              {{ batch.done }} / {{ batch.total }}
              <span v-if="batch.failed" class="badge red bt-failed">{{ batch.failed }}</span>
            </td>
            <td class="num">
              <template v-if="batch.best">
                {{ fmtNum(batch.best.metrics?.sharpe) }}
                <span class="bt-sub">{{ gridOf(batch.best) }}</span>
              </template>
              <span v-else>—</span>
            </td>
            <td class="mono">{{ when(batch.created_at) }}</td>
            <td class="bt-open">{{ t('Open') }} ›</td>
          </tr>
          <tr v-if="!sweepRows.length">
            <td colspan="6" class="empty">{{ t('No parameter sweeps for this strategy yet.') }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.bt-page {
  display: flex;
  flex-direction: column;
  gap: 10px;
  flex: 1;
  min-height: 0;
  min-width: 0;
}
.bt-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 28px;
  padding-bottom: 10px;
  border-bottom: 1px dashed var(--border);
}
.bt-stat { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.bt-k {
  font-size: 9px;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  color: var(--text2);
}
.bt-v {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 16px;
  font-weight: 600;
  color: var(--text);
  white-space: nowrap;
}
.bt-v.neg { color: var(--red); }
.bt-sub {
  font-size: 10px;
  font-weight: 400;
  color: var(--text2);
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.bt-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.bt-modes { display: inline-flex; gap: 2px; }
.bt-mode {
  padding: 4px 9px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text2);
  font-size: 11.5px;
  cursor: pointer;
}
.bt-mode:hover { color: var(--text); background: var(--hover); }
.bt-mode.active { background: var(--hover); color: var(--text); font-weight: 600; }
.bt-count { margin-left: 3px; font-size: 10px; color: var(--text2); }
.bt-search { max-width: 180px; height: 26px; font-size: 11px; }
.bt-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 24px;
  padding: 0 8px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--card);
  color: var(--text);
  font-size: 10.5px;
  cursor: pointer;
}
.bt-chip-x { color: var(--text2); }
.bt-actions { display: flex; align-items: center; gap: 6px; margin-left: auto; }
.bt-selected { font-size: 10.5px; }
.bt-scroll { flex: 1; min-height: 0; overflow: auto; }
.bt-table { font-size: 11px; }
.bt-table th { position: sticky; top: 0; z-index: 2; background: var(--card); }
.bt-table th.sortable { cursor: pointer; user-select: none; white-space: nowrap; }
.bt-table th.sortable:hover { color: var(--text); }
.bt-table th, .bt-table td { padding: 5px 7px; white-space: nowrap; }
.bt-check { width: 24px; padding-left: 0 !important; }
.bt-check input { cursor: pointer; }
.bt-table tbody tr.selectable { cursor: pointer; }
.bt-table tbody tr.picked > td { background: color-mix(in srgb, var(--primary) 6%, transparent); }
.bt-table tbody tr.selected-run > td { background: color-mix(in srgb, var(--primary) 10%, transparent); }
.bt-table tbody tr.focus-run > td { background: color-mix(in srgb, var(--primary) 16%, transparent); }
.bt-table tbody tr.failed .bt-name { color: var(--text2); }
.bt-name { max-width: 240px; overflow: hidden; text-overflow: ellipsis; }
.bt-params { max-width: 240px; overflow: hidden; text-overflow: ellipsis; color: var(--text2); }
.bt-period { color: var(--text2); }
.bt-failed { margin-left: 4px; }
.bt-open { color: var(--text2); text-align: right; }
.bt-jobs { padding: 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--hover); }
.bt-jobs-head { margin-bottom: 5px; }
.bt-job { display: flex; align-items: center; gap: 8px; padding: 3px 0; }
.bt-job-bar { flex: 1; height: 5px; border-radius: 3px; background: var(--border); overflow: hidden; }
.bt-job-bar > div { height: 100%; background: var(--primary); transition: width 0.3s; }
.bt-job-meta { font-size: 10px; color: var(--text2); min-width: 38px; text-align: right; }
</style>
