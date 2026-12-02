<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from '../../i18n'
import BatchResearch from './BatchResearch.vue'
import RunAnalytics from './RunAnalytics.vue'
import VersionTable from './VersionTable.vue'
import type { StrategyRow } from '../../services/strategies'

const props = defineProps<{
  strategy: StrategyRow
  selectedRun: any
  selectedMetrics: Record<string, any>
  selectedEquity: any[]
  selectedRunId: string
  baselineRuns: any[]
  baselineEquities: any[][]
  baselineRunIds: string[]
  versions: any[]
  logs: any[]
  runs: any[]
  preview: any
  batches: any[]
  version: number
  latestVersion: number
  selectedBatchId: string
  batchDetail: any | null
  batchLoading: boolean
  instances?: any[]
  previewing?: boolean
  backtestBusy?: boolean
}>()

const emit = defineEmits<{
  run: []
  edit: []
  delete: []
  preview: []
  tab: [tab: string]
  selectRun: [runId: string]
  toggleBaseline: [runId: string]
  resetBaselines: []
  selectBatch: [batchId: string]
  compareRuns: [runIds: string[]]
  sweep: []
}>()

function pct(value: number | null | undefined) {
  return value === undefined || value === null ? '—' : `${(value * 100).toFixed(2)}%`
}

function num(value: unknown, digits = 2) {
  return value === undefined || value === null ? '—' : Number(value).toFixed(digits)
}

/** Runs grouped by source version, newest version first. */
function runLabel(run: any) {
  return `${run.source_version ? `v${run.source_version} · ` : ''}${run.name || run.run_id}`
}

const METRICS: Array<{
  key: string
  label: string
  percent?: boolean
  count?: boolean
  /** Activity is not better or worse on its own; keep its delta neutral. */
  neutral?: boolean
}> = [
  { key: 'total_return', label: 'total_return', percent: true },
  { key: 'cagr', label: 'cagr', percent: true },
  { key: 'sharpe', label: 'sharpe' },
  { key: 'sortino', label: 'sortino' },
  { key: 'max_drawdown', label: 'max_drawdown', percent: true },
  { key: 'calmar', label: 'Calmar' },
  { key: 'volatility', label: 'volatility', percent: true },
  { key: 'excess_return', label: 'excess_return', percent: true },
  { key: 'beta', label: 'beta', neutral: true },
  { key: 'turnover', label: 'turnover', neutral: true },
  { key: 'trade_count', label: 'trade_count', count: true, neutral: true },
  { key: 'win_rate', label: 'win_rate', percent: true },
  { key: 'avg_holdings', label: 'avg_holdings', neutral: true },
]

const metricRows = computed(() =>
  METRICS.map((metric) => {
    const value = props.selectedMetrics?.[metric.key]
    const base = props.baselineRuns?.length ? props.baselineRuns[0]?.metrics?.[metric.key] : null
    const delta =
      value !== undefined && value !== null && base !== undefined && base !== null
        ? Number(value) - Number(base)
        : null
    let deltaText = ''
    if (delta !== null && Number.isFinite(delta)) {
      const sign = delta > 0 ? '+' : ''
      deltaText = metric.count
        ? `${sign}${Math.round(delta)}`
        : metric.percent
          ? `${sign}${(delta * 100).toFixed(1)}pp`
          : `${sign}${delta.toFixed(2)}`
      if (Math.abs(delta) < 1e-9) deltaText = '±0'
    }
    return { ...metric, value, delta, deltaText }
  }),
)

function metricValue(metric: { key: string; percent?: boolean; count?: boolean; value: any }) {
  if (metric.value === undefined || metric.value === null) return '—'
  if (metric.count) return String(metric.value)
  return metric.percent ? pct(metric.value) : num(metric.value)
}

function runTone(metric: { value: any }) {
  const value = Number(metric.value)
  return Number.isFinite(value) && value < 0 ? 'neg' : ''
}

const BASELINE_COLORS = ['#f59e0b', '#8b5cf6', '#14b8a6']

const chartBaselines = computed(() => {
  // The legend stays compact: the version, numbered when it repeats.
  const seen = new Map<string, number>()
  return props.baselineRuns.map((run, index) => {
    const base = run.source_version ? `v${run.source_version}` : `#${index + 1}`
    const count = (seen.get(base) || 0) + 1
    seen.set(base, count)
    return {
      label: count > 1 ? `${base}.${count}` : base,
      points: props.baselineEquities[index] || [],
    }
  })
})

/** Runs can start on different days; the chart clips to the shared window. */
const windowHint = computed(() => {
  if (!props.baselineRuns.length || !props.selectedRun?.start_date) return ''
  const starts = [props.selectedRun, ...props.baselineRuns]
    .map(run => String(run?.start_date || '').slice(0, 10))
    .filter(Boolean)
  const ends = [props.selectedRun, ...props.baselineRuns]
    .map(run => String(run?.end_date || '').slice(0, 10))
    .filter(Boolean)
  if (!starts.length || !ends.length) return ''
  const start = [...starts].sort().at(-1)
  const end = [...ends].sort()[0]
  if (!start || !end || start >= end) return ''
  const ownStart = String(props.selectedRun.start_date || '').slice(0, 10)
  const ownEnd = String(props.selectedRun.end_date || '').slice(0, 10)
  if (start === ownStart && end === ownEnd) return ''
  return t('Aligned to {start} → {end}', { start, end })
})

/** The parameter combination behind the selected run, when it came from a sweep. */
const runParams = computed(() => {
  const params = (props.selectedRun as any)?.params || {}
  return Object.entries(params)
    .filter(([key]) => !['batch_id', 'grid', 'instance_id'].includes(key))
    .map(([key, value]) => `${key.replace(/^params\./, '')}=${value}`)
    .join(' · ')
})

/** The canvas answers "did the last change help?" first; the rest of the run
   list and the parameter surface are one click away. */
const showAllMetrics = ref(false)
const visibleMetrics = computed(() =>
  showAllMetrics.value ? metricRows.value : metricRows.value.slice(0, 6),
)
const failedRuns = computed(() => props.runs.filter((run: any) => run.status === 'failed'))
const completedCount = computed(
  () => props.runs.filter((run: any) => run.status === 'completed').length,
)

const instanceList = computed<any[]>(() => props.instances || [])
const runningInstances = computed(
  () => instanceList.value.filter((item: any) => item.status === 'running').length,
)

/** Why this version exists — the note the assistant wrote when it saved it. */
const versionNote = computed(() => {
  const version = Number((props.selectedRun as any)?.source_version || 0)
  if (!version) return ''
  return String(props.versions.find((item: any) => Number(item.version) === version)?.note || '')
})

function when(value: string | null | undefined) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function scheduleLabel(manifest: any): string {
  const schedules = manifest?.schedules || []
  return schedules.length ? schedules.map((item: any) => t(item.kind)).join(', ') : 'handle_data'
}

function inputsLabel(manifest: any): string {
  const parts = [
    ...(manifest?.indicators || []).map((item: any) => item.key),
    ...(manifest?.factors || []),
    ...(manifest?.pools || []).map((item: any) => `${item.id}${item.version ? `@v${item.version}` : ''}`),
  ]
  return parts.length ? parts.join(', ') : '—'
}
</script>

<template>
  <div class="research-canvas">
    <div class="research-grid">
    <section class="research-main">
      <div class="pane chart-pane">
        <div v-if="failedRuns.length" class="decision">
          <span class="decision-text">{{ t('{n} backtest runs failed', { n: failedRuns.length }) }}</span>
          <button class="link-btn" @click="emit('tab', 'backtest')">{{ t('Review them') }} ›</button>
        </div>
        <div class="detail-head compare-head">
          <div class="compare-pickers">
            <div v-if="baselineRuns.length" class="baseline-chips">
              <span
                v-for="(run, index) in baselineRuns"
                :key="run.run_id"
                class="baseline-chip"
                :style="{ borderColor: BASELINE_COLORS[index % BASELINE_COLORS.length] }"
              >
                <span class="baseline-dot" :style="{ background: BASELINE_COLORS[index % BASELINE_COLORS.length] }"></span>
                {{ runLabel(run) }}
                <button
                  class="baseline-remove"
                  :title="t('Remove from the comparison')"
                  @click="emit('toggleBaseline', run.run_id)"
                >×</button>
              </span>
            </div>
            <span v-else class="sub compare-hint">
              {{ t('Shift-click a run or a version row to add it to the comparison') }}
            </span>
          </div>
          <div class="compare-actions">
            <button class="btn btn-xs" @click="emit('tab', 'backtest')">{{ t('All backtests') }}</button>
            <button class="btn btn-xs btn-primary" :disabled="backtestBusy" @click="emit('run')">
              {{ backtestBusy ? t('Queueing…') : t('Run backtest') }}
            </button>
          </div>
        </div>

        <template v-if="selectedRun">
          <div class="sub compare-meta">
            {{ selectedRun.name || selectedRun.run_id }}
            <template v-if="selectedRun.start_date"> · {{ selectedRun.start_date }} → {{ selectedRun.end_date }}</template>
            <template v-if="windowHint"> · {{ windowHint }}</template>
            <span class="compare-facts">
              {{ strategy.market }} / {{ strategy.universe }} · {{ strategy.interval }}
              <template v-if="runParams"> · {{ runParams }}</template>
            </span>
          </div>
          <div v-if="versionNote" class="compare-note sub" :title="versionNote">{{ versionNote }}</div>
          <RunAnalytics
            :points="selectedEquity"
            :baselines="chartBaselines"
            :metrics="selectedMetrics"
            :market="(selectedRun as any).market || strategy.market"
            :show-benchmark="!baselineRuns.length"
            :height="300"
          />
          <div class="run-metrics">
            <span v-if="baselineRuns.length" class="run-metrics-note">
              {{ t('Δ vs {name}', { name: chartBaselines[0]?.label }) }}
            </span>
            <div v-for="metric in visibleMetrics" :key="metric.key" class="run-metric">
              <span class="run-metric-label">{{ t(metric.label) }}</span>
              <span class="run-metric-value" :class="runTone(metric)">{{ metricValue(metric) }}</span>
              <span
                v-if="metric.deltaText"
                class="run-metric-delta"
                :class="metric.neutral ? 'muted' : metric.delta !== null && metric.delta < 0 ? 'neg' : 'pos'"
              >{{ metric.deltaText }}</span>
            </div>
            <button
              v-if="metricRows.length > 6"
              class="metric-toggle"
              @click="showAllMetrics = !showAllMetrics"
            >{{ showAllMetrics ? t('Fewer metrics') : `+${metricRows.length - 6}` }}</button>
          </div>
        </template>

        <div v-else class="empty-overview">
          <h4>{{ t('No backtests yet.') }}</h4>
          <p class="sub">
            {{ t('Run a backtest from the header, or ask the assistant to write and run one — the comparison shows up here.') }}
          </p>
        </div>
      </div>

    </section>

    <aside class="research-side">
      <div class="pane versions-pane">
        <VersionTable
          compact
          :runs="runs"
          :versions="versions"
          :selected-run-id="selectedRunId"
          :baseline-run-ids="baselineRunIds"
          @select-run="emit('selectRun', $event)"
          @toggle-run="emit('toggleBaseline', $event)"
        />
      </div>

      <details class="pane research-pane">
        <summary class="side-more-summary">
          <span>{{ t('Parameter research') }}</span>
          <span class="sub">{{ t('{n} batches', { n: batches.length }) }}</span>
        </summary>
        <BatchResearch
        class="research-inner"
        :batches="batches"
        :version="version"
        :latest-version="latestVersion"
        :selected-batch-id="selectedBatchId"
        :detail="batchDetail"
        :loading="batchLoading"
        @select-batch="emit('selectBatch', $event)"
        @select-run="emit('selectRun', $event)"
        @compare-top="emit('compareRuns', $event)"
        @sweep="emit('sweep')"
        />
      </details>

      <div class="pane entry-pane">
        <button class="entry" @click="emit('tab', 'backtest')">
          <span class="entry-label">{{ t('Run details') }}</span>
          <span class="entry-meta sub">{{ t('{n} runs', { n: completedCount }) }}</span>
          <span class="entry-go">›</span>
        </button>
        <button class="entry" @click="emit('tab', 'code')">
          <span class="entry-label">{{ t('Source code') }}</span>
          <span class="entry-meta sub">
            <template v-if="versions.length">v{{ versions[0].version }}</template>
            <template v-else>{{ t('No versions yet.') }}</template>
          </span>
          <span class="entry-go">›</span>
        </button>
        <button class="entry" @click="emit('tab', 'instances')">
          <span class="entry-label">{{ t('Deployments') }}</span>
          <span class="entry-meta sub">
            {{ t('{running} running / {total} total', {
              running: runningInstances,
              total: instanceList.length,
            }) }}
          </span>
          <span class="entry-go">›</span>
        </button>
      </div>

      <details class="pane more-pane">
        <summary class="side-more-summary">
          <span>{{ t('Configuration, holdings and activity') }}</span>
          <span class="sub">{{ t('{n} entries', { n: logs.length }) }}</span>
        </summary>
        <div class="side-more-body">
          <div class="side-section-head">
            <h5>
              {{ t('Current configuration') }}
              <span v-if="versions.length" class="badge gray">v{{ versions[0].version }}</span>
            </h5>
            <div class="config-buttons">
              <button class="btn btn-xs" @click="emit('edit')">{{ t('Edit') }}</button>
              <button class="btn btn-xs config-delete" @click="emit('delete')">{{ t('Delete') }}</button>
            </div>
          </div>
          <dl class="spec-grid compact">
            <div v-if="strategy.engine === 'code'">
              <dt>{{ t('Engine') }}</dt><dd><span class="badge purple">{{ t('Python code') }}</span></dd>
            </div>
            <div v-else-if="strategy.engine === 'expression'">
              <dt>{{ t('Expression') }}</dt><dd class="mono">{{ strategy.expression }}</dd>
            </div>
            <div v-else>
              <dt>{{ t('Factor pool') }}</dt>
              <dd class="mono">
                {{ strategy.factor_pool_id || '—' }}
                <span v-if="strategy.factor_pool_version"> · v{{ strategy.factor_pool_version }}</span>
              </dd>
            </div>
            <div><dt>{{ t('Market') }}</dt><dd>{{ strategy.market }}</dd></div>
            <div><dt>{{ t('Benchmark') }}</dt><dd class="mono">{{ strategy.benchmark || t('equal-weight universe') }}</dd></div>
            <div><dt>{{ t('Universe') }}</dt><dd>{{ strategy.engine === 'code' ? t('{n} names', { n: (strategy.manifest as any)?.universe?.length || 0 }) : strategy.universe }}</dd></div>
            <div><dt>{{ t('Interval') }}</dt><dd>{{ strategy.interval }}</dd></div>
            <div><dt>{{ t('Rebalance') }}</dt><dd>{{ t(strategy.rebalance) }}</dd></div>
            <div v-if="strategy.engine === 'code'"><dt>{{ t('Benchmark') }}</dt><dd>{{ (strategy.manifest as any)?.benchmark || '—' }}</dd></div>
            <div v-else><dt>{{ t('Selection') }}</dt><dd>{{ strategy.selection?.mode === 'quantile' ? t('quantile {value}', { value: pct(strategy.selection?.quantile) }) : t('top {n}', { n: strategy.selection?.top_n }) }}</dd></div>
            <div><dt>{{ t('Weighting') }}</dt><dd>{{ t(strategy.weighting) }}</dd></div>
            <div v-if="strategy.engine === 'code'"><dt>{{ t('Warmup') }}</dt><dd>{{ (strategy.manifest as any)?.warmup ?? '—' }}</dd></div>
            <div v-else><dt>{{ t('Direction') }}</dt><dd>{{ strategy.direction === 'lower_is_long' ? t('lower is long') : t('higher is long') }}</dd></div>
            <div v-if="strategy.engine === 'code'"><dt>{{ t('Schedules') }}</dt><dd>{{ scheduleLabel(strategy.manifest) }}</dd></div>
            <div v-if="strategy.engine === 'code'"><dt>{{ t('Inputs') }}</dt><dd class="mono">{{ inputsLabel(strategy.manifest) }}</dd></div>
            <div v-else><dt>{{ t('Max weight') }}</dt><dd>{{ pct(strategy.constraints?.max_weight) }}</dd></div>
            <div><dt>{{ t('Commission') }}</dt><dd>{{ strategy.cost_model?.commission_bps }} bps</dd></div>
            <div><dt>{{ t('Slippage') }}</dt><dd>{{ strategy.cost_model?.slippage_bps }} bps</dd></div>
            <div><dt>{{ t('Stamp duty') }}</dt><dd>{{ strategy.cost_model?.stamp_duty_bps }} bps</dd></div>
          </dl>
          <div class="config-actions">
            <button class="link-btn" :disabled="previewing" @click="emit('preview')">
              {{ previewing ? t('Evaluating…') : t('Preview holdings') }}
            </button>
            <button class="link-btn" @click="emit('sweep')">{{ t('Parameter sweep') }}</button>
          </div>

          <div v-if="preview" id="preview-holdings" class="side-section">
            <div class="side-section-head">
              <h5>{{ t('Latest holdings') }}</h5>
              <span class="sub">{{ preview.latest_date || '—' }} · {{ t('{n} names', { n: preview.latest_holdings?.length || 0 }) }}</span>
            </div>
            <div class="table-scroll side-table">
              <table class="af">
                <thead><tr><th>{{ t('Instrument') }}</th><th class="num">{{ t('Weight') }}</th></tr></thead>
                <tbody>
                  <tr v-for="h in preview.latest_holdings" :key="h.ts_code">
                    <td class="mono">{{ h.ts_code }}</td>
                    <td class="num">{{ pct(h.weight) }}</td>
                  </tr>
                  <tr v-if="!preview.latest_holdings.length"><td colspan="2" class="empty">{{ t('No names strategy.') }}</td></tr>
                </tbody>
              </table>
            </div>
          </div>

          <div class="side-section">
            <div class="side-section-head">
              <h5>{{ t('Activity') }}</h5>
              <span class="sub">{{ t('{n} entries', { n: logs.length }) }}</span>
            </div>
            <div v-if="logs.length" class="table-scroll side-table">
              <table class="af">
                <thead>
                  <tr>
                    <th>{{ t('Time') }}</th>
                    <th>{{ t('Level') }}</th>
                    <th>{{ t('Message') }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="item in logs" :key="item.id">
                    <td class="mono">{{ when(item.created_at) }}</td>
                    <td><span class="badge" :class="item.level === 'error' ? 'red' : item.level === 'warning' ? 'amber' : 'gray'">{{ item.level }}</span></td>
                    <td>{{ item.message }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div v-else class="empty-inline">{{ t('No activity yet.') }}</div>
          </div>
        </div>
      </details>
    </aside>

    </div>
  </div>
</template>

<style scoped>
.research-canvas {
  display: flex;
  flex: 1;
  min-height: 0;
  min-width: 0;
  container-type: inline-size;
}
/* No cards in the canvas: panes sit on the page and are separated by a
   dashed rule, the way a research notebook reads. */
.research-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(300px, 360px);
  gap: 0 20px;
  flex: 1;
  min-width: 0;
  min-height: 0;
}
.research-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}
.research-side {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: auto;
}
.pane {
  padding: 10px 0 12px;
  border-bottom: 1px dashed var(--border);
  min-width: 0;
}
.research-main > .pane:last-child,
.research-side > .pane:last-child { border-bottom: none; padding-bottom: 0; }
.research-main > .pane:first-child,
.research-side > .pane:first-child { padding-top: 0; }

.chart-pane {
  flex: none;
  display: flex;
  flex-direction: column;
}
.chart-pane h4 { margin: 0; font-size: 13px; }
.runs-pane {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.runs-pane :deep(.run-table-card) { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.runs-pane :deep(.run-table-scroll) { max-height: none; flex: 1; min-height: 0; }
.research-pane { flex: none; min-height: 0; overflow: auto; padding-top: 0; }
.research-pane > summary { padding: 8px 0; }
.research-pane[open] > summary { border-bottom: 1px dashed var(--border); margin-bottom: 8px; }
.research-inner { display: block; }
/* The summary is the title; the card keeps its controls below it. */
.research-pane :deep(.research-title) { display: none; }
.compare-head { align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 2px; }
.decision {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  padding: 4px 8px;
  border: 1px solid color-mix(in srgb, var(--red) 35%, var(--border));
  border-radius: 6px;
  background: color-mix(in srgb, var(--red) 6%, transparent);
  font-size: 11px;
}
.decision-text { color: var(--text); }
.decision .link-btn { margin-left: auto; color: var(--red); }
.metric-toggle {
  align-self: center;
  border: none;
  background: transparent;
  color: var(--text2);
  font-size: 10px;
  cursor: pointer;
  padding: 0 2px;
}
.metric-toggle:hover { color: var(--text); }
.compare-actions { margin-left: auto; display: flex; align-items: center; gap: 6px; }
.compare-pickers { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0; }
.compare-hint { font-size: 10px; }
.compare-meta {
  margin: 0 0 4px;
  font-size: 10.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.compare-note {
  margin: 0 0 4px;
  font-size: 10.5px;
  color: var(--text2);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.compare-facts { display: block; font-size: 10px; color: var(--text2); overflow: hidden; text-overflow: ellipsis; }

.run-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 16px;
  margin-top: 6px;
  padding-top: 6px;
  border-top: 1px dashed var(--border);
}
.run-metrics-note { font-size: 9.5px; color: var(--text2); letter-spacing: 0.03em; }
.run-metric { display: flex; align-items: baseline; gap: 4px; min-width: 0; }
.run-metric-label {
  font-size: 9px;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--text2);
}
.run-metric-value { font-size: 12px; font-weight: 600; color: var(--text); }
.run-metric-value.neg { color: var(--red); }
.run-metric-delta { font-size: 9.5px; font-weight: 500; }
.run-metric-delta.pos { color: var(--green); }
.run-metric-delta.neg { color: var(--red); }
.run-metric-delta.muted { color: var(--text2); }

.baseline-chips { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.baseline-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 240px;
  padding: 2px 5px 2px 7px;
  border: 1px solid var(--border);
  border-radius: 999px;
  font-size: 10px;
  color: var(--text);
  background: var(--card);
}
.baseline-dot { width: 6px; height: 6px; border-radius: 50%; flex: none; }
.baseline-remove {
  border: none;
  background: transparent;
  color: var(--text2);
  font-size: 12px;
  line-height: 1;
  cursor: pointer;
  padding: 0 2px;
}
.baseline-remove:hover { color: var(--text); }

.empty-overview { padding: 24px 4px; }
.empty-overview h4 { margin-bottom: 4px; font-size: 13px; }

.versions-pane { flex: none; }
/* The side column is narrow: one row of controls, not two. */
.research-pane :deep(.research-head) { gap: 6px; }
.research-pane :deep(.research-select) { max-width: 108px; height: 23px; font-size: 10.5px; }
.research-pane :deep(.research-controls) { gap: 4px; }
.more-pane { flex: none; }
.entry-pane { display: flex; flex-direction: column; gap: 2px; flex: none; }
.entry {
  display: flex;
  align-items: baseline;
  gap: 8px;
  width: 100%;
  padding: 4px 0;
  border: none;
  background: transparent;
  color: var(--text);
  font-size: 12px;
  text-align: left;
  cursor: pointer;
}
.entry:hover .entry-label { color: var(--primary); }
.entry-label { font-weight: 600; }
.entry-meta { margin-left: auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.entry-go { color: var(--text2); font-size: 13px; }
.side-more-summary {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
  cursor: pointer;
  list-style: none;
}
.side-more-summary::-webkit-details-marker { display: none; }
.side-more-summary::before {
  content: '▸';
  font-size: 9px;
  color: var(--text2);
  transition: transform 0.15s;
}
.more-pane[open] .side-more-summary::before { transform: rotate(90deg); }
.side-more-body { display: flex; flex-direction: column; gap: 10px; margin-top: 8px; }
.side-section-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.side-section-head h5 { margin: 0; font-size: 11px; font-weight: 600; }
.config-buttons { display: flex; align-items: center; gap: 4px; }
.config-delete:hover { color: var(--red); border-color: var(--red); }
.config-actions { display: flex; align-items: center; gap: 12px; }
.link-btn {
  border: none;
  background: transparent;
  padding: 0;
  color: var(--text2);
  font-size: 11px;
  cursor: pointer;
}
.link-btn:hover { color: var(--primary); }
.side-section { display: flex; flex-direction: column; gap: 4px; }
.side-table { max-height: 220px; overflow: auto; }
.spec-grid { display: grid; gap: 6px 14px; }
.spec-grid.compact { grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); }
.spec-grid dt { font-size: 9px; text-transform: uppercase; color: var(--text2); }
.spec-grid dd { margin: 2px 0 0; font-size: 11.5px; }

@container (max-width: 640px) {
  /* The grid must not have a definite height here, or its auto rows would be
     stretched and the panes would overlap; the canvas scrolls instead. */
  .research-grid {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: none;
    grid-auto-rows: max-content;
    width: 100%;
    overflow: auto;
    align-content: start;
    gap: 0;
  }
  /* One column: nothing has to fill a height, so leave the flex chain and let
     every pane take its content height. */
  .research-main,
  .research-side,
  .runs-pane { display: block; overflow: visible; }
  .runs-pane :deep(.run-table-card) { display: block; flex: none; }
  .runs-pane :deep(.run-table-scroll) { flex: none; max-height: 320px; }
  /* No definite height to fill here, so the pane keeps its own size. */
}
</style>
