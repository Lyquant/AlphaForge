<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import * as echarts from 'echarts'
import api from '../services/client'
import { runsApi } from '../services/ml'
import { useStatusColor } from '../composables'

const { statusColor } = useStatusColor()

interface Run {
  id: string
  name: string
  model_type: string
  status: string
  params: Record<string, any>
  metrics: Record<string, any>
  started_at: string
  completed_at: string | null
  duration_seconds: number
}

const runs = ref<Run[]>([])
const loading = ref(false)
const selectedIds = ref<string[]>([])
const comparison = ref<any>(null)
const ranking = ref<any>(null)
const activeTab = ref<'compare' | 'ranking'>('compare')
const rankingMetric = ref('sharpe')
const rankingModelType = ref('rl')

const allMetricNames = computed(() => {
  const names = new Set<string>()
  for (const r of runs.value) {
    if (r.metrics) Object.keys(r.metrics).forEach(k => names.add(k))
  }
  return [...names]
})

const selectedRuns = computed(() =>
  runs.value.filter(r => selectedIds.value.includes(r.id)),
)

async function loadRuns() {
  loading.value = true
  try {
    const resp: any = await runsApi.list()
    runs.value = resp.runs || []
  } catch(_e) {
    runs.value = []
  } finally {
    loading.value = false
  }
}

function toggleSelection(id: string) {
  const idx = selectedIds.value.indexOf(id)
  if (idx >= 0) {
    selectedIds.value.splice(idx, 1)
  } else if (selectedIds.value.length < 4) {
    selectedIds.value.push(id)
  }
}

async function runComparison() {
  if (selectedIds.value.length < 2) return
  try {
    const resp: any = await api.post('/ml/compare', { run_ids: selectedIds.value })
    comparison.value = resp
  } catch (e: any) {
    console.error('Comparison failed:', e)
  }
}

async function loadRanking() {
  try {
    const resp: any = await api.get(`/ml/ranking/${rankingModelType.value}/${rankingMetric.value}`)
    ranking.value = resp
  } catch(_e) {
    ranking.value = null
  }
}

function fmtDate(d: string) { return d ? d.slice(0, 16).replace('T', ' ') : '—' }
function fmtDuration(s: number) { return s ? `${(s / 60).toFixed(1)}m` : '—' }

function bestValue(runsArr: Run[], metric: string): number | null {
  const vals = runsArr.map(r => r.metrics?.[metric]).filter(v => v != null).map(Number)
  if (!vals.length) return null
  // Maximize by default (higher is better for most metrics)
  return Math.max(...vals)
}

function paramDiff(a: Record<string, any>, b: Record<string, any>) {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)])
  const diff: Record<string, { a: any; b: any; changed: boolean }> = {}
  for (const k of keys) {
    diff[k] = { a: a[k], b: b[k], changed: a[k] !== b[k] }
  }
  return diff
}

const chartRef = ref<HTMLElement>()
let chart: echarts.ECharts | null = null

function renderComparisonChart() {
  if (!comparison.value || !chartRef.value) return
  if (chart) chart.dispose()
  chart = echarts.init(chartRef.value)

  const { runs: compRuns } = comparison.value
  if (!compRuns || compRuns.length < 2) return

  // Build curves overlay chart
  const allMetrics = compRuns[0]?.curves || {}
  const metricKeys = Object.keys(allMetrics)
  if (!metricKeys.length) return

  const metric = metricKeys[0]
  chart.setOption({
    title: { text: `Run Comparison — ${metric}`, left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    tooltip: { trigger: 'axis' },
    legend: { data: compRuns.map((r: any) => r.name), top: 5, textStyle: { fontSize: 10 } },
    grid: { left: '8%', right: '5%', bottom: '12%', top: '20%' },
    xAxis: { type: 'category', name: 'Step', data: Array.from({ length: 100 }, (_, i) => i) },
    yAxis: { type: 'value', name: metric },
    series: compRuns.map((r: any, i: number) => ({
      name: r.name,
      type: 'line',
      data: r.curves?.[metric] || [],
      smooth: true,
      showSymbol: false,
      lineStyle: { width: 2 },
    })),
  })
}

onMounted(async () => {
  await loadRuns()
})
</script>

<template>
  <div>
    <div class="page-header">
      <h2>ML Experiment Comparison</h2>
      <span class="hint">Select up to 4 runs to compare</span>
    </div>

    <div class="tab-bar">
      <button class="tab-btn" :class="{ active: activeTab === 'compare' }" @click="activeTab = 'compare'">
        Side-by-Side Compare
      </button>
      <button class="tab-btn" :class="{ active: activeTab === 'ranking' }" @click="activeTab = 'ranking'; loadRanking()">
        Metric Ranking
      </button>
    </div>

    <!-- Tab: Compare -->
    <div v-if="activeTab === 'compare'">
      <div class="card table-card">
        <table class="af">
          <thead>
            <tr>
              <th style="width:40px">Select</th>
              <th>Run</th>
              <th>Type</th>
              <th>Status</th>
              <th>Duration</th>
              <th v-for="m in allMetricNames.slice(0, 4)" :key="m">{{ m }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="run in runs" :key="run.id"
                :class="{ 'selected-row': selectedIds.includes(run.id) }"
                @click="toggleSelection(run.id)">
              <td class="center">
                <span class="check" :class="{ checked: selectedIds.includes(run.id) }">
                  {{ selectedIds.includes(run.id) ? '✓' : '' }}
                </span>
              </td>
              <td class="mono">{{ run.name }}</td>
              <td><span class="badge blue">{{ run.model_type }}</span></td>
              <td><span class="status-dot" :class="statusColor(run.status)"></span> {{ run.status }}</td>
              <td>{{ fmtDuration(run.duration_seconds) }}</td>
              <td v-for="m in allMetricNames.slice(0, 4)" :key="m" class="mono">
                {{ run.metrics?.[m] != null ? Number(run.metrics[m]).toFixed(4) : '—' }}
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="runs.length === 0 && !loading" class="empty">No runs available.</p>
      </div>

      <div class="actions">
        <button class="btn btn-primary" :disabled="selectedIds.length < 2" @click="runComparison">
          Compare ({{ selectedIds.length }}/4)
        </button>
      </div>

      <div v-if="comparison" class="card comparison-card">
        <h3 class="section-title">ML Experiment Comparison Results</h3>

        <!-- Metrics table -->
        <table class="af compare-metrics">
          <thead>
            <tr>
              <th>Metric</th>
              <th v-for="r in selectedRuns" :key="r.id" class="mono">{{ r.name }}</th>
              <th>Best</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="metric in allMetricNames.slice(0, 6)" :key="metric">
              <td class="mono">{{ metric }}</td>
              <td v-for="r in selectedRuns" :key="r.id" class="mono">
                {{ r.metrics?.[metric] != null ? Number(r.metrics[metric]).toFixed(4) : '—' }}
              </td>
              <td class="best-cell">
                {{ bestValue(selectedRuns, metric)?.toFixed(4) }}
              </td>
            </tr>
          </tbody>
        </table>

        <!-- Parameter diff -->
        <div v-if="selectedRuns.length >= 2" class="param-diff">
          <h4 class="section-subtitle">Hyperparameter Differences</h4>
          <table class="af">
            <thead><tr><th>Parameter</th><th v-for="r in selectedRuns" :key="r.id" class="mono">{{ r.name }}</th></tr></thead>
            <tbody>
              <tr v-for="(val, key) in paramDiff(selectedRuns[0].params, selectedRuns[1]?.params || {})" :key="key"
                  :class="{ 'diff-row': val.changed }">
                <td class="mono">{{ key }}</td>
                <td class="mono">{{ val.a ?? '—' }}</td>
                <td v-if="selectedRuns.length > 2" class="mono">{{ val.b ?? '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- Curves overlay chart -->
        <div ref="chartRef" class="chart-container" @click="renderComparisonChart"></div>
      </div>
    </div>

    <!-- Tab: Ranking -->
    <div v-if="activeTab === 'ranking'">
      <div class="toolbar">
        <select v-model="rankingModelType" class="select-sm" @change="loadRanking">
          <option value="rl">RL</option>
          <option value="qlib">Qlib</option>
        </select>
        <select v-model="rankingMetric" class="select-sm" @change="loadRanking">
          <option v-for="m in allMetricNames" :key="m" :value="m">{{ m }}</option>
          <option value="sharpe">sharpe</option>
          <option value="total_return">total_return</option>
        </select>
      </div>

      <div v-if="ranking" class="card table-card">
        <table class="af">
          <thead><tr><th style="width:40px">#</th><th>Run</th><th>Type</th><th v-for="m in allMetricNames.slice(0, 4)" :key="m">{{ m }}</th><th>Duration</th></tr></thead>
          <tbody>
            <tr v-for="(r, i) in (ranking.runs || [])" :key="r.id">
              <td class="rank-cell"><span class="rank-badge" :class="(i as number) < 3 ? 'top' : ''">{{ (i as number) + 1 }}</span></td>
              <td class="mono">{{ r.name }}</td>
              <td><span class="badge blue">{{ r.model_type }}</span></td>
              <td v-for="m in allMetricNames.slice(0, 4)" :key="m" class="mono">
                {{ r.metrics?.[m] != null ? Number(r.metrics[m]).toFixed(4) : '—' }}
              </td>
              <td>{{ fmtDuration(r.duration_seconds) }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!ranking.runs?.length" class="empty">No ranking data.</p>
      </div>
      <p v-else-if="!ranking" class="empty">Select a metric to load ranking.</p>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.hint { font-size: 11px; color: var(--text2); }

.tab-bar { display: flex; gap: 0; margin-bottom: 16px; border-bottom: 1px solid var(--border); }
.tab-btn { padding: 10px 16px; font-size: 12px; font-weight: 500; border: none; background: none; cursor: pointer; color: var(--text2); border-bottom: 2px solid transparent; margin-bottom: -1px; }
.tab-btn.active { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; }

.toolbar { display: flex; gap: 8px; margin-bottom: 12px; }
.select-sm { padding: 5px 8px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; margin-bottom: 16px; }
.table-card { overflow-x: auto; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); position: sticky; top: 0; background: var(--card); z-index: 1; }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.af tbody tr { cursor: pointer; }
.af tbody tr:hover td { background: var(--hover); }

.selected-row td { background: rgba(64, 158, 255, 0.08); }
.center { text-align: center; }
.check { display: inline-flex; align-items: center; justify-content: center; width: 18px; height: 18px; border: 2px solid var(--border); border-radius: 3px; font-size: 11px; }
.check.checked { background: var(--primary); color: white; border-color: var(--primary); }

.mono { font-family: var(--mono); font-size: 10px; }
.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }
.badge.blue { background: #dbeafe; color: #1e40af; }

.status-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 4px; }
.status-dot.green { background: #22c55e; }
.status-dot.red { background: #ef4444; }
.status-dot.amber { background: #f59e0b; }
.status-dot.blue { background: #3b82f6; }
.status-dot.purple { background: #8b5cf6; }

.actions { display: flex; gap: 8px; margin: 12px 0; }
.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.4; cursor: not-allowed; }
.btn-primary { background: var(--primary); }

.comparison-card { padding: 18px; }
.section-title { font-size: 12px; font-weight: 600; margin: 0 0 10px; }
.section-subtitle { font-size: 11px; font-weight: 600; color: var(--text2); margin: 12px 0 6px; text-transform: uppercase; }

.compare-metrics th, .compare-metrics td { text-align: center; }
.compare-metrics th:first-child, .compare-metrics td:first-child { text-align: left; }
.best-cell { color: #22c55e; font-weight: 600; }

.diff-row td { background: rgba(239, 68, 68, 0.06); }
.rank-cell { text-align: center; }
.rank-badge { display: inline-flex; align-items: center; justify-content: center; width: 20px; height: 20px; border-radius: 50%; font-size: 10px; font-weight: 600; background: var(--hover); color: var(--text2); }
.rank-badge.top { background: #fbbf24; color: #92400e; }

.chart-container { height: 250px; margin-top: 12px; cursor: pointer; }
.chart-container::before { content: 'Click to render comparison chart'; display: flex; align-items: center; justify-content: center; height: 100%; color: var(--text2); font-size: 11px; }

.empty { color: var(--text2); text-align: center; padding: 30px; font-size: 13px; }
.loading { text-align: center; color: var(--text2); padding: 30px; }
</style>
