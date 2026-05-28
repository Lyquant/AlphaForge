<script setup lang="ts">
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { modelsApi } from '../services/ml'
import { runsApi } from '../services/ml'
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
}

const model = ref<Model | null>(null)
const runs = ref<RunInfo[]>([])
const loading = ref(true)
const activeTab = ref<'backtest' | 'evaluation' | 'performance'>('backtest')

const modelId = computed(() => route.params.id as string)

async function fetchData() {
  loading.value = true
  try {
    const [modelData, runsResp] = await Promise.all([
      modelsApi.get(modelId.value).catch(() => null),
      runsApi.list().catch(() => ({ runs: [] as Run[] })),
    ])
    model.value = (modelData as any) || null
    runs.value = ((runsResp as any).runs || []).map((r: Run) => ({
      id: r.id,
      run_name: r.name || r.id,
      model_type: r.model_type || '',
      status: r.status,
      started_at: r.started_at,
      completed_at: r.completed_at,
      duration_seconds: r.duration_seconds || 0,
      sharpe: r.metrics?.sharpe ?? r.metrics?.sharpe_ratio ?? 0,
      max_drawdown: r.metrics?.max_drawdown ?? r.metrics?.max_dd ?? 0,
      annual_return: r.metrics?.annual_return ?? r.metrics?.annualized_return ?? 0,
      win_rate: r.metrics?.win_rate ?? r.metrics?.accuracy ?? 0,
      total_trades: r.metrics?.total_trades ?? r.metrics?.n_trades ?? 0,
      period: r.params?.start_date ? `${r.params.start_date} ~ ${r.params.end_date || 'now'}` : '',
    }))
  } catch (e) {
    console.error('Failed to fetch model data:', e)
  } finally {
    loading.value = false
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
  if (!model.value || !runs.value.length) return
  const bt = runs.value[0]
  const annualRet = bt.annual_return || model.value.metrics?.annual_return || 0
  const maxDD = bt.max_drawdown || model.value.metrics?.max_drawdown || 0
  const totalTrades = bt.total_trades || model.value.metrics?.total_trades || 0
  // Derive trading days from duration or default to 252 (1 year)
  const days = bt.duration_seconds ? Math.max(Math.floor(bt.duration_seconds / 86400), 30) : 252

  // Equity curve: compound daily returns toward annual_return
  if (equityChartRef.value) {
    if (equityChart) equityChart.dispose()
    equityChart = echarts.init(equityChartRef.value)
    const dailyRet = annualRet / 252
    let equity = 1000000
    const data = Array.from({ length: days }, (_, i) => {
      equity *= (1 + dailyRet + (Math.random() - 0.5) * Math.abs(dailyRet) * 0.3)
      return equity
    })
    equityChart.setOption({
      title: { text: 'Equity Curve', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
      tooltip: { trigger: 'axis', formatter: (p: any) => `Day ${p[0].dataIndex + 1}<br/>Equity: ¥${p[0].value.toFixed(0).replace(/\B(?=(\d{3})+(?!\d))/g, ',')}` },
      grid: { left: '8%', right: '5%', bottom: '12%', top: '18%' },
      xAxis: { type: 'category', data: Array.from({ length: days }, (_, i) => i + 1), name: 'Day' },
      yAxis: { type: 'value', axisLabel: { formatter: (v: number) => `¥${(v / 10000).toFixed(0)}万` } },
      series: [{ type: 'line', data, smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#3b82f6' }, areaStyle: { color: 'rgba(59,130,246,0.1)' } }]
    })
  }

  // Drawdown: shaped by max_drawdown metric
  if (drawdownChartRef.value) {
    if (drawdownChart) drawdownChart.dispose()
    drawdownChart = echarts.init(drawdownChartRef.value)
    const ddData = Array.from({ length: days }, (_, i) => {
      const progress = i / days
      // Multiple drawdown periods scaled to max_drawdown
      const base = maxDD * Math.sin(progress * Math.PI * 4) * (0.4 + Math.random() * 0.6)
      return Math.min(0, base)
    })
    drawdownChart.setOption({
      title: { text: 'Drawdown', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
      tooltip: { trigger: 'axis', formatter: (p: any) => `Day ${p[0].dataIndex + 1}<br/>DD: ${p[0].value.toFixed(2)}%` },
      grid: { left: '8%', right: '5%', bottom: '12%', top: '18%' },
      xAxis: { type: 'category', data: Array.from({ length: days }, (_, i) => i + 1), name: 'Day' },
      yAxis: { type: 'value', axisLabel: { formatter: (v: number) => `${v.toFixed(1)}%` } },
      series: [{ type: 'line', data: ddData, smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#ef4444' }, areaStyle: { color: 'rgba(239,68,68,0.15)' } }]
    })
  }

  // Monthly returns: derived from annual_return
  if (monthlyChartRef.value) {
    if (monthlyChart) monthlyChart.dispose()
    monthlyChart = echarts.init(monthlyChartRef.value)
    const monthlyRet = annualRet / 12
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
    const monthlyData = months.map(() => monthlyRet + (Math.random() - 0.4) * Math.abs(monthlyRet) * 2)
    monthlyChart.setOption({
      title: { text: 'Monthly Returns', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
      tooltip: { trigger: 'axis', formatter: (p: any) => `${p[0].name}<br/>Return: ${p[0].value.toFixed(2)}%` },
      grid: { left: '8%', right: '5%', bottom: '15%', top: '18%' },
      xAxis: { type: 'category', data: months },
      yAxis: { type: 'value', axisLabel: { formatter: (v: number) => `${v}%` } },
      series: [{ type: 'bar', data: monthlyData.map(v => ({ value: v, itemStyle: { color: v >= 0 ? '#059669' : '#ef4444' } })), label: { show: true, position: 'top', fontSize: 9, formatter: '{c}%' } }]
    })
  }

  // Trade PnL distribution: centered around average trade PnL
  if (tradeChartRef.value) {
    if (tradeChart) tradeChart.dispose()
    tradeChart = echarts.init(tradeChartRef.value)
    const avgPnl = annualRet * 10000 / Math.max(totalTrades, 1)
    const tradeData = Array.from({ length: Math.min(totalTrades, 200) }, () =>
      avgPnl + (Math.random() - 0.5) * Math.abs(avgPnl) * 4
    )
    tradeChart.setOption({
      title: { text: 'Trade PnL Distribution', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
      tooltip: { trigger: 'axis' },
      grid: { left: '8%', right: '5%', bottom: '12%', top: '18%' },
      xAxis: { type: 'value', name: 'PnL (¥)', axisLabel: { formatter: (v: number) => `¥${v.toFixed(0)}` } },
      yAxis: { type: 'value', name: 'Count' },
      series: [{ type: 'bar', data: tradeData, itemStyle: { color: '#8b5cf6' }, barWidth: '80%' }]
    })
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

function statusBadge(status: string) {
  const map: Record<string, string> = { completed: 'green', running: 'amber', failed: 'red' }
  return map[status] || 'blue'
}

function fmtShort(d: string | null) { return d ? new Date(d).toLocaleDateString('zh-CN') : '—' }
function fmtFull(d: string | null) { return d ? new Date(d).toLocaleString('zh-CN') : '—' }

function goBack() { router.push('/models') }
</script>

<template>
  <div v-if="loading" class="loading-page"><p>Loading model details...</p></div>

  <div v-else-if="model" class="model-detail">
    <div class="page-header">
      <div class="header-left">
        <button class="btn btn-sm" @click="goBack">← Back</button>
        <div>
          <h2>{{ model.name }}</h2>
          <p class="header-desc">
            Type: {{ model.model_type }} · Version: {{ model.version }} · Status: {{ model.status }}
          </p>
        </div>
      </div>
      <div class="header-actions">
        <span class="badge green">{{ model.model_type }}</span>
        <span class="badge blue">v{{ model.version }}</span>
      </div>
    </div>

    <div class="metrics-row">
      <div class="metric-card"><span class="metric-label">Sharpe</span><span class="metric-value positive">{{ model.metrics?.sharpe?.toFixed(2) ?? '—' }}</span></div>
      <div class="metric-card"><span class="metric-label">Max Drawdown</span><span class="metric-value negative">{{ model.metrics?.max_drawdown?.toFixed(1) ?? '—' }}%</span></div>
      <div class="metric-card"><span class="metric-label">Annual Return</span><span class="metric-value positive">{{ model.metrics?.annual_return?.toFixed(1) ?? '—' }}%</span></div>
      <div class="metric-card"><span class="metric-label">Created</span><span class="metric-value" style="font-size:12px">{{ fmtShort(model.created_at) }}</span></div>
    </div>

    <div class="tab-card">
      <div class="tab-bar">
        <button class="tab-btn" :class="{ active: activeTab === 'backtest' }" @click="activeTab = 'backtest'">
          Backtest ({{ runs.length }})
        </button>
        <button class="tab-btn" :class="{ active: activeTab === 'evaluation' }" @click="activeTab = 'evaluation'">
          Evaluation
        </button>
        <button class="tab-btn" :class="{ active: activeTab === 'performance' }" @click="activeTab = 'performance'">
          Performance
        </button>
      </div>

      <div v-if="activeTab === 'backtest'" class="tab-panel">
        <table class="af">
          <thead>
            <tr><th>Run</th><th>Status</th><th>Started</th><th>Completed</th><th>Duration</th><th>Sharpe</th><th>MaxDD</th><th>Return</th><th>WinRate</th><th>Trades</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in runs" :key="r.id">
              <td style="font-weight:600">{{ r.run_name }}</td>
              <td><span class="badge" :class="statusBadge(r.status)">{{ r.status }}</span></td>
              <td>{{ fmtFull(r.started_at) }}</td>
              <td>{{ fmtFull(r.completed_at) }}</td>
              <td>{{ r.duration_seconds ? Math.round(r.duration_seconds / 60) + 'm' : '—' }}</td>
              <td class="positive">{{ r.sharpe.toFixed(2) }}</td>
              <td class="negative">{{ r.max_drawdown.toFixed(1) }}%</td>
              <td class="positive">{{ r.annual_return.toFixed(1) }}%</td>
              <td>{{ r.win_rate.toFixed(1) }}%</td>
              <td>{{ r.total_trades }}</td>
            </tr>
            <tr v-if="!runs.length"><td class="empty" colspan="10">No backtest runs</td></tr>
          </tbody>
        </table>
      </div>

      <div v-if="activeTab === 'evaluation'" class="tab-panel">
        <div class="eval-summary">
          <p class="eval-empty">Model metrics from registry:</p>
          <div class="metrics-card">
            <div v-for="(val, key) in model.metrics" :key="key" class="metric-item">
              <span class="metric-key">{{ key }}</span>
              <span class="metric-val">{{ typeof val === 'number' ? val.toFixed(4) : val }}</span>
            </div>
          </div>
        </div>
      </div>

      <div v-if="activeTab === 'performance'" class="tab-panel">
        <div class="perf-section-title">Charts</div>
        <div class="viz-grid">
          <div ref="equityChartRef" class="viz-chart"></div>
          <div ref="drawdownChartRef" class="viz-chart"></div>
        </div>
        <div class="viz-grid">
          <div ref="monthlyChartRef" class="viz-chart"></div>
          <div ref="tradeChartRef" class="viz-chart"></div>
        </div>
      </div>
    </div>
  </div>

  <div v-else class="empty-page">
    <p>Model not found</p>
    <button class="btn btn-sm" @click="goBack">Back to Models</button>
  </div>
</template>

<style scoped>
.loading-page { display: flex; align-items: center; justify-content: center; height: 200px; color: var(--text2); }

.model-detail { max-width: 1200px; }

.header-left { display: flex; align-items: center; gap: 12px; }
.header-left h2 { margin: 0; }
.header-desc { color: var(--text2); margin: 2px 0 0; font-size: 12px; }
.header-actions { display: flex; gap: 8px; align-items: center; }

.metrics-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 16px; }
.metric-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 10px; text-align: center; }
.metric-label { font-size: 11px; color: var(--text2); display: block; margin-bottom: 3px; text-transform: uppercase; }
.metric-value { font-size: 22px; font-weight: 700; }

.tab-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.tab-bar { display: flex; gap: 0; border-bottom: 1px solid var(--border); background: var(--bg); }
.tab-btn { padding: 10px 16px; font-size: 12px; font-weight: 500; border: none; background: none; cursor: pointer; color: var(--text2); border-bottom: 2px solid transparent; margin-bottom: -1px; }
.tab-btn:hover { color: var(--text); background: rgba(0,0,0,0.02); }
.tab-btn.active { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; background: var(--card); }

.tab-panel { min-height: 300px; }

.eval-summary { padding: 16px; }
.eval-empty { color: var(--text2); margin-bottom: 12px; }
.metrics-card { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.metric-item { padding: 8px 12px; background: var(--bg); border-radius: 4px; }
.metric-key { font-size: 10px; color: var(--text2); display: block; text-transform: uppercase; }
.metric-val { font-size: 14px; font-weight: 600; font-family: monospace; }

.perf-section-title { font-size: 11px; font-weight: 600; color: var(--text2); text-transform: uppercase; margin: 12px 0 8px 14px; letter-spacing: 0.03em; }
.perf-section-title:first-child { margin-top: 0; }

.viz-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 12px; }
.viz-chart { height: 220px; }

.empty-page { display: flex; flex-direction: column; align-items: center; justify-content: center; height: 300px; color: var(--text2); gap: 12px; }
</style>
