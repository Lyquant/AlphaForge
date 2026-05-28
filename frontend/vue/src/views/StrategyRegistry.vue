<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import * as echarts from 'echarts'

// ==================== Types ====================
interface StrategyVersion {
  id: string
  family: string
  version: string
  job_id: string
  metrics: {
    sharpe: number
    annual_return: number
    max_drawdown: number
    win_rate: number
    total_trades: number
  }
  status: 'active' | 'backup' | 'archived'
  created_at: string
  equity_curve: number[]
}

interface StrategyFamily {
  name: string
  environment: string
  agent: string
  versions: StrategyVersion[]
}

// ==================== Mock Data ====================
const families = ref<StrategyFamily[]>([
  {
    name: 'StockSelection-PPO',
    environment: 'StockSelection',
    agent: 'PPO',
    versions: [
      {
        id: 'v1.0', family: 'StockSelection-PPO', version: 'v1.0', job_id: 'J-001',
        metrics: { sharpe: 1.23, annual_return: 15.2, max_drawdown: -8.5, win_rate: 58.3, total_trades: 120 },
        status: 'archived', created_at: '2024-01-15', equity_curve: [1, 1.02, 1.05, 1.03, 1.08, 1.12, 1.10, 1.15]
      },
      {
        id: 'v1.1', family: 'StockSelection-PPO', version: 'v1.1', job_id: 'J-003',
        metrics: { sharpe: 1.45, annual_return: 18.1, max_drawdown: -6.2, win_rate: 61.5, total_trades: 145 },
        status: 'active', created_at: '2024-02-20', equity_curve: [1, 1.03, 1.06, 1.09, 1.12, 1.15, 1.18, 1.22]
      },
      {
        id: 'v1.2', family: 'StockSelection-PPO', version: 'v1.2', job_id: 'J-005',
        metrics: { sharpe: 1.38, annual_return: 16.8, max_drawdown: -7.1, win_rate: 59.8, total_trades: 132 },
        status: 'backup', created_at: '2024-03-10', equity_curve: [1, 1.01, 1.04, 1.06, 1.09, 1.11, 1.13, 1.16]
      },
    ]
  },
  {
    name: 'MinuteTiming-DQN',
    environment: 'MinuteTiming',
    agent: 'DQN',
    versions: [
      {
        id: 'v2.0', family: 'MinuteTiming-DQN', version: 'v2.0', job_id: 'J-002',
        metrics: { sharpe: 0.95, annual_return: 12.5, max_drawdown: -10.2, win_rate: 52.1, total_trades: 280 },
        status: 'active', created_at: '2024-02-01', equity_curve: [1, 1.01, 1.03, 1.02, 1.04, 1.06, 1.05, 1.07]
      },
      {
        id: 'v2.1', family: 'MinuteTiming-DQN', version: 'v2.1', job_id: 'J-004',
        metrics: { sharpe: 1.12, annual_return: 14.8, max_drawdown: -8.9, win_rate: 55.6, total_trades: 310 },
        status: 'backup', created_at: '2024-03-01', equity_curve: [1, 1.02, 1.05, 1.08, 1.07, 1.10, 1.12, 1.14]
      },
    ]
  },
  {
    name: 'Portfolio-SAC',
    environment: 'Portfolio',
    agent: 'SAC',
    versions: [
      {
        id: 'v3.0', family: 'Portfolio-SAC', version: 'v3.0', job_id: 'J-006',
        metrics: { sharpe: 1.56, annual_return: 20.3, max_drawdown: -5.8, win_rate: 65.2, total_trades: 85 },
        status: 'active', created_at: '2024-01-28', equity_curve: [1, 1.04, 1.08, 1.12, 1.15, 1.18, 1.22, 1.26]
      },
    ]
  },
])

// ==================== State ====================
const selectedVersions = ref<string[]>([])
const expandedFamily = ref<string | null>(families.value[0]?.name || null)
const filterEnv = ref('')
const filterAgent = ref('')

const radarChartRef = ref<HTMLElement>()
const equityChartRef = ref<HTMLElement>()
let radarChart: echarts.ECharts | null = null
let equityChart: echarts.ECharts | null = null

// ==================== Computed ====================
const filteredFamilies = computed(() => {
  return families.value.filter(f => {
    if (filterEnv.value && f.environment !== filterEnv.value) return false
    if (filterAgent.value && f.agent !== filterAgent.value) return false
    return true
  })
})

const selectedStrategyData = computed(() => {
  const result: StrategyVersion[] = []
  families.value.forEach(f => {
    f.versions.forEach(v => {
      if (selectedVersions.value.includes(v.id)) result.push(v)
    })
  })
  return result
})

const showCompare = computed(() => selectedVersions.value.length >= 2)

// ==================== Methods ====================
function statusBadge(status: string) {
  const map: Record<string, string> = { active: 'green', backup: 'amber', archived: 'gray' }
  return map[status] || 'blue'
}

function toggleFamily(name: string) {
  expandedFamily.value = expandedFamily.value === name ? null : name
}

function toggleVersion(id: string) {
  const idx = selectedVersions.value.indexOf(id)
  if (idx >= 0) selectedVersions.value.splice(idx, 1)
  else if (selectedVersions.value.length < 4) selectedVersions.value.push(id)
}

function activateVersion(version: StrategyVersion) {
  const family = families.value.find(f => f.name === version.family)
  if (family) {
    family.versions.forEach(v => {
      if (v.status === 'active') v.status = 'backup'
      if (v.id === version.id) v.status = 'active'
    })
  }
}

function archiveVersion(version: StrategyVersion) {
  version.status = 'archived'
}

function renderCharts() {
  if (!showCompare || selectedStrategyData.value.length < 2) return

  // Radar Chart
  if (radarChartRef.value) {
    if (radarChart) radarChart.dispose()
    radarChart = echarts.init(radarChartRef.value)

    const metrics = ['Sharpe', 'Return', 'Win Rate', 'Stability']
    const series = selectedStrategyData.value.map((v, i) => ({
      name: v.version,
      value: [
        v.metrics.sharpe,
        v.metrics.annual_return / 20 * 2,
        v.metrics.win_rate,
        Math.abs(v.metrics.max_drawdown) / 10,
      ],
    }))

    radarChart.setOption({
      title: { text: 'Performance Comparison', left: 'center', textStyle: { fontSize: 12 } },
      tooltip: {},
      legend: { data: selectedStrategyData.value.map(v => v.version), bottom: 0 },
      radar: { indicator: metrics.map(m => ({ name: m, max: 2 })), radius: '60%' },
      series: [{
        type: 'radar',
        data: series,
        areaStyle: { opacity: 0.2 },
      }]
    })
  }

  // Equity Curve Chart
  if (equityChartRef.value) {
    if (equityChart) equityChart.dispose()
    equityChart = echarts.init(equityChartRef.value)

    const dates = ['Day1', 'Day2', 'Day3', 'Day4', 'Day5', 'Day6', 'Day7', 'Day8']
    const series = selectedStrategyData.value.map(v => ({
      name: v.version,
      type: 'line',
      data: v.equity_curve,
      smooth: true,
    }))

    equityChart.setOption({
      title: { text: 'Equity Curve', left: 'center', textStyle: { fontSize: 12 } },
      tooltip: { trigger: 'axis' },
      legend: { data: selectedStrategyData.value.map(v => v.version), bottom: 0 },
      grid: { left: '10%', right: '10%', bottom: '20%' },
      xAxis: { type: 'category', data: dates },
      yAxis: { type: 'value', scale: true },
      series,
    })
  }
}

watch(selectedVersions, () => {
  setTimeout(renderCharts, 100)
})

onMounted(() => {
  renderCharts()
})

onUnmounted(() => {
  radarChart?.dispose()
  equityChart?.dispose()
})
</script>

<template>
  <div class="registry-page">
    <div class="page-header">
      <h2>Strategy Registry</h2>
      <button class="btn btn-primary btn-sm">+ Register Strategy</button>
    </div>

    <!-- Filters -->
    <div class="filters-bar">
      <select v-model="filterEnv" class="filter-select">
        <option value="">All Environments</option>
        <option value="StockSelection">StockSelection</option>
        <option value="MinuteTiming">MinuteTiming</option>
        <option value="Portfolio">Portfolio</option>
      </select>
      <select v-model="filterAgent" class="filter-select">
        <option value="">All Agents</option>
        <option value="PPO">PPO</option>
        <option value="DQN">DQN</option>
        <option value="SAC">SAC</option>
      </select>
      <span class="selection-info">
        Selected: {{ selectedVersions.length }} versions
        <span v-if="showCompare" class="compare-ready">(Ready to compare)</span>
      </span>
    </div>

    <!-- Strategy Families -->
    <div class="families-list">
      <div v-for="family in filteredFamilies" :key="family.name" class="family-card">
        <div class="family-header" @click="toggleFamily(family.name)">
          <span class="family-icon">📁</span>
          <span class="family-name">{{ family.name }}</span>
          <span class="family-meta">{{ family.environment }} + {{ family.agent }}</span>
          <span class="family-count">{{ family.versions.length }} versions</span>
          <span class="expand-icon">{{ expandedFamily === family.name ? '▼' : '▶' }}</span>
        </div>

        <div v-if="expandedFamily === family.name" class="family-content">
          <table class="af">
            <thead>
              <tr>
                <th style="width:40px"></th>
                <th>Version</th>
                <th>Created</th>
                <th>Sharpe</th>
                <th>Return</th>
                <th>MaxDD</th>
                <th>WinRate</th>
                <th>Trades</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="v in family.versions" :key="v.id">
                <td>
                  <input type="checkbox" :checked="selectedVersions.includes(v.id)" @change="toggleVersion(v.id)" />
                </td>
                <td style="font-weight:600">{{ v.version }}</td>
                <td style="color:var(--text2);font-size:12px">{{ v.created_at }}</td>
                <td class="positive">{{ v.metrics.sharpe.toFixed(2) }}</td>
                <td class="positive">{{ v.metrics.annual_return.toFixed(1) }}%</td>
                <td class="negative">{{ v.metrics.max_drawdown.toFixed(1) }}%</td>
                <td>{{ v.metrics.win_rate.toFixed(1) }}%</td>
                <td>{{ v.metrics.total_trades }}</td>
                <td><span class="badge" :class="statusBadge(v.status)">{{ v.status }}</span></td>
                <td>
                  <button v-if="v.status !== 'active'" class="btn btn-xs" @click="activateVersion(v)">Activate</button>
                  <button v-if="v.status === 'active'" class="btn btn-xs btn-gray" @click="archiveVersion(v)">Archive</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- Compare Panel -->
    <div v-if="showCompare" class="compare-panel">
      <h3>Compare ({{ selectedVersions.length }} Strategies)</h3>

      <!-- Metrics Table -->
      <div class="compare-table">
        <table class="af">
          <thead>
            <tr>
              <th>Metric</th>
              <th v-for="v in selectedStrategyData" :key="v.id">{{ v.version }}</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Sharpe</td>
              <td v-for="v in selectedStrategyData" :key="v.id" class="positive">{{ v.metrics.sharpe.toFixed(2) }}</td>
            </tr>
            <tr>
              <td>Annual Return</td>
              <td v-for="v in selectedStrategyData" :key="v.id" class="positive">{{ v.metrics.annual_return.toFixed(1) }}%</td>
            </tr>
            <tr>
              <td>Max Drawdown</td>
              <td v-for="v in selectedStrategyData" :key="v.id" class="negative">{{ v.metrics.max_drawdown.toFixed(1) }}%</td>
            </tr>
            <tr>
              <td>Win Rate</td>
              <td v-for="v in selectedStrategyData" :key="v.id">{{ v.metrics.win_rate.toFixed(1) }}%</td>
            </tr>
            <tr>
              <td>Total Trades</td>
              <td v-for="v in selectedStrategyData" :key="v.id">{{ v.metrics.total_trades }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Charts -->
      <div class="compare-charts">
        <div ref="radarChartRef" class="compare-chart"></div>
        <div ref="equityChartRef" class="compare-chart"></div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.registry-page { padding: 16px; }

.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-header h2 { font-size: 20px; font-weight: 600; margin: 0; }

.filters-bar { display: flex; gap: 12px; align-items: center; margin-bottom: 20px; padding: 12px; background: var(--card); border-radius: 8px; border: 1px solid var(--border); }
.filter-select { padding: 6px 12px; border: 1px solid var(--border); border-radius: 6px; font-size: 13px; }
.selection-info { margin-left: auto; font-size: 13px; color: var(--text2); }
.compare-ready { color: var(--green); font-weight: 600; margin-left: 8px; }

.families-list { display: flex; flex-direction: column; gap: 12px; }
.family-card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
.family-header { display: flex; align-items: center; gap: 12px; padding: 16px; cursor: pointer; transition: background 0.2s; }
.family-header:hover { background: var(--hover); }
.family-icon { font-size: 20px; }
.family-name { font-size: 15px; font-weight: 600; }
.family-meta { font-size: 12px; color: var(--text2); padding: 2px 8px; background: var(--bg); border-radius: 4px; }
.family-count { font-size: 12px; color: var(--text2); margin-left: auto; }
.expand-icon { font-size: 12px; color: var(--text2); }

.family-content { border-top: 1px solid var(--border); padding: 0; }
.family-content table.af { margin: 0; }
.family-content table.af th { background: var(--bg); }
.family-content table.af td { font-size: 11px; }

.compare-panel { margin-top: 24px; background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 20px; }
.compare-panel h3 { font-size: 16px; font-weight: 600; margin: 0 0 16px 0; }

.compare-table { margin-bottom: 20px; overflow-x: auto; }
.compare-table table.af { min-width: 400px; }

.compare-charts { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.compare-chart { height: 280px; }

.positive { color: var(--green); }
.negative { color: var(--red); }
.btn-xs { padding: 4px 8px; font-size: 11px; }
.btn-gray { background: var(--bg); color: var(--text2); }
</style>