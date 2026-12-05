<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { t } from '../../i18n'
import RunAnalytics from './RunAnalytics.vue'
import StrategyIndex from './StrategyIndex.vue'
import StrategySourceTab from './StrategySourceTab.vue'
import BatchResearch from './BatchResearch.vue'
import StrategyInstancesTab from './StrategyInstancesTab.vue'
import type { StrategyRow } from '../../services/strategies'

const props = defineProps<{
  strategy: StrategyRow
  versions: any[]
  runs: any[]
  /** Every batch, for the index tree. */
  batches: any[]
  /** Batches of the selected version, for the research selector. */
  versionBatches?: any[]
  instances?: any[]
  accounts?: any[]
  instanceForm: any
  focusInstance?: string
  createInstance: () => void
  backtestInstance: (instance: any) => void
  openTradingInstance: (instance: any) => void
  selectedRun: any
  selectedMetrics: Record<string, any>
  selectedEquity: any[]
  selectedRunId: string
  baselineRuns: any[]
  baselineEquities: any[][]
  baselineRunIds: string[]
  viewingVersion?: any
  selectedBatchId: string
  batchDetail: any | null
  batchLoading: boolean
  version: number
  latestVersion: number
  logs: any[]
  strategies?: any[]
  selectedStrategyId?: string
  preview: any
  previewing?: boolean
  backtestBusy?: boolean
}>()

const emit = defineEmits<{
  selectRun: [runId: string]
  toggleBaseline: [runId: string]
  viewVersion: [version: number]
  restoreVersion: [version: number]
  contract: []
  selectBatch: [batchId: string]
  compareRuns: [runIds: string[]]
  sweep: []
  edit: []
  delete: []
  preview: []
  run: []
  tab: [tab: string]
  selectStrategy: [id: string]
  createStrategy: []
}>()

type Detail = 'project' | 'run' | 'version' | 'batch' | 'deploy'
const detail = ref<Detail>('run')

const selectedObject = computed(() => {
  if (detail.value === 'project') return 'project'
  if (detail.value === 'version') return `version:${props.viewingVersion?.version ?? ''}`
  if (detail.value === 'batch') return `batch:${props.selectedBatchId}`
  if (detail.value === 'deploy') return 'deploy'
  return `run:${props.selectedRunId}`
})

function select(kind: string, id: string) {
  if (kind === 'backtests') {
    emit('tab', 'backtest')
    return
  }
  if (kind === 'project') {
    detail.value = 'project'
    return
  }
  if (kind === 'run') {
    detail.value = 'run'
    emit('selectRun', id)
    return
  }
  if (kind === 'version') {
    detail.value = 'version'
    emit('viewVersion', Number(id))
    return
  }
  if (kind === 'batch') {
    detail.value = 'batch'
    emit('selectBatch', id)
    return
  }
  if (kind === 'deploy') detail.value = 'deploy'
}

// A link (?version= / ?batch=) opens the object it names.
watch(
  () => props.viewingVersion?.version,
  (value) => {
    if (value) detail.value = 'version'
  },
  { immediate: true },
)
watch(
  () => props.selectedBatchId,
  (value) => {
    if (value && detail.value !== 'version') detail.value = 'batch'
  },
  { immediate: true },
)

// ── Comparison (selected run) ────────────────────────────────────────────
const showAllMetrics = ref(false)
const failedRuns = computed(() => props.runs.filter((run: any) => run.status === 'failed'))

const METRICS: Array<{
  key: string
  label: string
  percent?: boolean
  count?: boolean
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

const visibleMetrics = computed(() =>
  showAllMetrics.value ? metricRows.value : metricRows.value.slice(0, 6),
)

function metricValue(metric: { percent?: boolean; count?: boolean; value: any }) {
  if (metric.value === undefined || metric.value === null) return '—'
  if (metric.count) return String(metric.value)
  return metric.percent ? `${(Number(metric.value) * 100).toFixed(2)}%` : Number(metric.value).toFixed(2)
}

function runTone(metric: { value: any }) {
  const value = Number(metric.value)
  return Number.isFinite(value) && value < 0 ? 'neg' : ''
}

const BASELINE_COLORS = ['#f59e0b', '#8b5cf6', '#14b8a6']

const chartBaselines = computed(() => {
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

function runLabel(run: any) {
  return `${run.source_version ? `v${run.source_version} · ` : ''}${run.name || run.run_id}`
}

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

const runParams = computed(() => {
  const params = (props.selectedRun as any)?.params || {}
  return Object.entries(params)
    .filter(([key]) => !['batch_id', 'grid', 'instance_id'].includes(key))
    .map(([key, value]) => `${key.replace(/^params\./, '')}=${value}`)
    .join(' · ')
})

const versionNote = computed(() => {
  const version = Number((props.selectedRun as any)?.source_version || 0)
  if (!version) return ''
  return String(props.versions.find((item: any) => Number(item.version) === version)?.note || '')
})

// ── Project detail ───────────────────────────────────────────────────────
function pct(value: number | null | undefined) {
  return value === undefined || value === null ? '—' : `${(value * 100).toFixed(2)}%`
}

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
  <div class="canvas-page">
    <StrategyIndex
      class="canvas-index"
      :strategies="strategies || []"
      :selected-strategy-id="selectedStrategyId || ''"
      @select-strategy="emit('selectStrategy', $event)"
      @create-strategy="emit('createStrategy')"
      :versions="versions"
      :runs="runs"
      :batches="batches"
      :instances="instances"
      :selected-object="selectedObject"
      @select="select"
    />

    <section class="canvas-detail">
      <template v-if="detail === 'run'">
        <div v-if="failedRuns.length" class="decision">
          <span>{{ t('{n} backtest runs failed', { n: failedRuns.length }) }}</span>
          <button class="link-btn" @click="emit('tab', 'backtest')">{{ t('Review them') }} ›</button>
        </div>

        <template v-if="selectedRun">
          <header class="obj-head">
            <div class="obj-title">
              <span class="obj-kind">{{ t('Backtest') }}</span>
              <h4>{{ selectedRun.name || selectedRun.run_id }}</h4>
              <span class="sub">{{ selectedRun.start_date }} → {{ selectedRun.end_date }}</span>
              <span v-if="windowHint" class="sub">· {{ windowHint }}</span>
            </div>
            <div class="obj-actions">
              <button class="btn btn-xs" @click="emit('tab', 'backtest')">{{ t('All backtests') }}</button>
              <button class="btn btn-xs btn-primary" :disabled="backtestBusy" @click="emit('run')">
                {{ backtestBusy ? t('Queueing…') : t('Run backtest') }}
              </button>
            </div>
          </header>

          <div class="obj-meta sub">
            {{ strategy.market }} / {{ strategy.universe }} · {{ strategy.interval }}
            <template v-if="runParams"> · {{ runParams }}</template>
          </div>
          <div v-if="versionNote" class="obj-note sub" :title="versionNote">{{ versionNote }}</div>

          <div v-if="baselineRuns.length" class="baseline-chips">
            <span
              v-for="(run, index) in baselineRuns"
              :key="run.run_id"
              class="baseline-chip"
              :style="{ borderColor: BASELINE_COLORS[index % BASELINE_COLORS.length] }"
            >
              <span class="baseline-dot" :style="{ background: BASELINE_COLORS[index % BASELINE_COLORS.length] }"></span>
              {{ runLabel(run) }}
              <button class="baseline-remove" :title="t('Remove from the comparison')" @click="emit('toggleBaseline', run.run_id)">×</button>
            </span>
          </div>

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
            <button v-if="metricRows.length > 6" class="metric-toggle" @click="showAllMetrics = !showAllMetrics">
              {{ showAllMetrics ? t('Fewer metrics') : `+${metricRows.length - 6}` }}
            </button>
          </div>
        </template>
        <div v-else class="empty-detail">
          <h4>{{ t('No backtests yet.') }}</h4>
          <p class="sub">{{ t('Run a backtest from the header, or ask the assistant to write and run one — the comparison shows up here.') }}</p>
        </div>
      </template>

      <template v-else-if="detail === 'version'">
        <StrategySourceTab
          embedded
          :strategy="strategy"
          :runs="runs"
          :versions="versions"
          :viewing-version="viewingVersion"
          @view="emit('viewVersion', Number($event.version))"
          @restore="emit('restoreVersion', $event)"
          @close="emit('viewVersion', 0)"
          @contract="emit('contract')"
        />
      </template>

      <template v-else-if="detail === 'batch'">
        <BatchResearch
          :batches="versionBatches || batches"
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
      </template>

      <template v-else-if="detail === 'deploy'">
        <StrategyInstancesTab
          :instance-form="instanceForm"
          :accounts="accounts || []"
          :instances="instances || []"
          :versions="versions"
          :focus-instance="focusInstance || ''"
          :create-instance="createInstance"
          :backtest="backtestInstance"
          :open-trading="openTradingInstance"
        />
      </template>

      <template v-else>
        <header class="obj-head">
          <div class="obj-title">
            <span class="obj-kind">{{ t('Project') }}</span>
            <h4>{{ strategy.strategy_name }}</h4>
            <span class="sub">{{ t('{n} runs', { n: runs.length }) }} · {{ versions.length }} {{ t('Versions') }}</span>
          </div>
          <div class="obj-actions">
            <button class="btn btn-xs" @click="emit('edit')">{{ t('Edit') }}</button>
          </div>
        </header>

        <div v-if="failedRuns.length" class="decision">
          <span>{{ t('{n} backtest runs failed', { n: failedRuns.length }) }}</span>
          <button class="link-btn" @click="emit('tab', 'backtest')">{{ t('Review them') }} ›</button>
        </div>

        <dl class="spec-grid compact">
          <div v-if="strategy.engine === 'code'"><dt>{{ t('Engine') }}</dt><dd><span class="badge purple">{{ t('Python code') }}</span></dd></div>
          <div v-else-if="strategy.engine === 'expression'"><dt>{{ t('Expression') }}</dt><dd class="mono">{{ strategy.expression }}</dd></div>
          <div v-else><dt>{{ t('Factor pool') }}</dt><dd class="mono">{{ strategy.factor_pool_id || '—' }} <span v-if="strategy.factor_pool_version">· v{{ strategy.factor_pool_version }}</span></dd></div>
          <div><dt>{{ t('Market') }}</dt><dd>{{ strategy.market }}</dd></div>
          <div><dt>{{ t('Benchmark') }}</dt><dd class="mono">{{ strategy.benchmark || t('equal-weight universe') }}</dd></div>
          <div><dt>{{ t('Universe') }}</dt><dd>{{ strategy.engine === 'code' ? t('{n} names', { n: (strategy.manifest as any)?.universe?.length || 0 }) : strategy.universe }}</dd></div>
          <div><dt>{{ t('Interval') }}</dt><dd>{{ strategy.interval }}</dd></div>
          <div><dt>{{ t('Rebalance') }}</dt><dd>{{ t(strategy.rebalance) }}</dd></div>
          <div><dt>{{ t('Weighting') }}</dt><dd>{{ t(strategy.weighting) }}</dd></div>
          <div v-if="strategy.engine === 'code'"><dt>{{ t('Warmup') }}</dt><dd>{{ (strategy.manifest as any)?.warmup ?? '—' }}</dd></div>
          <div v-if="strategy.engine === 'code'"><dt>{{ t('Schedules') }}</dt><dd>{{ scheduleLabel(strategy.manifest) }}</dd></div>
          <div v-if="strategy.engine === 'code'"><dt>{{ t('Inputs') }}</dt><dd class="mono">{{ inputsLabel(strategy.manifest) }}</dd></div>
          <div><dt>{{ t('Commission') }}</dt><dd>{{ strategy.cost_model?.commission_bps }} bps</dd></div>
          <div><dt>{{ t('Slippage') }}</dt><dd>{{ strategy.cost_model?.slippage_bps }} bps</dd></div>
          <div><dt>{{ t('Stamp duty') }}</dt><dd>{{ strategy.cost_model?.stamp_duty_bps }} bps</dd></div>
        </dl>

        <div class="config-actions">
          <button class="link-btn" :disabled="previewing" @click="emit('preview')">
            {{ previewing ? t('Evaluating…') : t('Preview holdings') }}
          </button>
          <button class="link-btn" @click="emit('sweep')">{{ t('Parameter sweep') }}</button>
          <button class="link-btn danger" @click="emit('delete')">{{ t('Delete') }}</button>
        </div>

        <div v-if="preview" class="project-section">
          <div class="project-head">{{ t('Latest holdings') }} · {{ preview.latest_date || '—' }}</div>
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

        <div class="project-section">
          <div class="project-head">{{ t('Activity') }} · {{ logs.length }}</div>
          <div v-if="logs.length" class="table-scroll project-log">
            <table class="af">
              <thead><tr><th>{{ t('Time') }}</th><th>{{ t('Level') }}</th><th>{{ t('Message') }}</th></tr></thead>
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
      </template>
    </section>
  </div>
</template>

<style scoped>
.canvas-page {
  display: grid;
  grid-template-columns: 264px minmax(0, 1fr);
  gap: 16px;
  flex: 1;
  min-height: 0;
  min-width: 0;
}
.canvas-index { min-height: 0; }
.canvas-detail {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  min-height: 0;
  overflow: auto;
}
.obj-head { display: flex; align-items: flex-start; gap: 10px; }
.obj-title { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; min-width: 0; }
.obj-title h4 { margin: 0; font-size: 13.5px; }
.obj-kind {
  font-size: 9px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text2);
}
.obj-actions { display: flex; gap: 6px; margin-left: auto; flex: none; }
.obj-meta { font-size: 10.5px; }
.obj-note {
  font-size: 10.5px;
  color: var(--text2);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.decision {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 8px;
  border: 1px solid color-mix(in srgb, var(--red) 35%, var(--border));
  border-radius: 6px;
  background: color-mix(in srgb, var(--red) 6%, transparent);
  font-size: 11px;
}
.decision .link-btn { margin-left: auto; color: var(--red); }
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
.run-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 16px;
  margin-top: 4px;
  padding-top: 6px;
  border-top: 1px dashed var(--border);
}
.run-metrics-note { font-size: 9.5px; color: var(--text2); letter-spacing: 0.03em; }
.run-metric { display: flex; align-items: baseline; gap: 4px; min-width: 0; }
.run-metric-label { font-size: 9px; letter-spacing: 0.04em; text-transform: uppercase; color: var(--text2); }
.run-metric-value { font-size: 12px; font-weight: 600; }
.run-metric-value.neg { color: var(--red); }
.run-metric-delta { font-size: 9.5px; }
.run-metric-delta.pos { color: var(--green); }
.run-metric-delta.neg { color: var(--red); }
.run-metric-delta.muted { color: var(--text2); }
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
.empty-detail { padding: 24px 4px; }
.empty-detail h4 { margin-bottom: 4px; font-size: 13px; }
.spec-grid { display: grid; gap: 6px 14px; margin-top: 8px; }
.spec-grid.compact { grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); }
.spec-grid dt { font-size: 9px; text-transform: uppercase; color: var(--text2); }
.spec-grid dd { margin: 2px 0 0; font-size: 11.5px; }
.config-actions { display: flex; align-items: center; gap: 12px; margin-top: 6px; }
.link-btn {
  border: none;
  background: transparent;
  padding: 0;
  color: var(--text2);
  font-size: 11px;
  cursor: pointer;
}
.link-btn:hover { color: var(--primary); }
.link-btn.danger:hover { color: var(--red); }
.project-section { margin-top: 10px; }
.project-head {
  margin-bottom: 4px;
  font-size: 9px;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  color: var(--text2);
}
.project-log { max-height: 220px; overflow: auto; }
@media (max-width: 900px) {
  .canvas-page { grid-template-columns: minmax(0, 1fr); }
  .canvas-index { max-height: 220px; border-bottom: 1px dashed var(--border); padding-bottom: 8px; }
}
</style>
