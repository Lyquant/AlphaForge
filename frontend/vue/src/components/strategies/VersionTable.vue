<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from '../../i18n'

const props = defineProps<{
  runs: any[]
  versions: any[]
  selectedRunId: string
  baselineRunIds: string[]
}>()

const emit = defineEmits<{
  selectRun: [runId: string]
  toggleRun: [runId: string]
}>()

const METRICS = [
  { key: 'sharpe', label: 'Sharpe' },
  { key: 'total_return', label: 'total_return' },
  { key: 'max_drawdown', label: 'max_drawdown' },
  { key: 'calmar', label: 'Calmar' },
]
const metric = ref('sharpe')

function metricOf(run: any) {
  const value = run.metrics?.[metric.value]
  return typeof value === 'number' ? value : null
}

function fmt(key: string, value: number | null | undefined) {
  if (value === undefined || value === null) return '—'
  return ['total_return', 'max_drawdown', 'win_rate'].includes(key)
    ? `${(value * 100).toFixed(2)}%`
    : value.toFixed(2)
}

function deltaText(value: number | null) {
  if (value === null) return ''
  const sign = value > 0 ? '+' : ''
  return ['total_return', 'max_drawdown', 'win_rate'].includes(metric.value)
    ? `${sign}${(value * 100).toFixed(1)}pp`
    : `${sign}${value.toFixed(2)}`
}

const selectedVersion = computed(() => {
  const run = props.runs.find(item => item.run_id === props.selectedRunId)
  return run ? Number(run.source_version || 0) : null
})

const baselineVersions = computed(() =>
  props.baselineRunIds
    .map(id => props.runs.find(run => run.run_id === id))
    .filter(Boolean)
    .map(run => Number(run!.source_version || 0)),
)

function baselineRank(version: number) {
  const index = baselineVersions.value.indexOf(version)
  return index < 0 ? 0 : index + 1
}

const rows = computed(() => {
  const versions = [...new Set(props.runs.map(run => Number(run.source_version || 0)))]
    .filter(version => version > 0)
    .sort((a, b) => b - a)
  const bestByVersion = new Map<number, any>()
  const result = versions.map((version) => {
    const runs = props.runs.filter(
      run => Number(run.source_version || 0) === version && run.status === 'completed',
    )
    const best = [...runs]
      .filter(run => metricOf(run) !== null)
      .sort((a, b) => Number(metricOf(b)) - Number(metricOf(a)))[0] || null
    bestByVersion.set(version, best)
    return {
      version,
      note: props.versions.find(item => Number(item.version) === version)?.note || '',
      count: runs.length,
      best,
    }
  })
  // Versions run newest first; the comparison is against the previous version.
  const previousOf = new Map<number, number>()
  for (let index = 0; index < versions.length; index += 1) {
    previousOf.set(versions[index], versions[index + 1] ?? 0)
  }
  return result.map((row) => {
    const previous = bestByVersion.get(previousOf.get(row.version) || 0) || null
    const current = row.best ? metricOf(row.best) : null
    const base = previous ? metricOf(previous) : null
    return {
      ...row,
      delta: current !== null && base !== null ? current - base : null,
      previousVersion: previousOf.get(row.version) || 0,
      metricValue: current,
    }
  })
})

function onRow(event: MouseEvent, row: any) {
  if (!row.best) return
  if (event.shiftKey) emit('toggleRun', row.best.run_id)
  else emit('selectRun', row.best.run_id)
}
</script>

<template>
  <div class="version-table-wrap">
    <div class="version-head">
      <span class="sub">
        {{ t('Each version is represented by its best run for the chosen metric') }}
      </span>
      <label class="version-metric">
        <span>{{ t('Metric') }}</span>
        <select v-model="metric" class="version-select">
          <option v-for="item in METRICS" :key="item.key" :value="item.key">{{ t(item.label) }}</option>
        </select>
      </label>
    </div>

    <div class="table-scroll version-scroll">
      <table class="af version-table">
        <thead>
          <tr>
            <th>{{ t('Version') }}</th>
            <th>{{ t('Note') }}</th>
            <th class="num">{{ t('Runs') }}</th>
            <th class="num">{{ t('Return') }}</th>
            <th class="num">{{ t('Sharpe') }}</th>
            <th class="num">{{ t('Max DD') }}</th>
            <th class="num">{{ t('Calmar') }}</th>
            <th class="num">Δ {{ t(METRICS.find(item => item.key === metric)?.label || '') }}</th>
            <th>{{ t('Status') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in rows"
            :key="row.version"
            :class="{
              'selected-run': selectedVersion === row.version,
              'baseline-run': baselineRank(row.version) > 0,
              selectable: !!row.best,
            }"
            @click="onRow($event, row)"
          >
            <td>
              <span class="badge" :class="selectedVersion === row.version ? 'blue' : 'gray'">v{{ row.version }}</span>
              <span v-if="baselineRank(row.version)" class="baseline-rank">{{ baselineRank(row.version) }}</span>
              <span v-if="!row.previousVersion" class="badge purple version-first">{{ t('first') }}</span>
            </td>
            <td class="version-note" :title="row.note">{{ row.note || '—' }}</td>
            <td class="num">{{ row.count }}</td>
            <td class="num" :class="(row.best?.metrics?.total_return ?? 0) >= 0 ? 'pos' : 'neg'">
              {{ fmt('total_return', row.best?.metrics?.total_return) }}
            </td>
            <td class="num">{{ fmt('sharpe', row.best?.metrics?.sharpe) }}</td>
            <td class="num">{{ fmt('max_drawdown', row.best?.metrics?.max_drawdown) }}</td>
            <td class="num">{{ fmt('calmar', row.best?.metrics?.calmar) }}</td>
            <td class="num">
              <span
                v-if="row.delta !== null"
                class="version-delta"
                :class="['total_return', 'max_drawdown', 'win_rate'].includes(metric)
                  ? row.delta >= 0 ? 'pos' : 'neg'
                  : row.delta >= 0 ? 'pos' : 'neg'"
              >{{ deltaText(row.delta) }}</span>
              <span v-else>—</span>
            </td>
            <td>
              <span v-if="row.best" class="badge green">{{ t('completed') }}</span>
              <span v-else class="badge amber">{{ t('no completed run') }}</span>
            </td>
          </tr>
          <tr v-if="!rows.length">
            <td colspan="9" class="empty">{{ t('No versions with runs yet.') }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.version-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.version-metric { display: flex; align-items: center; gap: 6px; font-size: 10px; color: var(--text2); }
.version-select {
  height: 24px;
  padding: 0 6px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--card);
  color: var(--text);
  font-size: 11px;
}
.version-scroll { max-height: 240px; overflow: auto; }
.version-table tbody tr.selectable { cursor: pointer; }
.version-table tbody tr.selected-run > td { background: color-mix(in srgb, var(--primary) 8%, transparent); }
.version-table tbody tr.baseline-run > td { background: color-mix(in srgb, var(--primary) 4%, transparent); }
.version-table tbody tr.selected-run.baseline-run > td { background: color-mix(in srgb, var(--primary) 11%, transparent); }
.version-note {
  max-width: 340px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text2);
  font-size: 10.5px;
}
.version-delta { font-weight: 600; }
.version-delta.pos { color: var(--green); }
.version-delta.neg { color: var(--red); }
.version-first { margin-left: 4px; }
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
