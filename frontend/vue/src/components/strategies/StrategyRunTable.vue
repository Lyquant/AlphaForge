<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from '../../i18n'

const props = defineProps<{
  runs: any[]
  selectedRunId: string
  baselineRunIds: string[]
  /** Grid keys a scoped sweep overrides, e.g. `params.lookback`. */
  paramKeys?: string[]
  /** What the table currently lists: a version, or all of them. */
  scopeLabel?: string
  allVersions?: boolean
  /** Narrow column: drop the columns the detail page and metric strip repeat. */
  compact?: boolean
}>()

const emit = defineEmits<{
  selectRun: [runId: string]
  toggleBaseline: [runId: string]
  toggleScope: []
}>()

const sortKey = ref('')
const sortDir = ref<'asc' | 'desc'>('desc')

const COMPARABLE = ['source_version', 'period', 'total_return', 'sharpe', 'max_drawdown', 'calmar', 'trade_count', 'win_rate']

function valueOf(run: any, key: string) {
  if (key === 'source_version') return Number(run.source_version || 0)
  if (key === 'period') return String(run.start_date || '')
  const value = run.metrics?.[key]
  return typeof value === 'number' ? value : null
}

const rows = computed(() => {
  const list = props.runs
  if (!sortKey.value) return list
  const sign = sortDir.value === 'asc' ? 1 : -1
  return [...list].sort((a, b) => {
    const left = valueOf(a, sortKey.value)
    const right = valueOf(b, sortKey.value)
    if (left === null) return 1
    if (right === null) return -1
    if (left < right) return -1 * sign
    if (left > right) return 1 * sign
    return 0
  })
})

function toggleSort(key: string) {
  if (!COMPARABLE.includes(key)) return
  if (sortKey.value === key) {
    sortDir.value = sortDir.value === 'asc' ? 'desc' : 'asc'
  } else {
    sortKey.value = key
    sortDir.value = 'desc'
  }
}

function sortMark(key: string) {
  if (sortKey.value !== key) return ''
  return sortDir.value === 'asc' ? '▲' : '▼'
}

function baselineRank(run: any) {
  const index = props.baselineRunIds.indexOf(run.run_id)
  return index < 0 ? 0 : index + 1
}

function onRow(event: MouseEvent, run: any) {
  if (run.status !== 'completed') return
  if (event.shiftKey) emit('toggleBaseline', run.run_id)
  else emit('selectRun', run.run_id)
}

function pct(value: any) {
  return typeof value === 'number' ? `${(value * 100).toFixed(2)}%` : '—'
}

function num(value: any) {
  return typeof value === 'number' ? value.toFixed(2) : '—'
}

function count(value: any) {
  return typeof value === 'number' ? String(value) : '—'
}

const BASELINE_COLORS = ['#f59e0b', '#8b5cf6', '#14b8a6']

function rowStyle(run: any) {
  const rank = baselineRank(run)
  if (!rank) return {}
  return { boxShadow: `inset 3px 0 ${BASELINE_COLORS[(rank - 1) % BASELINE_COLORS.length]}` }
}

function shortKey(key: string) {
  return String(key).replace(/^params\./, '')
}

function paramValue(run: any, key: string) {
  const params = run.params || {}
  const value = params[key] ?? params[shortKey(key)]
  return value === undefined || value === null ? '—' : String(value)
}

function period(run: any) {
  const start = String(run.start_date || '').slice(0, 10)
  const end = String(run.end_date || '').slice(0, 10)
  return start || end ? `${start || '—'} → ${end || '—'}` : '—'
}
</script>

<template>
  <div class="run-table-card">
    <div class="detail-head">
      <div>
        <h4>{{ t('Run details') }}</h4>
        <span class="sub">
          {{ t('{n} runs', { n: runs.length }) }}
          · {{ t('Click a row to select; shift-click compares it') }}
        </span>
      </div>
      <div class="run-table-scope">
        <span class="sub">{{ scopeLabel }}</span>
        <button class="btn btn-xs" @click="emit('toggleScope')">
          {{ allVersions ? t('Only this version') : t('All versions') }}
        </button>
      </div>
    </div>

    <div class="table-scroll run-table-scroll">
      <table class="af run-table">
        <thead>
          <tr>
            <th class="sortable" @click="toggleSort('source_version')">{{ t('Version') }} {{ sortMark('source_version') }}</th>
            <th>{{ t('Name') }}</th>
            <th v-for="key in paramKeys || []" :key="key" class="num">{{ shortKey(key) }}</th>
            <th v-if="!compact" class="sortable" @click="toggleSort('period')">{{ t('Period') }} {{ sortMark('period') }}</th>
            <th class="num sortable" @click="toggleSort('total_return')">{{ t('Return') }} {{ sortMark('total_return') }}</th>
            <th class="num sortable" @click="toggleSort('sharpe')">{{ t('Sharpe') }} {{ sortMark('sharpe') }}</th>
            <th class="num sortable" @click="toggleSort('max_drawdown')">{{ t('Max DD') }} {{ sortMark('max_drawdown') }}</th>
            <th v-if="!compact" class="num sortable" @click="toggleSort('calmar')">{{ t('Calmar') }} {{ sortMark('calmar') }}</th>
            <th v-if="!compact" class="num sortable" @click="toggleSort('trade_count')">{{ t('trade_count') }} {{ sortMark('trade_count') }}</th>
            <th v-if="!compact" class="num sortable" @click="toggleSort('win_rate')">{{ t('win_rate') }} {{ sortMark('win_rate') }}</th>
            <th>{{ t('Status') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="run in rows"
            :key="run.run_id"
            :class="{
              'selected-run': run.run_id === selectedRunId,
              selectable: run.status === 'completed',
              'baseline-run': baselineRank(run) > 0,
            }"
            :style="rowStyle(run)"
            :title="run.status === 'completed' ? run.name : undefined"
            @click="onRow($event, run)"
          >
            <td>
              <span class="badge gray">v{{ run.source_version || '?' }}</span>
              <span v-if="baselineRank(run)" class="baseline-rank">{{ baselineRank(run) }}</span>
              <span v-if="run.origin === 'agent'" class="badge purple run-agent">{{ t('Agent') }}</span>
            </td>
            <td class="run-name">{{ run.name || run.run_id }}</td>
            <td v-for="key in paramKeys || []" :key="key" class="num mono">{{ paramValue(run, key) }}</td>
            <td v-if="!compact" class="mono period">{{ period(run) }}</td>
            <td class="num" :class="(run.metrics?.total_return ?? 0) >= 0 ? 'pos' : 'neg'">{{ pct(run.metrics?.total_return) }}</td>
            <td class="num">{{ num(run.metrics?.sharpe) }}</td>
            <td class="num" :class="(run.metrics?.max_drawdown ?? 0) < 0 ? 'neg' : ''">{{ pct(run.metrics?.max_drawdown) }}</td>
            <td v-if="!compact" class="num">{{ num(run.metrics?.calmar) }}</td>
            <td v-if="!compact" class="num">{{ count(run.metrics?.trade_count) }}</td>
            <td v-if="!compact" class="num">{{ pct(run.metrics?.win_rate) }}</td>
            <td>
              <span
                class="badge"
                :class="run.status === 'completed' ? 'green' : run.status === 'failed' ? 'red' : 'amber'"
              >{{ t(run.status) }}</span>
            </td>
          </tr>
          <tr v-if="!rows.length">
            <td :colspan="(compact ? 7 : 11) + (paramKeys?.length || 0)" class="empty">{{ t('No backtests yet.') }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.run-table-card { padding: 0; min-width: 0; }
.run-table-card h4 { margin: 0; font-size: 13px; }
.run-table-scope { display: flex; align-items: center; gap: 8px; }
.run-table-scroll { margin-top: 6px; max-height: 380px; overflow: auto; }
.run-table th, .run-table td { padding: 6px 5px; }
.run-table { max-width: 820px; }
.run-table th.sortable { cursor: pointer; user-select: none; white-space: nowrap; }
.run-table th.sortable:hover { color: var(--text); }
.run-table tbody tr.selectable { cursor: pointer; }
.run-table tbody tr.selected-run > td { background: color-mix(in srgb, var(--primary) 8%, transparent); }
.run-table tbody tr.baseline-run > td { background: color-mix(in srgb, var(--primary) 4%, transparent); }
.run-table tbody tr.selected-run.baseline-run > td { background: color-mix(in srgb, var(--primary) 11%, transparent); }
.run-name { max-width: 190px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.period { max-width: 150px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 10px; }
.run-agent { margin-left: 4px; }
.baseline-rank {
  display: inline-grid;
  place-items: center;
  min-width: 14px;
  height: 14px;
  margin-left: 4px;
  border-radius: 7px;
  background: var(--hover);
  color: var(--text2);
  font-size: 9px;
  font-weight: 700;
}
</style>
