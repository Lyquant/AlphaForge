<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from '../../i18n'

/**
 * One parameter sweep, read as a research result rather than a run list:
 * every combination in a row, metrics as sortable columns with the best value
 * per column marked, and — when the grid has exactly two axes — a heatmap.
 */
const props = withDefaults(
  defineProps<{ batch: any; strategyId?: string; loading?: boolean }>(),
  { strategyId: '', loading: false },
)
const emit = defineEmits<{
  (event: 'open', runId: string): void
  (event: 'compare', runId: string): void
  (event: 'workbench', runId: string): void
}>()

type Metric =
  | 'total_return'
  | 'sharpe'
  | 'max_drawdown'
  | 'calmar'
  | 'win_rate'
  | 'trade_count'

const METRICS: Array<{ key: Metric; label: string; kind: 'pct' | 'num' | 'int' }> = [
  { key: 'total_return', label: 'Return', kind: 'pct' },
  { key: 'sharpe', label: 'Sharpe', kind: 'num' },
  { key: 'max_drawdown', label: 'Max DD', kind: 'pct' },
  { key: 'calmar', label: 'Calmar', kind: 'num' },
  { key: 'win_rate', label: 'Win rate', kind: 'pct' },
  { key: 'trade_count', label: 'Trades', kind: 'int' },
]

const status = ref<'all' | 'completed' | 'failed'>('all')
const sortKey = ref<string>('sharpe')
const sortDir = ref<1 | -1>(-1)
const heatMetric = ref<Metric>('sharpe')

const paramKeys = computed<string[]>(() => props.batch?.param_keys || [])
const allRuns = computed<any[]>(() => props.batch?.runs || [])

const runs = computed(() =>
  allRuns.value.filter((run) => status.value === 'all' || String(run.status) === status.value),
)

const completed = computed(() => runs.value.filter((run) => run.status === 'completed'))

function metricOf(run: any, key: string): number {
  const value = (run.metrics || {})[key]
  return typeof value === 'number' && Number.isFinite(value) ? value : Number.NaN
}

function format(value: unknown, kind: 'pct' | 'num' | 'int'): string {
  const number = Number(value)
  if (!Number.isFinite(number)) return '—'
  if (kind === 'pct') return `${(number * 100).toFixed(2)}%`
  if (kind === 'int') return String(Math.round(number))
  return number.toFixed(2)
}

function paramText(run: any, key: string): string {
  const value = (run.params || {})[key]
  if (value === undefined || value === null || value === '') return '—'
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

function sortBy(key: string) {
  if (sortKey.value === key) {
    sortDir.value = sortDir.value === 1 ? -1 : 1
    return
  }
  sortKey.value = key
  sortDir.value = -1
}

const sorted = computed(() => {
  const key = sortKey.value
  return [...runs.value].sort((a, b) => {
    if (key === 'version') {
      return (Number(a.source_version) - Number(b.source_version)) * sortDir.value
    }
    if (paramKeys.value.includes(key)) {
      return paramText(a, key).localeCompare(paramText(b, key)) * sortDir.value
    }
    const left = metricOf(a, key)
    const right = metricOf(b, key)
    if (!Number.isFinite(left) && !Number.isFinite(right)) return 0
    if (!Number.isFinite(left)) return 1
    if (!Number.isFinite(right)) return -1
    return (left - right) * sortDir.value
  })
})

/** Best run per metric; every one of these metrics is better when larger. */
const best = computed<Record<string, number>>(() => {
  const out: Record<string, number> = {}
  for (const metric of METRICS) {
    let value = Number.NEGATIVE_INFINITY
    for (const run of completed.value) {
      const current = metricOf(run, metric.key)
      if (Number.isFinite(current) && current > value) value = current
    }
    out[metric.key] = value
  }
  return out
})

function isBest(run: any, key: Metric): boolean {
  const value = metricOf(run, key)
  return Number.isFinite(value) && value === best.value[key]
}

const leaders = computed(() =>
  (['sharpe', 'total_return', 'max_drawdown'] as Metric[]).map((key) => {
    const metric = METRICS.find((item) => item.key === key)!
    const run = completed.value.find((item) => isBest(item, key)) || null
    return { key, label: metric.label, kind: metric.kind, run }
  }),
)

/** Two axes → a grid of the chosen metric. */
const heat = computed(() => {
  if (paramKeys.value.length !== 2) return null
  const [rowKey, colKey] = paramKeys.value
  const rows = [...new Set(completed.value.map((run) => paramText(run, rowKey)))]
  const cols = [...new Set(completed.value.map((run) => paramText(run, colKey)))]
  const cells: Record<string, Record<string, any>> = {}
  let min = Number.POSITIVE_INFINITY
  let max = Number.NEGATIVE_INFINITY
  for (const run of completed.value) {
    const value = metricOf(run, heatMetric.value)
    const row = paramText(run, rowKey)
    const col = paramText(run, colKey)
    cells[row] = cells[row] || {}
    cells[row][col] = { run, value }
    if (Number.isFinite(value)) {
      min = Math.min(min, value)
      max = Math.max(max, value)
    }
  }
  return { rowKey, colKey, rows, cols, cells, min, max }
})

function heatStyle(value: number): Record<string, string> {
  const grid = heat.value
  if (!grid || !Number.isFinite(value)) return {}
  const span = grid.max - grid.min
  const share = span > 0 ? (value - grid.min) / span : 0.5
  return {
    background: `color-mix(in srgb, var(--primary) ${Math.round(8 + share * 42)}%, transparent)`,
  }
}

function openInWorkbench(runId: string) {
  if (!props.strategyId) {
    emit('open', runId)
    return
  }
  emit('workbench', runId)
}
</script>

<template>
  <section class="sweep card">
    <header class="sweep-head">
      <div>
        <h3>{{ t('Sweep results') }}</h3>
        <span class="sub">
          {{ t('{done} of {total} runs finished · {n} combinations', {
            done: batch?.done ?? 0,
            total: batch?.total ?? runs.length,
            n: allRuns.length,
          }) }}
        </span>
      </div>
      <div class="sweep-actions">
        <select v-model="status" class="select-sm">
          <option value="all">{{ t('All statuses') }}</option>
          <option value="completed">{{ t('Completed') }}</option>
          <option value="failed">{{ t('Failed') }}</option>
        </select>
      </div>
    </header>

    <div v-if="leaders.some((item) => item.run)" class="sweep-leaders">
      <button
        v-for="item in leaders"
        :key="item.key"
        class="sweep-leader"
        :disabled="!item.run"
        @click="item.run && emit('open', item.run.run_id)"
      >
        <span class="sweep-leader-label">{{ t('Best {metric}', { metric: t(item.label) }) }}</span>
        <span class="sweep-leader-value">{{ item.run ? format(metricOf(item.run, item.key), item.kind) : '—' }}</span>
        <span class="sweep-leader-run mono">{{ item.run?.run_id || '' }}</span>
      </button>
    </div>

    <div class="table-scroll">
      <table class="af table-actions sweep-table">
        <thead>
          <tr>
            <th
              v-for="key in paramKeys"
              :key="key"
              class="sortable"
              :class="{ sorted: sortKey === key }"
              @click="sortBy(key)"
            >
              {{ key }}<span v-if="sortKey === key" class="sort-arrow">{{ sortDir === -1 ? '↓' : '↑' }}</span>
            </th>
            <th class="num sortable" :class="{ sorted: sortKey === 'version' }" @click="sortBy('version')">
              {{ t('Version') }}
            </th>
            <th
              v-for="metric in METRICS"
              :key="metric.key"
              class="num sortable"
              :class="{ sorted: sortKey === metric.key }"
              @click="sortBy(metric.key)"
            >
              {{ t(metric.label) }}<span v-if="sortKey === metric.key" class="sort-arrow">{{ sortDir === -1 ? '↓' : '↑' }}</span>
            </th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="run in sorted" :key="run.run_id" class="row-click" @click="emit('open', run.run_id)">
            <td v-for="key in paramKeys" :key="key" class="mono">{{ paramText(run, key) }}</td>
            <td class="num mono">v{{ run.source_version }}</td>
            <td
              v-for="metric in METRICS"
              :key="metric.key"
              class="num"
              :class="{ best: isBest(run, metric.key) }"
            >
              {{ format(metricOf(run, metric.key), metric.kind) }}
            </td>
            <td @click.stop>
              <button class="btn btn-xs" :title="t('Add to comparison')" @click="emit('compare', run.run_id)">
                {{ t('Compare') }}
              </button>
            </td>
          </tr>
          <tr v-if="!sorted.length">
            <td :colspan="paramKeys.length + METRICS.length + 2" class="sub sweep-empty">
              {{ loading ? t('Loading…') : t('No runs match this filter.') }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="heat" class="sweep-heat">
      <div class="sweep-heat-head">
        <h4>{{ t('Heatmap') }}</h4>
        <select v-model="heatMetric" class="select-sm">
          <option v-for="metric in METRICS" :key="metric.key" :value="metric.key">
            {{ t(metric.label) }}
          </option>
        </select>
      </div>
      <div class="table-scroll">
        <table class="af sweep-heat-table">
          <thead>
            <tr>
              <th class="mono">{{ heat.rowKey }} \ {{ heat.colKey }}</th>
              <th v-for="col in heat.cols" :key="col" class="num mono">{{ col }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in heat.rows" :key="row">
              <th class="mono">{{ row }}</th>
              <td
                v-for="col in heat.cols"
                :key="col"
                class="num heat-cell"
                :class="{ best: heat.cells[row]?.[col] && heat.cells[row][col].value === heat.max }"
                :style="heatStyle(heat.cells[row]?.[col]?.value)"
                @click="heat.cells[row]?.[col] && emit('open', heat.cells[row][col].run.run_id)"
              >
                {{
                  heat.cells[row]?.[col]
                    ? format(heat.cells[row][col].value, METRICS.find((m) => m.key === heatMetric)!.kind)
                    : '—'
                }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <footer class="sweep-foot">
      <button class="btn btn-xs" :disabled="!leaders[0]?.run" @click="leaders[0]?.run && openInWorkbench(leaders[0].run.run_id)">
        {{ t('Compare the best run in the workbench') }}
      </button>
    </footer>
  </section>
</template>

<style scoped>
.sweep { padding: 12px 14px; display: flex; flex-direction: column; gap: 10px; }
.sweep-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.sweep-head h3 { margin: 0 0 2px; font-size: 14px; }
.sweep-leaders { display: flex; flex-wrap: wrap; gap: 8px; }
.sweep-leader {
  display: flex;
  flex-direction: column;
  gap: 1px;
  align-items: flex-start;
  padding: 7px 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
  cursor: pointer;
  min-width: 140px;
}
.sweep-leader:hover:not(:disabled) { border-color: var(--primary); }
.sweep-leader:disabled { opacity: 0.5; cursor: default; }
.sweep-leader-label { font-size: 10px; color: var(--text2); text-transform: uppercase; letter-spacing: 0.05em; }
.sweep-leader-value { font-size: 15px; font-weight: 650; color: var(--text); }
.sweep-leader-run { font-size: 9.5px; color: var(--text2); }
.sweep-table td, .sweep-table th { white-space: nowrap; }
.sweep-table th.sortable { cursor: pointer; user-select: none; }
.sweep-table th.sortable:hover { color: var(--text); }
.sweep-table th.sorted { color: var(--text); }
.sort-arrow { margin-left: 3px; font-size: 9px; }
.sweep-table td.best { color: var(--green); font-weight: 650; }
.sweep-empty { text-align: center; padding: 16px 0; }
.sweep-heat-head { display: flex; align-items: center; gap: 8px; }
.sweep-heat-head h4 { margin: 0; font-size: 12px; }
.sweep-heat-table th, .sweep-heat-table td { text-align: right; padding: 5px 8px; }
.sweep-heat-table tbody th { text-align: left; color: var(--text2); font-weight: 500; }
.heat-cell { cursor: pointer; }
.heat-cell:hover { outline: 1px solid var(--primary); }
.heat-cell.best { outline: 1.5px solid var(--primary); font-weight: 650; }
.sweep-foot { display: flex; justify-content: flex-end; }
</style>
