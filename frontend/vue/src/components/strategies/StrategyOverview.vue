<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { t } from '../../i18n'
import EquityCurveChart from '../charts/EquityCurveChart.vue'
import StrategyRunTable from './StrategyRunTable.vue'
import BatchResearch from './BatchResearch.vue'
import RunStability from './RunStability.vue'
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
}>()

const emit = defineEmits<{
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

/** Runs and sweeps belong to the selected version; "all versions" is an escape hatch. */
const selectedVersion = computed(() =>
  Number((props.selectedRun as any)?.source_version || props.version || 0),
)
const scopeAll = ref(false)
watch(selectedVersion, () => {
  scopeAll.value = false
})
const versionRuns = computed(() =>
  props.runs.filter(
    run => !selectedVersion.value || Number(run.source_version || 0) === selectedVersion.value,
  ),
)
const tableRuns = computed(() =>
  props.batchDetail?.runs?.length
    ? props.batchDetail.runs
    : scopeAll.value
      ? props.runs
      : versionRuns.value,
)
const tableParamKeys = computed<string[]>(() => props.batchDetail?.param_keys || [])
const tableScope = computed(() =>
  props.batchDetail
    ? props.batchDetail.label || props.batchDetail.batch_id
    : scopeAll.value
      ? t('All versions')
      : `v${selectedVersion.value || '—'}`,
)

/** The parameter combination behind the selected run, when it came from a sweep. */
const runParams = computed(() => {
  const params = (props.selectedRun as any)?.params || {}
  return Object.entries(params)
    .filter(([key]) => !['batch_id', 'grid', 'instance_id'].includes(key))
    .map(([key, value]) => `${key.replace(/^params\./, '')}=${value}`)
    .join(' · ')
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
            <div v-if="selectedRun" class="card overview-chart">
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
                </div>
                <button class="btn btn-xs" @click="emit('tab', 'backtest')">{{ t('All backtests') }}</button>
              </div>
              <VersionTable
                :runs="runs"
                :versions="versions"
                :selected-run-id="selectedRunId"
                :baseline-run-ids="baselineRunIds"
                @select-run="emit('selectRun', $event)"
                @toggle-run="emit('toggleBaseline', $event)"
              />

              <div class="sub compare-meta">
                {{ selectedRun.name || selectedRun.run_id }}
                <template v-if="selectedRun.start_date"> · {{ selectedRun.start_date }} → {{ selectedRun.end_date }}</template>
                <template v-if="windowHint"> · {{ windowHint }}</template>
                <span class="compare-facts">
                  {{ strategy.market }} / {{ strategy.universe }} · {{ strategy.interval }}
                  <template v-if="runParams"> · {{ runParams }}</template>
                </span>
              </div>
              <EquityCurveChart
                :points="selectedEquity"
                :baselines="chartBaselines"
                :show-benchmark="!baselineRuns.length"
                :height="250"
              />
              <div class="run-metrics">
                <span v-if="baselineRuns.length" class="run-metrics-note">
                  {{ t('Δ vs {name}', { name: chartBaselines[0]?.label }) }}
                </span>
                <div v-for="metric in metricRows" :key="metric.key" class="run-metric">
                  <span class="run-metric-label">{{ t(metric.label) }}</span>
                  <span class="run-metric-value" :class="runTone(metric)">{{ metricValue(metric) }}</span>
                  <span
                    v-if="metric.deltaText"
                    class="run-metric-delta"
                    :class="metric.neutral ? 'muted' : metric.delta !== null && metric.delta < 0 ? 'neg' : 'pos'"
                  >{{ metric.deltaText }}</span>
                </div>
              </div>
            </div>

            <RunStability
              v-if="selectedRun"
              :equity="selectedEquity"
              :metrics="selectedMetrics"
              :market="(selectedRun as any).market || strategy.market"
              :run-name="runLabel(selectedRun)"
            />

            <BatchResearch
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

            <div v-if="!selectedRun" class="card overview-chart empty-overview">
              <h4>{{ t('No backtests yet.') }}</h4>
              <p class="sub">
                {{ t('Run a backtest from the header, or ask the assistant to write and run one — the comparison shows up here.') }}
              </p>
            </div>

            <StrategyRunTable
              :runs="tableRuns"
              :selected-run-id="selectedRunId"
              :baseline-run-ids="baselineRunIds"
              :param-keys="tableParamKeys"
              :scope-label="tableScope"
              :all-versions="scopeAll"
              @select-run="emit('selectRun', $event)"
              @toggle-baseline="emit('toggleBaseline', $event)"
              @toggle-scope="scopeAll = !scopeAll"
            />

            <div class="overview-stack">
                <div class="card overview-card">
                  <div class="detail-head">
                    <div>
                      <h4>
                        {{ t('Current configuration') }}
                        <span v-if="versions.length" class="badge gray">v{{ versions[0].version }}</span>
                      </h4>
                      <span class="sub">{{ strategy.engine === 'code' ? t('Python code') : strategy.engine === 'pool' ? t('Factor pool') : t('Factor expression') }}</span>
                    </div>
                    <button class="btn btn-xs" @click="emit('edit')">{{ t('Edit') }}</button>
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
                  <div v-if="strategy.engine === 'code'" class="mono sub" style="margin-top:8px">
                    {{ t('Code hash') }} · {{ (strategy.code_hash || '').slice(0, 18) }}…
                  </div>
                </div>

                <div v-if="preview" id="preview-holdings" class="card overview-card">
                  <div class="detail-head">
                    <div>
                      <h4>{{ t('Latest holdings') }}</h4>
                      <span class="sub">{{ preview.dates?.[0] || '—' }} → {{ preview.latest_date || '—' }} · {{ t('{n} names', { n: preview.latest_holdings?.length || 0 }) }}</span>
                    </div>
                  </div>
                  <div class="table-scroll">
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

                <details class="card overview-card activity-card">
                  <summary class="activity-summary">
                    <span>{{ t('Activity') }}</span>
                    <span class="sub">{{ t('{n} entries', { n: logs.length }) }}</span>
                  </summary>
                  <div v-if="logs.length" class="table-scroll activity-table">
                    <table class="af">
                      <thead>
                        <tr>
                          <th>{{ t('Time') }}</th>
                          <th>{{ t('Scope') }}</th>
                          <th>{{ t('Level') }}</th>
                          <th>{{ t('Message') }}</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr v-for="item in logs" :key="item.id">
                          <td class="mono">{{ when(item.created_at) }}</td>
                          <td>{{ item.scope }}</td>
                          <td><span class="badge" :class="item.level === 'error' ? 'red' : item.level === 'warning' ? 'amber' : 'gray'">{{ item.level }}</span></td>
                          <td>{{ item.message }}</td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                  <div v-else class="empty-inline">{{ t('No activity yet.') }}</div>
                </details>
            </div>
          
</template>

<style scoped>
.overview-chart { padding: 12px; }
.overview-chart .detail-head { margin-bottom: 4px; }
.compare-head {
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 10px;
}
.compare-head > .btn { margin-left: auto; }
.compare-pickers {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  flex-wrap: wrap;
  min-width: 0;
}
.compare-meta {
  margin: 2px 0 6px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.compare-facts {
  display: block;
  font-size: 10px;
  color: var(--text2);
  overflow: hidden;
  text-overflow: ellipsis;
}
.run-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 22px;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--border);
}
.run-metrics-note {
  font-size: 9.5px;
  color: var(--text2);
  letter-spacing: 0.03em;
}
.run-metric {
  display: flex;
  align-items: baseline;
  gap: 5px;
  min-width: 0;
}
.run-metric-label {
  font-size: 9.5px;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--text2);
}
.run-metric-value {
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}
.run-metric-value.neg { color: var(--red); }
.run-metric-delta {
  font-size: 10px;
  font-weight: 500;
}
.run-metric-delta.pos { color: var(--green); }
.run-metric-delta.neg { color: var(--red); }
.run-metric-delta.muted { color: var(--text2); }
.baseline-chips { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.baseline-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 260px;
  padding: 3px 5px 3px 7px;
  border: 1px solid var(--border);
  border-radius: 999px;
  font-size: 10.5px;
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
.run-chip-more { min-width: 0; align-items: center; justify-content: center; font-size: 10px; color: var(--text2); }
.run-chip-label {
  max-width: 100%;
  font-size: 9px;
  color: var(--text2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.overview-stack { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.overview-card { padding: 12px; }
.overview-card h4 { font-size: 13px; margin: 0; }
.spec-grid { display: grid; gap: 8px 14px; }
.spec-grid.compact { grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); }
.spec-grid dt { font-size: 9px; text-transform: uppercase; color: var(--text2); }
.spec-grid dd { margin: 2px 0 0; font-size: 12px; }
.empty-overview { padding: 20px; }
.empty-overview h4 { margin-bottom: 4px; font-size: 13px; }
.activity-card { padding: 12px; }
.activity-summary {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
  cursor: pointer;
  list-style: none;
}
.activity-summary::-webkit-details-marker { display: none; }
.activity-summary::before {
  content: '▸';
  font-size: 10px;
  color: var(--text2);
  transition: transform 0.15s;
}
.activity-card[open] .activity-summary::before { transform: rotate(90deg); }
.activity-table { margin-top: 8px; max-height: 260px; overflow: auto; }
</style>
