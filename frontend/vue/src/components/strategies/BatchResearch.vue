<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from '../../i18n'
import ParamSensitivity from './ParamSensitivity.vue'
import ParamHeatmap from './ParamHeatmap.vue'

const props = defineProps<{
  batches: any[]
  version: number
  latestVersion: number
  selectedBatchId: string
  /** Batch detail: { batch..., runs, param_keys }. */
  detail: any | null
  loading: boolean
}>()

const emit = defineEmits<{
  selectBatch: [batchId: string]
  selectRun: [runId: string]
  compareTop: [runIds: string[]]
  sweep: []
}>()

const isLatest = computed(() => !props.version || props.version === props.latestVersion)

const METRICS = [
  { key: 'sharpe', label: 'Sharpe' },
  { key: 'total_return', label: 'total_return' },
  { key: 'max_drawdown', label: 'max_drawdown' },
  { key: 'calmar', label: 'Calmar' },
]
const metric = ref('sharpe')

const runs = computed(() =>
  (props.detail?.runs || []).filter((run: any) => run.status === 'completed'),
)
const params = computed<string[]>(() => props.detail?.param_keys || [])
const gridText = computed(() => {
  const grid = props.detail?.params?.grid || {}
  return Object.entries(grid)
    .map(([key, value]) => `${shortKey(key)}=${(value as any[]).join('/')}`)
    .join(' · ')
})

function shortKey(key: string) {
  return String(key).replace(/^params\./, '')
}

function metricOf(run: any) {
  const value = run.metrics?.[metric.value]
  return typeof value === 'number' ? value : null
}

function valueOf(run: any, key: string) {
  return run.params?.[key] ?? run.params?.[shortKey(key)] ?? null
}

function sortedValues(key: string) {
  const seen = [...new Set(runs.value.map((run: any) => valueOf(run, key)).filter(v => v !== null))]
  return seen.sort((a, b) => {
    const left = Number(a)
    const right = Number(b)
    if (Number.isFinite(left) && Number.isFinite(right)) return left - right
    return String(a).localeCompare(String(b))
  })
}

function sensitivity(key: string) {
  const values = sortedValues(key)
  return values.map((value) => {
    const group = runs.value.filter((run: any) => valueOf(run, key) === value)
    const metrics = group.map(metricOf).filter((v): v is number => v !== null)
    return {
      value: String(value),
      best: metrics.length ? Math.max(...metrics) : null,
      mean: metrics.length ? metrics.reduce((sum, v) => sum + v, 0) / metrics.length : null,
    }
  })
}

const heatmap = computed(() => {
  if (params.value.length < 2) return null
  const [xKey, yKey] = params.value
  const xs = sortedValues(xKey).map(String)
  const ys = sortedValues(yKey).map(String)
  const cells: Array<[number, number, number | null, string]> = []
  for (let x = 0; x < xs.length; x += 1) {
    for (let y = 0; y < ys.length; y += 1) {
      const group = runs.value.filter(
        (run: any) => String(valueOf(run, xKey)) === xs[x] && String(valueOf(run, yKey)) === ys[y],
      )
      const best = group
        .map((run: any) => ({ run, value: metricOf(run) }))
        .filter(item => item.value !== null)
        .sort((a, b) => Number(b.value) - Number(a.value))[0]
      cells.push([x, y, best ? Number(best.value) : null, best?.run.run_id || ''])
    }
  }
  return { xKey: shortKey(xKey), yKey: shortKey(yKey), xs, ys, cells }
})

const topRuns = computed(() =>
  [...runs.value]
    .filter(run => metricOf(run) !== null)
    .sort((a, b) => Number(metricOf(b)) - Number(metricOf(a)))
    .slice(0, 3),
)

function compareTop() {
  const ids = topRuns.value.map(run => run.run_id)
  if (ids.length) emit('compareTop', ids)
}

function completedLabel(batch: any) {
  const done = Number(batch.completed || 0) + Number(batch.failed || 0)
  return `${done}/${batch.total ?? '—'}`
}
</script>

<template>
  <div class="card research-card">
    <div class="detail-head research-head">
      <div class="research-title">
        <h4>
          {{ t('Parameter research') }}
          <span v-if="version" class="badge gray">v{{ version }}</span>
        </h4>
        <span class="sub">{{ t('Compare a sweep across its parameter values') }}</span>
      </div>
      <div class="research-controls">
        <select
          class="research-select"
          :value="selectedBatchId"
          :aria-label="t('Sweep')"
          @change="emit('selectBatch', ($event.target as HTMLSelectElement).value)"
        >
          <option value="">{{ t('All runs') }}</option>
          <option v-for="batch in batches" :key="batch.batch_id" :value="batch.batch_id">
            {{ batch.label || batch.batch_id }} · {{ completedLabel(batch) }}
          </option>
        </select>
        <select v-model="metric" class="research-select" :aria-label="t('Metric')">
          <option v-for="item in METRICS" :key="item.key" :value="item.key">{{ t(item.label) }}</option>
        </select>
        <button
          class="btn btn-xs"
          :disabled="topRuns.length < 2"
          :title="t('Select the best three runs and compare them')"
          @click="compareTop"
        >{{ t('Compare top 3') }}</button>
        <button v-if="isLatest" class="btn btn-xs" @click="emit('sweep')">{{ t('Parameter sweep') }}</button>
      </div>
    </div>

    <div v-if="!batches.length" class="research-empty sub">
      <template v-if="isLatest">
        {{ t('No parameter sweeps yet. Run one to see how the metric moves across a parameter.') }}
        <button class="btn btn-xs" @click="emit('sweep')">+ {{ t('Parameter sweep') }}</button>
      </template>
      <template v-else>
        {{ t('No parameter sweeps in this version. Sweeps run on the latest version (v{n}).', { n: latestVersion }) }}
      </template>
    </div>

    <div v-else-if="!selectedBatchId" class="research-empty sub">
      {{ t('Pick a sweep to see its parameter surface.') }}
    </div>

    <div v-else-if="loading" class="research-empty sub">{{ t('Loading…') }}</div>

    <template v-else-if="detail">
      <div class="research-meta sub">
        {{ detail.label || detail.batch_id }} · {{ gridText }} ·
        {{ t('{n} completed runs', { n: runs.length }) }}
      </div>

      <div v-if="params.length" class="sensitivity-grid">
        <ParamSensitivity
          v-for="key in params"
          :key="key"
          :label="shortKey(key)"
          :points="sensitivity(key)"
          :metric-key="metric"
        />
      </div>
      <div v-else class="research-empty sub">{{ t('This batch has no parameter overrides.') }}</div>

      <ParamHeatmap
        v-if="heatmap"
        :x-key="heatmap.xKey"
        :y-key="heatmap.yKey"
        :xs="heatmap.xs"
        :ys="heatmap.ys"
        :cells="heatmap.cells"
        :metric-key="metric"
        @select-run="emit('selectRun', $event)"
      />
    </template>
  </div>
</template>

<style scoped>
.research-card { padding: 12px; }
.research-card h4 { margin: 0; font-size: 13px; }
.research-head { align-items: flex-start; flex-wrap: wrap; gap: 10px; }
.research-title { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.research-controls { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-left: auto; }
.research-select {
  height: 26px;
  max-width: 240px;
  padding: 0 6px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--card);
  color: var(--text);
  font-size: 11px;
}
.research-meta { margin-top: 6px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sensitivity-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 10px;
  margin-top: 8px;
}
.research-empty { margin-top: 10px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
</style>
