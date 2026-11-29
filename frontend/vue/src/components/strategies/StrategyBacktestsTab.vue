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

const emit = defineEmits<{ sweep: []; cancelJob: [job: any]; selectRun: [runId: string] }>()

const mode = ref<'runs' | 'sweeps'>('runs')
const versionFilter = ref<number | null>(null)
const highlighted = ref('')
let highlightTimer: number | undefined

async function revealRun(runId: string) {
  if (!runId) return
  mode.value = 'runs'
  versionFilter.value = null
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

const visibleRuns = computed(() =>
  versionFilter.value === null
    ? props.runs
    : props.runs.filter((run) => Number(run.source_version || 0) === versionFilter.value),
)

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

function fmtPct(value: number | null | undefined) {
  return value === undefined || value === null ? '—' : `${(value * 100).toFixed(2)}%`
}

function gridLabel(grid: Record<string, unknown> | null | undefined) {
  if (!grid) return '—'
  return Object.entries(grid)
    .map(([key, value]) => `${key}=${Array.isArray(value) ? value.join('/') : String(value)}`)
    .join(' · ')
}

function when(value: string | null | undefined) {
  return value ? String(value).slice(0, 16).replace('T', ' ') : '—'
}

const sweepCount = computed(() => props.batches.length)
</script>

<template>
  <div class="backtest-tab">
    <div v-if="jobs.length" class="bt-jobs">
      <div class="bt-jobs-head sub">{{ t('Running backtests') }}</div>
      <div v-for="job in jobs" :key="job.id" class="bt-job">
        <span class="badge blue">{{ t(job.status) }}</span>
        <div class="bt-job-bar"><div :style="{ width: `${job.progress || 0}%` }"></div></div>
        <span class="bt-job-meta mono">{{ job.progress || 0 }}%</span>
        <button class="btn btn-xs" @click="emit('cancelJob', job)">{{ t('Cancel') }}</button>
      </div>
    </div>

    <div class="bt-head">
      <div class="tab-bar bt-tabs">
        <button class="tab-btn" :class="{ active: mode === 'runs' }" @click="mode = 'runs'">
          {{ t('Runs') }} <span class="bt-count">{{ visibleRuns.length }}</span>
        </button>
        <button class="tab-btn" :class="{ active: mode === 'sweeps' }" @click="mode = 'sweeps'">
          {{ t('Sweeps') }} <span class="bt-count">{{ sweepCount }}</span>
        </button>
      </div>
      <div class="row-actions">
        <select
          v-if="versions.length > 1"
          v-model="versionFilter"
          class="select-sm"
          :aria-label="t('Version')"
        >
          <option :value="null">{{ t('All versions') }}</option>
          <option v-for="version in versions" :key="version" :value="version">
            v{{ version }} · {{ versionSummary.get(version)?.runs || 0 }} {{ t('runs') }}
          </option>
        </select>
        <button class="btn btn-xs" @click="emit('sweep')">{{ t('Parameter sweep') }}</button>
        <router-link
          class="btn btn-xs"
          :to="{ path: '/strategies/results', query: { strategy: strategyId } }"
        >{{ t('All runs') }}</router-link>
      </div>
    </div>

    <template v-if="mode === 'runs'">
      <div class="table-scroll">
        <table class="af">
          <thead><tr><th>{{ t('Run') }}</th><th>{{ t('Version') }}</th><th>{{ t('Name') }}</th><th class="num">{{ t('Return') }}</th><th class="num">{{ t('Sharpe') }}</th><th>{{ t('Status') }}</th></tr></thead>
          <tbody>
            <tr
              v-for="run in visibleRuns"
              :key="run.run_id"
              :data-run-id="run.run_id"
              :class="{
                'focus-run': run.run_id === highlighted,
                'selected-run': run.run_id === selectedRunId,
                selectable: run.status === 'completed',
              }"
              :title="run.status === 'completed' ? t('Show this run in the comparison') : undefined"
              @click="run.status === 'completed' && emit('selectRun', run.run_id)"
            >
              <td class="mono">
                <button
                  class="run-link"
                  :disabled="run.status !== 'completed'"
                  @click.stop="run.status === 'completed' && emit('selectRun', run.run_id)"
                >{{ run.run_id }}</button>
              </td>
              <td>
                <span class="badge gray">v{{ run.source_version || '?' }}</span>
                <span v-if="run.origin === 'agent'" class="badge purple" :title="t('Agent')">{{ t('Agent') }}</span>
              </td>
              <td>{{ run.name }}</td>
              <td class="num" :class="(run.metrics?.total_return ?? 0) >= 0 ? 'pos' : 'neg'">
                {{ run.metrics?.total_return === undefined ? '—' : fmtPct(run.metrics.total_return) }}
              </td>
              <td class="num">{{ run.metrics?.sharpe?.toFixed?.(2) ?? '—' }}</td>
              <td>{{ t(run.status) }}</td>
            </tr>
            <tr v-if="!visibleRuns.length"><td colspan="6" class="empty">{{ t('No backtests for this source yet.') }}</td></tr>
          </tbody>
        </table>
      </div>
    </template>

    <template v-else>
      <div class="table-scroll">
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Batch') }}</th>
              <th>{{ t('Grid') }}</th>
              <th class="num">{{ t('Runs') }}</th>
              <th>{{ t('Status') }}</th>
              <th>{{ t('Created') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="batch in batches" :key="batch.batch_id">
              <td class="mono">
                <router-link :to="{ path: '/strategies/results', query: { view: 'batches', batch: batch.batch_id } }">
                  {{ batch.batch_id }}
                </router-link>
              </td>
              <td class="mono bt-grid">{{ gridLabel(batch.params?.grid) }}</td>
              <td class="num">{{ batch.total }}</td>
              <td>{{ batch.completed }} / {{ batch.total }}</td>
              <td class="mono">{{ when(batch.created_at) }}</td>
            </tr>
            <tr v-if="!batches.length">
              <td colspan="5" class="empty">{{ t('No parameter sweeps for this strategy yet.') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>

<style scoped>
.focus-run > td {
  background: color-mix(in srgb, var(--primary) 14%, transparent);
  transition: background 0.6s ease;
}
.selected-run > td { background: color-mix(in srgb, var(--primary) 7%, transparent); }
tbody tr { cursor: pointer; }
.run-link {
  padding: 0;
  border: none;
  background: transparent;
  color: var(--primary);
  font: inherit;
  cursor: pointer;
}
.run-link:hover { text-decoration: underline; }
.bt-jobs { margin-bottom: 10px; padding: 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--hover); }
.bt-jobs-head { margin-bottom: 5px; }
.bt-job { display: flex; align-items: center; gap: 8px; padding: 3px 0; }
.bt-job-bar { flex: 1; height: 5px; border-radius: 3px; background: var(--border); overflow: hidden; }
.bt-job-bar > div { height: 100%; background: var(--primary); transition: width 0.3s; }
.bt-job-meta { font-size: 10px; color: var(--text2); min-width: 38px; text-align: right; }
.bt-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.bt-tabs {
  margin: 0;
  border-bottom: none;
}
.bt-count {
  margin-left: 4px;
  font-size: 10px;
  color: var(--text2);
}
.bt-grid {
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
