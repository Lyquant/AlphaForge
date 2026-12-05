<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from '../../i18n'

const props = defineProps<{
  /** The library, so the index is a strategy list as well as an object tree. */
  strategies?: any[]
  selectedStrategyId?: string
  versions: any[]
  runs: any[]
  batches: any[]
  instances?: any[]
  selectedObject: string
}>()

const emit = defineEmits<{
  select: [kind: string, id: string]
  selectStrategy: [id: string]
  createStrategy: []
}>()

const expanded = ref<Set<number>>(new Set())

function toggle(version: number) {
  const next = new Set(expanded.value)
  if (next.has(version)) next.delete(version)
  else next.add(version)
  expanded.value = next
}

const ordered = computed(() =>
  [...props.versions].sort((a, b) => Number(b.version) - Number(a.version)),
)

const completed = computed(() => props.runs.filter(run => run.status === 'completed'))

function runsOf(version: number) {
  return completed.value
    .filter(run => Number(run.source_version || 0) === version)
    .sort((a, b) => String(b.finished_at || b.created_at || '').localeCompare(String(a.finished_at || a.created_at || '')))
}

function batchesOf(version: number) {
  return props.batches.filter(batch => Number(batch.source_version || 0) === version)
}

function statsOf(version: number) {
  const values = runsOf(version)
    .map(run => run.metrics?.sharpe)
    .filter((value): value is number => typeof value === 'number')
    .sort((a, b) => a - b)
  return {
    runs: runsOf(version).length,
    median: values.length ? values[Math.floor((values.length - 1) / 2)] : null,
  }
}

function bestOf(batchId: string) {
  const scored = completed.value
    .filter(run => run.batch_id === batchId)
    .map(run => Number(run.metrics?.sharpe))
    .filter(value => Number.isFinite(value))
  return scored.length ? Math.max(...scored) : null
}

function pct(value: unknown) {
  return typeof value === 'number' ? `${(value * 100).toFixed(1)}%` : '—'
}

function num(value: unknown) {
  return typeof value === 'number' ? value.toFixed(2) : '—'
}

const runningInstances = computed(
  () => (props.instances || []).filter((item: any) => item.status === 'running').length,
)
</script>

<template>
  <aside class="idx">
    <div class="idx-lib-head">
      <span class="idx-head-inline">{{ t('Strategies') }}</span>
      <button class="idx-add" :title="t('New strategy')" @click="emit('createStrategy')">+</button>
    </div>
    <button
      v-for="item in (strategies || []).slice(0, 30)"
      :key="item.strategy_id"
      class="idx-row strategy"
      :class="{ active: item.strategy_id === selectedStrategyId }"
      :title="item.strategy_name"
      @click="emit('selectStrategy', item.strategy_id)"
    >
      <span class="idx-label-text">{{ item.strategy_name }}</span>
      <span class="idx-meta">{{ item.market }} · {{ item.interval }}</span>
    </button>

    <div class="idx-head">{{ t('Project') }}</div>
    <button
      class="idx-row project"
      :class="{ active: selectedObject === 'project' }"
      @click="emit('select', 'project', '')"
    >
      <span class="idx-label-text">{{ t('Project') }}</span>
      <span class="idx-meta">{{ completed.length }} / {{ runs.length }}</span>
    </button>

    <div class="idx-head">{{ t('Versions') }}</div>
    <div v-for="version in ordered" :key="version.version" class="idx-version">
      <div class="idx-row" :class="{ active: selectedObject === `version:${version.version}` }">
        <button class="idx-caret" @click.stop="toggle(Number(version.version))">
          {{ expanded.has(Number(version.version)) ? '▾' : '▸' }}
        </button>
        <button class="idx-main" @click="emit('select', 'version', String(version.version))">
          <span class="idx-v">v{{ version.version }}</span>
          <span class="idx-note" :title="version.note || ''">{{ version.note || t('No note.') }}</span>
          <span class="idx-meta">
            {{ statsOf(Number(version.version)).runs }} · {{ num(statsOf(Number(version.version)).median) }}
          </span>
        </button>
      </div>

      <div v-if="expanded.has(Number(version.version))" class="idx-children">
        <button
          v-for="run in runsOf(Number(version.version))"
          :key="run.run_id"
          class="idx-run"
          :class="{ active: selectedObject === `run:${run.run_id}` }"
          :title="run.name"
          @click="emit('select', 'run', run.run_id)"
        >
          <span class="idx-run-name">{{ run.name || run.run_id }}</span>
          <span class="idx-run-return" :class="(run.metrics?.total_return ?? 0) >= 0 ? 'pos' : 'neg'">
            {{ pct(run.metrics?.total_return) }}
          </span>
          <span class="idx-run-sharpe">{{ num(run.metrics?.sharpe) }}</span>
        </button>
        <button
          v-for="batch in batchesOf(Number(version.version))"
          :key="batch.batch_id"
          class="idx-run batch"
          :class="{ active: selectedObject === `batch:${batch.batch_id}` }"
          @click="emit('select', 'batch', batch.batch_id)"
        >
          <span class="idx-run-name">{{ batch.label || batch.batch_id }}</span>
          <span class="idx-run-return">{{ Number(batch.completed || 0) }}/{{ batch.total }}</span>
          <span class="idx-run-sharpe">{{ num(bestOf(batch.batch_id)) }}</span>
        </button>
        <button class="idx-run all" @click="emit('select', 'backtests', '')">
          {{ t('All backtests') }} ›
        </button>
      </div>
    </div>

    <div class="idx-head">{{ t('Deployments') }}</div>
    <button
      class="idx-row"
      :class="{ active: selectedObject === 'deploy' }"
      @click="emit('select', 'deploy', '')"
    >
      <span class="idx-label-text">{{ t('Instances') }}</span>
      <span class="idx-meta">
        {{ runningInstances }} / {{ (instances || []).length }}
      </span>
    </button>
  </aside>
</template>

<style scoped>
.idx {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-height: 0;
  overflow: auto;
  padding-right: 8px;
}
.idx-lib-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  margin: 0 0 2px;
}
.idx-head-inline { font-size: 9px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--text2); }
.idx-add {
  width: 20px;
  height: 18px;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: var(--text2);
  font-size: 13px;
  line-height: 1;
  cursor: pointer;
}
.idx-add:hover { background: var(--hover); color: var(--text); }
.idx-row.strategy { padding-left: 6px; }
.idx-head {
  margin: 10px 0 2px;
  font-size: 9px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text2);
}
.idx-row {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 4px 6px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text);
  font-size: 11.5px;
  text-align: left;
  cursor: pointer;
}
.idx-row:hover { background: var(--hover); }
.idx-row.active { background: color-mix(in srgb, var(--primary) 9%, transparent); }
.idx-row.project { padding-left: 4px; }
.idx-label-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.idx-meta { margin-left: auto; font-size: 9.5px; color: var(--text2); white-space: nowrap; }
.idx-caret {
  width: 14px;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--text2);
  font-size: 9px;
  cursor: pointer;
}
.idx-main {
  display: flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
  flex: 1;
  padding: 0;
  border: none;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.idx-v { font-weight: 600; font-size: 11.5px; }
.idx-note {
  min-width: 0;
  flex: 1;
  font-size: 10px;
  color: var(--text2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.idx-children { display: flex; flex-direction: column; gap: 1px; margin: 2px 0 4px 18px; }
.idx-run {
  display: flex;
  align-items: baseline;
  gap: 6px;
  width: 100%;
  padding: 3px 6px;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--text2);
  font-size: 10.5px;
  text-align: left;
  cursor: pointer;
}
.idx-run:hover { background: var(--hover); color: var(--text); }
.idx-run.active { background: color-mix(in srgb, var(--primary) 9%, transparent); color: var(--text); }
.idx-run-name { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.idx-run-return { font-family: var(--mono); font-size: 10px; }
.idx-run-sharpe { width: 32px; text-align: right; font-family: var(--mono); font-size: 10px; color: var(--text2); }
.idx-run.batch .idx-run-name { color: var(--text); }
.idx-run.all { color: var(--primary); justify-content: flex-end; }
.pos { color: var(--green); }
.neg { color: var(--red); }
</style>
