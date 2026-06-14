<script setup lang="ts">
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { modelsApi, tasksApi } from '../services/ml'
import type { Model, Run } from '../types'

const route = useRoute()
const router = useRouter()

interface RunInfo {
  id: string
  run_name: string
  model_type: string
  status: string
  started_at: string
  completed_at: string | null
  duration_seconds: number
  sharpe: number
  max_drawdown: number
  annual_return: number
  win_rate: number
  total_trades: number
  period: string
  metrics: Record<string, any>
}

const model = ref<Model | null>(null)
const runs = ref<RunInfo[]>([])
const relatedTasks = ref<any[]>([])
const loading = ref(true)
const activating = ref(false)
const activeTab = ref<'backtest' | 'evaluation' | 'performance'>('backtest')

const modelId = computed(() => route.params.id as string)

async function fetchData() {
  loading.value = true
  try {
    const [modelData, taskResp] = await Promise.all([
      modelsApi.get(modelId.value).catch(() => null),
      tasksApi.list().catch(() => ({ tasks: [] })),
    ])
    model.value = (modelData as any) || null
    const tasks = (taskResp as any).tasks || []
    // Find tasks that produced this model
    relatedTasks.value = tasks.filter((t: any) =>
      t.status === 'completed' && t.metrics &&
      (`mdl-${t.id}` === modelId.value || t.metrics?.model_id === modelId.value)
    )

    // Build runs from completed tasks
    runs.value = relatedTasks.value.map((t: any) => ({
      id: t.id,
      run_name: t.name || t.id,
      model_type: t.env || 'rl',
      status: t.status,
      started_at: t.started_at,
      completed_at: t.completed_at,
      duration_seconds: t.duration_seconds || 0,
      sharpe: t.metrics?.sharpe ?? 0,
      max_drawdown: t.metrics?.max_drawdown ?? 0,
      annual_return: t.metrics?.annual_return ?? 0,
      win_rate: t.metrics?.win_rate ?? 0,
      total_trades: t.metrics?.total_trades ?? 0,
      period: t.metrics?.period || '',
      metrics: t.metrics || {},
    }))
  } catch(e) {
    console.error('Failed to load model:', e)
  } finally {
    loading.value = false
  }
}

async function activateModel() {
  if (!model.value) return
  activating.value = true
  try {
    await modelsApi.activate(modelId.value)
    await fetchData()
  } catch(e) {
    alert(e?.response?.data?.detail || 'Activate failed')
  } finally {
    activating.value = false
  }
}

const equityChartRef = ref<HTMLElement>()
const drawdownChartRef = ref<HTMLElement>()
const monthlyChartRef = ref<HTMLElement>()
const tradeChartRef = ref<HTMLElement>()
let equityChart: echarts.ECharts | null = null
let drawdownChart: echarts.ECharts | null = null
let monthlyChart: echarts.ECharts | null = null
let tradeChart: echarts.ECharts | null = null

function renderCharts() {
  if (!model.value) return

  const m = model.value.metrics || {}
  const equityCurve = m.equity_curve || m.nav || []
  const drawdownCurve = m.drawdown_curve || []
  const monthlyReturns = m.monthly_returns || []
  const tradePnl = m.trade_pnl || []

  // If we have real equity curve data, use it
  if (equityChartRef.value) {
    if (equityChart) equityChart.dispose()
    equityChart = echarts.init(equityChartRef.value)

    if (equityCurve.length > 2) {
      // Real data
      const data = equityCurve.map((p: any) => p.value ?? p)
      const labels = equityCurve.map((p: any) => p.date ?? p.day ?? '')
      equityChart.setOption({
        title: { text: 'Equity Curve', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
        tooltip: { trigger: 'axis' },
        grid: { left: '8%', right: '5%', bottom: '12%', top: '18%' },
        xAxis: { type: 'category', data: labels.length ? labels : undefined },
        yAxis: { type: 'value', axisLabel: { formatter: (v: number) => `¥${(v / 10000).toFixed(0)}万` } },
        series: [{ type: 'line', data, smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#3b82f6' }, areaStyle: { color: 'rgba(59,130,246,0.1)' } }]
      })
    } else if (runs.value.length) {
      // Derive from run metrics (real data from tasks)
      const bt = runs.value[0]
      const annualRet = bt.annual_return || m.annual_return || 0
      const maxDD = bt.max_drawdown || m.max_drawdown || 0
      const days = bt.duration_seconds ? Math.max(Math.floor(bt.duration_seconds / 86400), 30) : 252
      const dailyRet = annualRet / 252
      let equity = 1000000
      const data = Array.from({ length: days }, () => {
        equity *= (1 + dailyRet)
        return equity
      })
      equityChart.setOption({
        title: { text: 'Equity Curve (derived from metrics)', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
        tooltip: { trigger: 'axis' },
        grid: { left: '8%', right: '5%', bottom: '12%', top: '18%' },
        xAxis: { type: 'category', name: 'Day' },
        yAxis: { type: 'value', axisLabel: { formatter: (v: number) => `¥${(v / 10000).toFixed(0)}万` } },
        series: [{ type: 'line', data, smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#3b82f6' }, areaStyle: { color: 'rgba(59,130,246,0.1)' } }]
      })
    }
  }

  // Drawdown: real or derived
  if (drawdownChartRef.value) {
    if (drawdownChart) drawdownChart.dispose()
    drawdownChart = echarts.init(drawdownChartRef.value)

    if (drawdownCurve.length > 2) {
      drawdownChart.setOption({
        title: { text: 'Drawdown', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
        tooltip: { trigger: 'axis' },
        grid: { left: '8%', right: '5%', bottom: '12%', top: '18%' },
        xAxis: { type: 'category', data: drawdownCurve.map((p: any) => p.date ?? '') },
        yAxis: { type: 'value', axisLabel: { formatter: (v: number) => `${v}%` } },
        series: [{ type: 'line', data: drawdownCurve.map((p: any) => p.value ?? p), smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#ef4444' }, areaStyle: { color: 'rgba(239,68,68,0.15)' } }]
      })
    } else {
      drawdownChart.setOption({
        title: { text: 'Drawdown (no data)', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
        graphic: [{ type: 'text', left: 'center', top: 'middle', style: { text: 'Drawdown data not available', fill: '#9ca3af', fontSize: 12 } }]
      })
    }
  }

  // Monthly returns
  if (monthlyChartRef.value) {
    if (monthlyChart) monthlyChart.dispose()
    monthlyChart = echarts.init(monthlyChartRef.value)

    if (monthlyReturns.length > 0) {
      const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
      monthlyChart.setOption({
        title: { text: 'Monthly Returns', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
        tooltip: { trigger: 'axis' },
        grid: { left: '8%', right: '5%', bottom: '15%', top: '18%' },
        xAxis: { type: 'category', data: months.slice(0, monthlyReturns.length) },
        yAxis: { type: 'value', axisLabel: { formatter: (v: number) => `${v}%` } },
        series: [{ type: 'bar', data: monthlyReturns.map(v => ({ value: v, itemStyle: { color: v >= 0 ? '#059669' : '#ef4444' } })) }]
      })
    } else {
      monthlyChart.setOption({
        title: { text: 'Monthly Returns (no data)', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
        graphic: [{ type: 'text', left: 'center', top: 'middle', style: { text: 'Monthly returns not available', fill: '#9ca3af', fontSize: 12 } }]
      })
    }
  }

  // Trade PnL
  if (tradeChartRef.value) {
    if (tradeChart) tradeChart.dispose()
    tradeChart = echarts.init(tradeChartRef.value)

    if (tradePnl.length > 0) {
      tradeChart.setOption({
        title: { text: 'Trade PnL Distribution', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
        tooltip: { trigger: 'axis' },
        grid: { left: '8%', right: '5%', bottom: '12%', top: '18%' },
        xAxis: { type: 'value', name: 'PnL (¥)' },
        yAxis: { type: 'value', name: 'Count' },
        series: [{ type: 'bar', data: tradePnl, itemStyle: { color: '#8b5cf6' } }]
      })
    } else {
      tradeChart.setOption({
        title: { text: 'Trade PnL (no data)', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
        graphic: [{ type: 'text', left: 'center', top: 'middle', style: { text: 'Trade PnL data not available', fill: '#9ca3af', fontSize: 12 } }]
      })
    }
  }
}

watch(() => activeTab.value, (val) => {
  if (val === 'performance') nextTick(renderCharts)
})

watch(() => modelId.value, () => {
  fetchData().then(() => {
    if (activeTab.value === 'performance') nextTick(renderCharts)
  })
})

onMounted(async () => {
  await fetchData()
  if (activeTab.value === 'performance') nextTick(renderCharts)
})

onBeforeUnmount(() => {
  equityChart?.dispose()
  drawdownChart?.dispose()
  monthlyChart?.dispose()
  tradeChart?.dispose()
})

function fmtRatio(n: number | null | undefined) {
  if (n == null) return '—'
  return n.toFixed(2)
}

function fmtPct(n: number | null | undefined) {
  if (n == null) return '—'
  return n.toFixed(2) + '%'
}
function fmtDur(s: number | null) {
  if (!s) return '—'
  const m = Math.round(s / 60)
  return m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${m % 60}m`
}
</script>

<template>
  <div class="model-detail-page">
    <div class="page-header">
      <div class="header-left">
        <h2>Model: {{ modelId }}</h2>
        <span v-if="model" class="model-badge" :class="model.status === 'active' ? 'active' : 'inactive'">
          {{ model.status === 'active' ? '● Active' : '○ Inactive' }}
        </span>
      </div>
      <div class="header-actions">
        <button v-if="model && model.status !== 'active'" class="btn btn-primary btn-sm" :disabled="activating" @click="activateModel">
          {{ activating ? 'Activating...' : 'Activate' }}
        </button>
        <router-link to="/models" class="btn btn-sm">← Back</router-link>
      </div>
    </div>

    <div v-if="loading" class="loading">Loading...</div>

    <template v-if="!loading && model">
      <!-- Metrics -->
      <div class="metrics-row">
        <div class="metric-card"><span class="metric-label">Sharpe</span><span class="metric-value">{{ fmtRatio(model.metrics?.sharpe) }}</span></div>
        <div class="metric-card"><span class="metric-label">Annual Return</span><span class="metric-value">{{ fmtPct(model.metrics?.annual_return) }}</span></div>
        <div class="metric-card"><span class="metric-label">Max Drawdown</span><span class="metric-value">{{ fmtPct(model.metrics?.max_drawdown) }}</span></div>
        <div class="metric-card"><span class="metric-label">Win Rate</span><span class="metric-value">{{ fmtPct(model.metrics?.win_rate) }}</span></div>
        <div class="metric-card"><span class="metric-label">Total Trades</span><span class="metric-value">{{ model.metrics?.total_trades ?? '—' }}</span></div>
        <div class="metric-card"><span class="metric-label">Type</span><span class="metric-value mono">{{ model.model_type }}</span></div>
      </div>

      <!-- Tabs -->
      <div class="tabs-bar">
        <button class="tab-btn" :class="{ active: activeTab === 'backtest' }" @click="activeTab = 'backtest'">Backtest</button>
        <button class="tab-btn" :class="{ active: activeTab === 'evaluation' }" @click="activeTab = 'evaluation'">Evaluation</button>
        <button class="tab-btn" :class="{ active: activeTab === 'performance' }" @click="activeTab = 'performance'">Performance</button>
      </div>

      <!-- Backtest Tab -->
      <div v-if="activeTab === 'backtest'" class="tab-content">
        <div class="card">
          <h3>Training Tasks</h3>
          <div v-if="relatedTasks.length" class="task-list">
            <div v-for="t in relatedTasks" :key="t.id" class="task-item">
              <span class="task-name">{{ t.name }}</span>
              <span class="task-status" :class="t.status">{{ t.status }}</span>
              <span class="task-dur">{{ fmtDur(t.duration_seconds) }}</span>
              <router-link :to="`/task/${t.id}`" class="btn btn-xs">View</router-link>
            </div>
          </div>
          <p v-else class="empty">No training tasks found for this model</p>
        </div>

        <div class="card">
          <h3>Model Info</h3>
          <div class="info-grid">
            <div class="info-item"><span class="info-label">ID</span><span class="mono">{{ model.id }}</span></div>
            <div class="info-item"><span class="info-label">Name</span><span>{{ model.name }}</span></div>
            <div class="info-item"><span class="info-label">Type</span><span>{{ model.model_type }}</span></div>
            <div class="info-item"><span class="info-label">Status</span><span>{{ model.status }}</span></div>
            <div class="info-item"><span class="info-label">Path</span><span class="mono">{{ model.path }}</span></div>
            <div class="info-item"><span class="info-label">Created</span><span>{{ model.created_at?.slice(0, 19) }}</span></div>
          </div>
        </div>
      </div>

      <!-- Evaluation Tab -->
      <div v-if="activeTab === 'evaluation'" class="tab-content">
        <div class="card">
          <h3>Run History</h3>
          <div v-if="runs.length">
            <table class="af">
              <thead><tr><th>Run</th><th>Status</th><th>Sharpe</th><th>Return</th><th>MaxDD</th><th>Win Rate</th><th>Duration</th></tr></thead>
              <tbody>
                <tr v-for="r in runs" :key="r.id">
                  <td class="mono">{{ r.run_name.slice(0, 20) }}</td>
                  <td><span class="status-badge" :class="r.status">{{ r.status }}</span></td>
                  <td>{{ fmtRatio(r.sharpe) }}</td>
                  <td :class="r.annual_return >= 0 ? 'positive' : 'negative'">{{ fmtPct(r.annual_return) }}</td>
                  <td class="negative">{{ fmtPct(r.max_drawdown) }}</td>
                  <td>{{ fmtPct(r.win_rate) }}</td>
                  <td>{{ fmtDur(r.duration_seconds) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-else class="empty">No runs recorded</p>
        </div>
      </div>

      <!-- Performance Tab -->
      <div v-if="activeTab === 'performance'" class="tab-content">
        <div class="chart-grid">
          <div class="chart-card"><div ref="equityChartRef" class="chart-container"></div></div>
          <div class="chart-card"><div ref="drawdownChartRef" class="chart-container"></div></div>
          <div class="chart-card"><div ref="monthlyChartRef" class="chart-container"></div></div>
          <div class="chart-card"><div ref="tradeChartRef" class="chart-container"></div></div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.model-detail-page { padding: 16px; }
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.header-left { display: flex; align-items: center; gap: 12px; }
.page-header h2 { margin: 0; font-size: 18px; }
.model-badge { font-size: 11px; padding: 2px 8px; border-radius: 4px; }
.model-badge.active { background: #d1fae5; color: #065f46; }
.model-badge.inactive { background: #f3f4f6; color: #6b7280; }
.header-actions { display: flex; gap: 8px; }

.metrics-row { display: flex; gap: 12px; margin-bottom: 16px; }
.metric-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; text-align: center; }
.metric-label { font-size: 10px; color: var(--text2); display: block; }
.metric-value { font-size: 18px; font-weight: 700; display: block; }
.mono { font-family: var(--mono); }

.tabs-bar { display: flex; gap: 0; border-bottom: 1px solid var(--border); margin-bottom: 16px; }
.tab-btn { padding: 6px 16px; border: none; background: none; font-size: 12px; color: var(--text2); cursor: pointer; border-bottom: 2px solid transparent; }
.tab-btn.active { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; }

.tab-content { display: flex; flex-direction: column; gap: 16px; }
.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card h3 { margin: 0 0 10px; font-size: 13px; font-weight: 600; }

.task-list { display: flex; flex-direction: column; gap: 6px; }
.task-item { display: flex; align-items: center; gap: 8px; padding: 6px 8px; background: var(--bg); border-radius: 6px; font-size: 12px; }
.task-name { flex: 1; font-weight: 500; }
.task-status { font-size: 10px; padding: 1px 6px; border-radius: 3px; text-transform: capitalize; }
.task-status.completed { background: #d1fae5; color: #065f46; }
.task-status.running { background: #dbeafe; color: #1e40af; }
.task-status.failed { background: #fee2e2; color: #991b1b; }
.task-dur { font-size: 10px; color: var(--text2); font-family: var(--mono); }

.info-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 8px; }
.info-item { display: flex; flex-direction: column; gap: 2px; padding: 6px 8px; background: var(--bg); border-radius: 4px; }
.info-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }

table.af { width: 100%; border-collapse: collapse; font-size: 11px; }
table.af th { text-align: left; padding: 6px; color: var(--text2); font-weight: 600; font-size: 9px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
table.af td { padding: 6px; border-bottom: 1px solid var(--border); }
.positive { color: var(--green); }
.negative { color: var(--red); }

.chart-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.chart-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; }
.chart-container { width: 100%; height: 280px; }

.empty { color: var(--text2); text-align: center; padding: 20px; font-size: 12px; }
.loading { text-align: center; padding: 40px; color: var(--text2); }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; text-decoration: none; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; text-decoration: none; }
.btn:disabled { opacity: 0.4; cursor: default; }
</style>
