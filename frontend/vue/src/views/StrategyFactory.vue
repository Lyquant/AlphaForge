<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import * as echarts from 'echarts'

// ==================== Types ====================
interface StrategyDef {
  id: string
  name: string
  description: string
  features: string[]
  reward: string
  dataSources: string[]
  actionSpace: string
  score: number
  iterationCount: number
  status: 'active' | 'archived'
  created_at: string
}

interface IterationVariant {
  id: string
  name: string
  config: Record<string, any>
  metrics: { sharpe: number; annual_return: number; max_drawdown: number; win_rate: number; score: number }
  status: 'pending' | 'running' | 'completed' | 'failed'
  progress: number
}

interface IterationTask {
  id: string
  name: string
  component: 'features' | 'reward' | 'data' | 'action'
  baseStrategyId: string
  variants: IterationVariant[]
  status: 'draft' | 'running' | 'completed'
  created_at: string
  completed_at?: string
}

interface IterationHistory {
  taskId: string
  taskName: string
  component: string
  bestScore: number
  improvement: number
  date: string
}

// ==================== Mock Data ====================
const availableFeatures = [
  'momentum_5d', 'momentum_20d', 'momentum_60d',
  'volatility_20d', 'volatility_60d',
  'volume_ratio', 'volume_momentum',
  'price_position_20d', 'price_position_60d',
  'ma_ratio_5_20', 'ma_ratio_20_60',
  'rsi_14', 'macd', 'bollinger_position', 'z_score_20d'
]

const availableRewards = [
  { id: 'sharpe_based', name: 'Sharpe-based', params: { window: 20, risk_free: 0.02 } },
  { id: 'pnl_based', name: 'PnL-based', params: { scale: 1.0, penalize_drawdown: true } },
  { id: 'risk_adjusted', name: 'Risk-adjusted', params: { risk_weight: 0.5, target_vol: 0.15 } },
  { id: 'sortino_based', name: 'Sortino-based', params: { window: 20 } },
  { id: 'calmar_based', name: 'Calmar-based', params: { window: 252 } }
]

const availableDataSources = [
  { id: 'daily_price', name: '日线价格', freq: 'daily' },
  { id: 'daily_volume', name: '日线成交量', freq: 'daily' },
  { id: 'minute_5m', name: '5分钟K线', freq: '5min' },
  { id: 'minute_15m', name: '15分钟K线', freq: '15min' },
  { id: 'fundamental', name: '基本面数据', freq: 'quarterly' },
  { id: 'sentiment', name: '市场情绪', freq: 'daily' }
]

const strategies = ref<StrategyDef[]>([
  {
    id: 'S-001', name: 'Momentum-Strategy-v1', description: '动量策略基础版，基于多周期动量信号',
    features: ['momentum_5d', 'momentum_20d', 'volatility_20d', 'volume_ratio'],
    reward: 'sharpe_based',
    dataSources: ['daily_price', 'daily_volume'],
    actionSpace: 'position_control',
    score: 85, iterationCount: 3, status: 'active', created_at: '2024-03-10T10:00:00Z'
  },
  {
    id: 'S-002', name: 'MeanReversion-v1', description: '均值回归策略，基于布林带和RSI',
    features: ['z_score_20d', 'bollinger_position', 'rsi_14'],
    reward: 'pnl_based',
    dataSources: ['daily_price'],
    actionSpace: 'binary_entry_exit',
    score: 72, iterationCount: 1, status: 'active', created_at: '2024-03-12T10:00:00Z'
  },
  {
    id: 'S-003', name: 'TrendFollowing-v1', description: '趋势跟踪策略，基于均线交叉',
    features: ['ma_ratio_5_20', 'ma_ratio_20_60', 'volume_momentum'],
    reward: 'risk_adjusted',
    dataSources: ['daily_price', 'daily_volume'],
    actionSpace: 'position_control',
    score: 68, iterationCount: 0, status: 'active', created_at: '2024-03-14T10:00:00Z'
  }
])

const tasks = ref<IterationTask[]>([
  {
    id: 'T-001', name: '特征组合搜索', component: 'features', baseStrategyId: 'S-001',
    status: 'completed', created_at: '2024-03-15T10:00:00Z', completed_at: '2024-03-15T14:30:00Z',
    variants: [
      { id: 'V-001', name: 'Mom5+Mom20+Vol20', config: { features: ['momentum_5d', 'momentum_20d', 'volatility_20d'] }, metrics: { sharpe: 1.23, annual_return: 15.2, max_drawdown: -8.5, win_rate: 58.3, score: 85 }, status: 'completed', progress: 100 },
      { id: 'V-002', name: 'Mom5+Mom60+Vol60', config: { features: ['momentum_5d', 'momentum_60d', 'volatility_60d'] }, metrics: { sharpe: 1.45, annual_return: 18.1, max_drawdown: -6.2, win_rate: 61.5, score: 92 }, status: 'completed', progress: 100 },
      { id: 'V-003', name: 'Mom20+Vol20+VolRatio', config: { features: ['momentum_20d', 'volatility_20d', 'volume_ratio'] }, metrics: { sharpe: 1.38, annual_return: 16.8, max_drawdown: -7.1, win_rate: 59.8, score: 88 }, status: 'completed', progress: 100 },
      { id: 'V-004', name: 'Mom5+Mom20+Mom60+Vol20', config: { features: ['momentum_5d', 'momentum_20d', 'momentum_60d', 'volatility_20d'] }, metrics: { sharpe: 1.52, annual_return: 19.5, max_drawdown: -5.8, win_rate: 63.2, score: 95 }, status: 'completed', progress: 100 },
      { id: 'V-005', name: 'Mom5+Vol20+PricePos', config: { features: ['momentum_5d', 'volatility_20d', 'price_position_20d'] }, metrics: { sharpe: 1.18, annual_return: 14.1, max_drawdown: -9.2, win_rate: 56.1, score: 80 }, status: 'completed', progress: 100 }
    ]
  },
  {
    id: 'T-002', name: '奖励函数搜索', component: 'reward', baseStrategyId: 'S-001',
    status: 'running', created_at: '2024-03-16T09:00:00Z',
    variants: [
      { id: 'V-006', name: 'Sharpe-Reward', config: { reward: 'sharpe_based', window: 20 }, metrics: { sharpe: 1.23, annual_return: 15.2, max_drawdown: -8.5, win_rate: 58.3, score: 85 }, status: 'completed', progress: 100 },
      { id: 'V-007', name: 'PnL-Reward', config: { reward: 'pnl_based', scale: 1.0 }, metrics: { sharpe: 0.95, annual_return: 12.8, max_drawdown: -12.3, win_rate: 52.1, score: 70 }, status: 'completed', progress: 100 },
      { id: 'V-008', name: 'Risk-Adjusted-Reward', config: { reward: 'risk_adjusted', risk_weight: 0.5 }, metrics: { sharpe: 1.35, annual_return: 16.5, max_drawdown: -7.0, win_rate: 60.2, score: 90 }, status: 'running', progress: 75 },
      { id: 'V-009', name: 'Drawdown-Penalty-Reward', config: { reward: 'pnl_based', penalize_drawdown: true }, metrics: { sharpe: 0, annual_return: 0, max_drawdown: 0, win_rate: 0, score: 0 }, status: 'running', progress: 45 },
      { id: 'V-010', name: 'Sortino-Reward', config: { reward: 'sortino_based', window: 20 }, metrics: { sharpe: 0, annual_return: 0, max_drawdown: 0, win_rate: 0, score: 0 }, status: 'pending', progress: 0 }
    ]
  }
])

// ==================== State ====================
const route = useRoute()
const selectedStrategy = ref<StrategyDef>(strategies.value[0])
const selectedTask = ref<IterationTask | null>(null)
const showNewTask = ref(false)
const showApplyModal = ref(false)
const newTaskStep = ref(1)
const newTaskComponent = ref<'features' | 'reward' | 'data' | 'action'>('features')
const newTaskVariantCount = ref(10)

const featureConfig = ref({ selectedFeatures: [...strategies.value[0].features] })
const rewardConfig = ref({ selectedRewards: ['sharpe_based'] })
const dataConfig = ref({ selectedSources: [...strategies.value[0].dataSources], addSources: [] as string[] })

const chartRef = ref<HTMLElement>()
let chart: echarts.ECharts | null = null
let refreshTimer: ReturnType<typeof setInterval> | null = null

// ==================== Computed ====================
const selectedStrategyTasks = computed(() =>
  tasks.value.filter(t => t.baseStrategyId === selectedStrategy.value.id)
)

const iterationHistory = computed<IterationHistory[]>(() =>
  selectedStrategyTasks.value
    .filter(t => t.status === 'completed')
    .map(t => ({
      taskId: t.id,
      taskName: t.name,
      component: t.component,
      bestScore: Math.max(...t.variants.map(v => v.metrics.score)),
      improvement: Math.max(...t.variants.map(v => v.metrics.score)) - selectedStrategy.value.score,
      date: t.completed_at || t.created_at
    }))
    .sort((a, b) => b.date.localeCompare(a.date))
)

const completedTasks = computed(() => selectedStrategyTasks.value.filter(t => t.status === 'completed'))
const runningTasks = computed(() => selectedStrategyTasks.value.filter(t => t.status === 'running'))

const bestVariant = computed(() => {
  if (!selectedTask.value || selectedTask.value.status !== 'completed') return null
  return [...selectedTask.value.variants].sort((a, b) => b.metrics.score - a.metrics.score)[0]
})

// ==================== Methods ====================
function selectTask(task: IterationTask) {
  selectedTask.value = task
  setTimeout(() => renderChart(), 100)
}

function startNewTask() {
  newTaskStep.value = 1
  newTaskComponent.value = 'features'
  featureConfig.value.selectedFeatures = [...selectedStrategy.value.features]
  rewardConfig.value.selectedRewards = [selectedStrategy.value.reward]
  dataConfig.value.selectedSources = [...selectedStrategy.value.dataSources]
  dataConfig.value.addSources = []
  showNewTask.value = true
}

function nextStep() { if (newTaskStep.value < 3) newTaskStep.value++ }
function prevStep() { if (newTaskStep.value > 1) newTaskStep.value-- }

function generateVariants(): IterationVariant[] {
  const variants: IterationVariant[] = []
  const count = newTaskVariantCount.value

  if (newTaskComponent.value === 'features') {
    for (let i = 0; i < count; i++) {
      const shuffled = [...availableFeatures].sort(() => Math.random() - 0.5)
      const size = Math.max(3, Math.min(featureConfig.value.selectedFeatures.length + 2, shuffled.length))
      const features = shuffled.slice(0, size)
      variants.push({
        id: `V-${Date.now()}-${i}`,
        name: features.slice(0, 3).join('+') + (features.length > 3 ? `+${features.length - 3}more` : ''),
        config: { features },
        metrics: { sharpe: 0, annual_return: 0, max_drawdown: 0, win_rate: 0, score: 0 },
        status: i < 2 ? 'running' : 'pending',
        progress: i === 0 ? 45 : i === 1 ? 20 : 0
      })
    }
  } else if (newTaskComponent.value === 'reward') {
    for (let i = 0; i < count; i++) {
      const reward = availableRewards[i % availableRewards.length]
      variants.push({
        id: `V-${Date.now()}-${i}`,
        name: reward.name,
        config: { reward: reward.id, ...reward.params },
        metrics: { sharpe: 0, annual_return: 0, max_drawdown: 0, win_rate: 0, score: 0 },
        status: i < 2 ? 'running' : 'pending',
        progress: i === 0 ? 45 : i === 1 ? 20 : 0
      })
    }
  } else if (newTaskComponent.value === 'data') {
    for (let i = 0; i < count; i++) {
      const sources = [...dataConfig.value.selectedSources]
      const addCount = Math.min(i + 1, dataConfig.value.addSources.length)
      for (let j = 0; j < addCount; j++) {
        const src = dataConfig.value.addSources[j]
        if (!sources.includes(src)) sources.push(src)
      }
      variants.push({
        id: `V-${Date.now()}-${i}`,
        name: sources.map(s => availableDataSources.find(d => d.id === s)?.name || s).slice(0, 2).join('+'),
        config: { dataSources: sources },
        metrics: { sharpe: 0, annual_return: 0, max_drawdown: 0, win_rate: 0, score: 0 },
        status: i < 2 ? 'running' : 'pending',
        progress: i === 0 ? 45 : i === 1 ? 20 : 0
      })
    }
  }

  return variants
}

function createTask() {
  const componentNames: Record<string, string> = { features: '特征组合搜索', reward: '奖励函数搜索', data: '数据源搜索', action: '动作空间搜索' }

  const newTask: IterationTask = {
    id: `T-${Date.now()}`,
    name: `${componentNames[newTaskComponent.value]}`,
    component: newTaskComponent.value,
    baseStrategyId: selectedStrategy.value.id,
    status: 'running',
    created_at: new Date().toISOString(),
    variants: generateVariants()
  }

  tasks.value.unshift(newTask)
  selectedStrategy.value.iterationCount++
  showNewTask.value = false
  selectTask(newTask)
}

function applyBestVariant() {
  if (!bestVariant.value) return
  showApplyModal.value = true
}

function confirmApply() {
  if (!bestVariant.value || !selectedTask.value) return

  const strategy = strategies.value.find(s => s.id === selectedTask.value?.baseStrategyId)
  if (strategy) {
    if (selectedTask.value.component === 'features') {
      strategy.features = bestVariant.value.config.features
    } else if (selectedTask.value.component === 'reward') {
      strategy.reward = bestVariant.value.config.reward
    } else if (selectedTask.value.component === 'data') {
      strategy.dataSources = bestVariant.value.config.dataSources
    }
    strategy.score = bestVariant.value.metrics.score
    strategy.iterationCount++
  }

  showApplyModal.value = false
}

function statusBadge(status: string) {
  const map: Record<string, string> = { draft: 'blue', running: 'amber', completed: 'green', failed: 'red', pending: 'blue' }
  return map[status] || 'blue'
}

function fmtTime(d: string) { return new Date(d).toLocaleString('zh-CN') }

function renderChart() {
  if (!chartRef.value || !selectedTask.value) return
  if (chart) chart.dispose()
  chart = echarts.init(chartRef.value)

  const completed = selectedTask.value.variants.filter(v => v.status === 'completed')
  const sorted = [...completed].sort((a, b) => b.metrics.score - a.metrics.score)

  chart.setOption({
    title: { text: '变体性能对比', left: 'center', textStyle: { fontSize: 13, color: '#6b7280' } },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: '3%', right: '4%', bottom: '15%', top: '15%', containLabel: true },
    xAxis: { type: 'category', data: sorted.map(v => v.name), axisLabel: { rotate: 30, fontSize: 10 } },
    yAxis: { type: 'value', name: 'Score' },
    series: [{
      type: 'bar',
      data: sorted.map(v => ({
        value: v.metrics.score,
        itemStyle: { color: v.metrics.score >= 90 ? '#059669' : v.metrics.score >= 80 ? '#3b82f6' : '#f59e0b' }
      })),
      label: { show: true, position: 'top', formatter: '{c}' }
    }]
  })
}

function toggleFeature(f: string) {
  const idx = featureConfig.value.selectedFeatures.indexOf(f)
  if (idx >= 0) featureConfig.value.selectedFeatures.splice(idx, 1)
  else featureConfig.value.selectedFeatures.push(f)
}

function toggleDataSource(id: string) {
  const idx = dataConfig.value.addSources.indexOf(id)
  if (idx >= 0) dataConfig.value.addSources.splice(idx, 1)
  else dataConfig.value.addSources.push(id)
}

function simulateProgress() {
  tasks.value.forEach(task => {
    if (task.status === 'running') {
      task.variants.forEach(v => {
        if (v.status === 'running' && v.progress < 100) {
          v.progress = Math.min(100, v.progress + Math.random() * 5)
          if (v.progress >= 100) {
            v.status = 'completed'
            v.metrics = {
              sharpe: 0.8 + Math.random() * 0.8,
              annual_return: 10 + Math.random() * 12,
              max_drawdown: -(5 + Math.random() * 8),
              win_rate: 50 + Math.random() * 15,
              score: Math.round(70 + Math.random() * 30)
            }
          }
        }
      })
      if (task.variants.every(v => v.status === 'completed')) {
        task.status = 'completed'
        task.completed_at = new Date().toISOString()
      }
    }
  })
  if (selectedTask.value) {
    const updated = tasks.value.find(t => t.id === selectedTask.value?.id)
    if (updated) {
      selectedTask.value = updated
      renderChart()
    }
  }
}

// ==================== Lifecycle ====================
watch(() => route.query.strategy, (id) => {
  if (id) {
    const s = strategies.value.find(x => x.id === id)
    if (s) selectedStrategy.value = s
  }
}, { immediate: true })

onMounted(() => {
  renderChart()
  refreshTimer = setInterval(simulateProgress, 3000)
})

onUnmounted(() => {
  if (refreshTimer) clearInterval(refreshTimer)
  chart?.dispose()
})
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Strategy Factory</h2>
      <button class="btn btn-primary btn-sm" @click="startNewTask">+ New Iteration</button>
    </div>

    <div class="factory-layout">
      <!-- Left: Strategy & Task List -->
      <div class="left-panel">
        <div class="panel-section">
          <div class="section-header">Base Strategy</div>
          <select v-model="selectedStrategy" class="select-full">
            <option v-for="s in strategies" :key="s.id" :value="s">{{ s.name }} (Score: {{ s.score }})</option>
          </select>
        </div>

        <div class="panel-section">
          <div class="section-header">Iteration History</div>
          <div v-for="h in iterationHistory" :key="h.taskId" class="history-item" @click="selectTask(tasks.find(t => t.id === h.taskId)!)">
            <div class="history-name">{{ h.taskName }}</div>
            <div class="history-meta">
              <span class="badge green">{{ h.component }}</span>
              <span class="score-change" :class="h.improvement >= 0 ? 'positive' : 'negative'">
                {{ h.improvement >= 0 ? '+' : '' }}{{ h.improvement }}
              </span>
            </div>
          </div>
          <div v-if="iterationHistory.length === 0" class="empty-small">No iteration history</div>
        </div>

        <div class="panel-section">
          <div class="section-header">Running ({{ runningTasks.length }})</div>
          <div v-for="t in runningTasks" :key="t.id" class="task-item running" @click="selectTask(t)">
            <div class="task-name">{{ t.name }}</div>
            <div class="task-meta">
              <span class="badge amber">running</span>
              <span>{{ t.variants.filter(v => v.status === 'completed').length }}/{{ t.variants.length }}</span>
            </div>
          </div>
        </div>

        <div class="panel-section">
          <div class="section-header">Completed ({{ completedTasks.length }})</div>
          <div v-for="t in completedTasks" :key="t.id" class="task-item" @click="selectTask(t)">
            <div class="task-name">{{ t.name }}</div>
            <div class="task-meta">
              <span class="badge green">completed</span>
              <span>Best: {{ Math.max(...t.variants.map(v => v.metrics.score)) }}</span>
            </div>
          </div>
        </div>
      </div>

      <!-- Center: Task Details & Variants -->
      <div class="center-panel">
        <div v-if="!selectedTask" class="empty-state">
          <div style="font-size:48px;margin-bottom:16px">🏭</div>
          <div style="font-size:16px;font-weight:600;margin-bottom:8px">Strategy Factory</div>
          <div style="color:var(--text2)">Select a task or create a new iteration</div>
        </div>

        <template v-else>
          <div class="task-header">
            <div>
              <h3 style="margin:0">{{ selectedTask.name }}</h3>
              <div style="font-size:12px;color:var(--text2)">Component: {{ selectedTask.component }} | Variants: {{ selectedTask.variants.length }} | Created: {{ fmtTime(selectedTask.created_at) }}</div>
            </div>
            <div style="display:flex;gap:8px;align-items:center">
              <span class="badge" :class="statusBadge(selectedTask.status)">{{ selectedTask.status }}</span>
              <button v-if="selectedTask.status === 'completed' && bestVariant" class="btn btn-primary btn-sm" @click="applyBestVariant">Apply Best</button>
            </div>
          </div>

          <div class="variants-table">
            <table class="af">
              <thead>
                <tr>
                  <th>Rank</th>
                  <th>Variant</th>
                  <th>Config Diff</th>
                  <th>Sharpe</th>
                  <th>Ann.Return</th>
                  <th>MaxDD</th>
                  <th>WinRate</th>
                  <th>Score</th>
                  <th>Status</th>
                  <th>Progress</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(v, i) in [...selectedTask.variants].sort((a, b) => b.metrics.score - a.metrics.score)" :key="v.id">
                  <td style="font-weight:700;color:var(--primary)">{{ i + 1 }}</td>
                  <td style="font-weight:500">{{ v.name }}</td>
                  <td>
                    <div class="config-diff">
                      <template v-if="v.config.features">
                        <span v-for="f in v.config.features.slice(0, 2)" :key="f" class="config-tag">{{ f }}</span>
                        <span v-if="v.config.features.length > 2" class="config-tag">+{{ v.config.features.length - 2 }}</span>
                      </template>
                      <template v-else-if="v.config.reward">
                        <span class="config-tag">{{ v.config.reward }}</span>
                      </template>
                      <template v-else-if="v.config.dataSources">
                        <span v-for="d in v.config.dataSources.slice(0, 2)" :key="d" class="config-tag">{{ d }}</span>
                      </template>
                    </div>
                  </td>
                  <td class="positive">{{ v.metrics.sharpe ? v.metrics.sharpe.toFixed(3) : '--' }}</td>
                  <td class="positive">{{ v.metrics.annual_return ? v.metrics.annual_return.toFixed(1) + '%' : '--' }}</td>
                  <td class="negative">{{ v.metrics.max_drawdown ? v.metrics.max_drawdown.toFixed(1) + '%' : '--' }}</td>
                  <td>{{ v.metrics.win_rate ? v.metrics.win_rate.toFixed(1) + '%' : '--' }}</td>
                  <td style="font-weight:700">{{ v.metrics.score || '--' }}</td>
                  <td><span class="badge" :class="statusBadge(v.status)">{{ v.status }}</span></td>
                  <td>
                    <div class="progress-bar"><div class="progress-fill" :style="{ width: v.progress + '%' }"></div></div>
                    <span style="font-size:11px;color:var(--text2)">{{ Math.round(v.progress) }}%</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </div>

      <!-- Right: Chart & Analysis -->
      <div class="right-panel">
        <div v-if="selectedTask" class="chart-section">
          <div ref="chartRef" style="height:280px"></div>
        </div>

        <div v-if="bestVariant" class="best-section">
          <div class="section-header">🏆 Best Variant</div>
          <div class="best-card">
            <div class="best-name">{{ bestVariant.name }}</div>
            <div class="best-metrics">
              <div class="best-metric"><span class="best-label">Sharpe</span><span class="best-value">{{ bestVariant.metrics.sharpe.toFixed(3) }}</span></div>
              <div class="best-metric"><span class="best-label">Return</span><span class="best-value">{{ bestVariant.metrics.annual_return.toFixed(1) }}%</span></div>
              <div class="best-metric"><span class="best-label">MaxDD</span><span class="best-value">{{ bestVariant.metrics.max_drawdown.toFixed(1) }}%</span></div>
              <div class="best-metric"><span class="best-label">Score</span><span class="best-value highlight">{{ bestVariant.metrics.score }}</span></div>
            </div>
            <div class="best-config">
              <div style="font-size:11px;color:var(--text2);margin-bottom:4px">Config:</div>
              <code>{{ JSON.stringify(bestVariant.config, null, 2) }}</code>
            </div>
          </div>
        </div>

        <div class="current-strategy">
          <div class="section-header">Current Strategy Config</div>
          <div class="config-section">
            <div class="config-label">Features ({{ selectedStrategy.features.length }})</div>
            <div class="config-tags">
              <span v-for="f in selectedStrategy.features" :key="f" class="config-tag">{{ f }}</span>
            </div>
          </div>
          <div class="config-section">
            <div class="config-label">Reward</div>
            <div class="config-tags"><span class="config-tag">{{ selectedStrategy.reward }}</span></div>
          </div>
          <div class="config-section">
            <div class="config-label">Data Sources ({{ selectedStrategy.dataSources.length }})</div>
            <div class="config-tags">
              <span v-for="d in selectedStrategy.dataSources" :key="d" class="config-tag">{{ d }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- New Task Modal (3 Steps) -->
    <div v-if="showNewTask" class="modal-overlay modal-large" @click.self="showNewTask = false">
      <div class="modal-content">
        <div class="modal-steps">
          <div class="step" :class="{ active: newTaskStep >= 1, current: newTaskStep === 1 }">1. Type</div>
          <div class="step" :class="{ active: newTaskStep >= 2, current: newTaskStep === 2 }">2. Config</div>
          <div class="step" :class="{ active: newTaskStep >= 3, current: newTaskStep === 3 }">3. Confirm</div>
        </div>

        <!-- Step 1: Select Component Type -->
        <div v-if="newTaskStep === 1" class="step-content">
          <h3>Select Iteration Type</h3>
          <div class="type-grid">
            <div class="type-card" :class="{ selected: newTaskComponent === 'features' }" @click="newTaskComponent = 'features'">
              <div class="type-icon">📊</div>
              <div class="type-name">Feature Iteration</div>
              <div class="type-desc">搜索最优特征组合</div>
            </div>
            <div class="type-card" :class="{ selected: newTaskComponent === 'reward' }" @click="newTaskComponent = 'reward'">
              <div class="type-icon">🎯</div>
              <div class="type-name">Reward Iteration</div>
              <div class="type-desc">搜索最优奖励函数</div>
            </div>
            <div class="type-card" :class="{ selected: newTaskComponent === 'data' }" @click="newTaskComponent = 'data'">
              <div class="type-icon">📡</div>
              <div class="type-name">Data Iteration</div>
              <div class="type-desc">多频率/多数据源组合</div>
            </div>
            <div class="type-card" :class="{ selected: newTaskComponent === 'action' }" @click="newTaskComponent = 'action'">
              <div class="type-icon">🎮</div>
              <div class="type-name">Action Iteration</div>
              <div class="type-desc">搜索最优动作空间</div>
            </div>
          </div>
        </div>

        <!-- Step 2: Configure Search Space -->
        <div v-if="newTaskStep === 2" class="step-content">
          <h3>Configure Search Space</h3>

          <div v-if="newTaskComponent === 'features'" class="config-panel">
            <div class="config-panel-header">
              <span>Feature Pool</span>
              <span class="badge blue">{{ featureConfig.selectedFeatures.length }} selected</span>
            </div>
            <div class="feature-grid">
              <div v-for="f in availableFeatures" :key="f" class="feature-item" :class="{ selected: featureConfig.selectedFeatures.includes(f) }" @click="toggleFeature(f)">
                <span class="feature-check">{{ featureConfig.selectedFeatures.includes(f) ? '✓' : '○' }}</span>
                <span class="feature-name">{{ f }}</span>
              </div>
            </div>
          </div>

          <div v-if="newTaskComponent === 'reward'" class="config-panel">
            <div class="config-panel-header"><span>Reward Functions to Test</span></div>
            <div class="reward-list">
              <div v-for="r in availableRewards" :key="r.id" class="reward-item" :class="{ selected: rewardConfig.selectedRewards.includes(r.id) }" @click="rewardConfig.selectedRewards.includes(r.id) ? rewardConfig.selectedRewards = rewardConfig.selectedRewards.filter(x => x !== r.id) : rewardConfig.selectedRewards.push(r.id)">
                <span class="reward-name">{{ r.name }}</span>
                <span class="reward-params">{{ JSON.stringify(r.params) }}</span>
              </div>
            </div>
          </div>

          <div v-if="newTaskComponent === 'data'" class="config-panel">
            <div class="config-panel-header"><span>Add Data Sources</span></div>
            <div class="data-list">
              <div v-for="d in availableDataSources" :key="d.id" class="data-item">
                <span class="data-name">{{ d.name }}</span>
                <span class="data-freq">{{ d.freq }}</span>
                <span v-if="dataConfig.selectedSources.includes(d.id)" class="badge green">current</span>
                <button v-else class="btn btn-xs" @click="toggleDataSource(d.id)">{{ dataConfig.addSources.includes(d.id) ? 'Remove' : 'Add' }}</button>
              </div>
            </div>
          </div>

          <div class="variant-count">
            <label>Variant Count:</label>
            <input v-model.number="newTaskVariantCount" type="number" class="input-sm" min="2" max="50" />
          </div>
        </div>

        <!-- Step 3: Confirm -->
        <div v-if="newTaskStep === 3" class="step-content">
          <h3>Confirm & Run</h3>
          <div class="confirm-summary">
            <div class="summary-row"><span>Base Strategy:</span><strong>{{ selectedStrategy.name }}</strong></div>
            <div class="summary-row"><span>Iteration Type:</span><strong>{{ newTaskComponent }}</strong></div>
            <div class="summary-row"><span>Variant Count:</span><strong>{{ newTaskVariantCount }}</strong></div>
            <div class="summary-row" v-if="newTaskComponent === 'features'">
              <span>Features:</span>
              <div class="config-tags">
                <span v-for="f in featureConfig.selectedFeatures" :key="f" class="config-tag">{{ f }}</span>
              </div>
            </div>
            <div class="summary-row" v-if="newTaskComponent === 'data' && dataConfig.addSources.length">
              <span>Add Sources:</span>
              <div class="config-tags">
                <span v-for="d in dataConfig.addSources" :key="d" class="config-tag">{{ d }}</span>
              </div>
            </div>
          </div>
        </div>

        <div class="dialog-actions">
          <button class="btn btn-sm" @click="showNewTask = false">Cancel</button>
          <button v-if="newTaskStep > 1" class="btn btn-sm" @click="prevStep">Back</button>
          <button v-if="newTaskStep < 3" class="btn btn-primary btn-sm" @click="nextStep">Next</button>
          <button v-if="newTaskStep === 3" class="btn btn-primary btn-sm" @click="createTask">Create & Run</button>
        </div>
      </div>
    </div>

    <!-- Apply Best Modal -->
    <div v-if="showApplyModal && bestVariant" class="modal-overlay" @click.self="showApplyModal = false">
      <div class="modal-content">
        <h3>Apply Best Variant</h3>
        <div class="apply-summary">
          <div class="apply-row"><span>Variant:</span><strong>{{ bestVariant.name }}</strong></div>
          <div class="apply-row"><span>Score:</span><strong class="positive">{{ bestVariant.metrics.score }}</strong></div>
          <div class="apply-row"><span>Improvement:</span><strong class="positive">+{{ bestVariant.metrics.score - selectedStrategy.score }}</strong></div>
        </div>
        <div class="apply-config">
          <div style="font-size:11px;color:var(--text2);margin-bottom:4px">New Config:</div>
          <code>{{ JSON.stringify(bestVariant.config, null, 2) }}</code>
        </div>
        <div class="dialog-actions">
          <button class="btn btn-sm" @click="showApplyModal = false">Cancel</button>
          <button class="btn btn-primary btn-sm" @click="confirmApply">Confirm Apply</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.factory-layout { display: grid; grid-template-columns: 280px 1fr 320px; gap: 16px; height: calc(100vh - 140px); }
.left-panel, .center-panel, .right-panel { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); display: flex; flex-direction: column; overflow: hidden; }
.panel-section { padding: 12px; border-bottom: 1px solid var(--border); }
.section-header { font-size: 11px; font-weight: 600; color: var(--text2); text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 8px; }
.select-full { width: 100%; padding: 6px 8px; font-size: 13px; border: 1px solid var(--border); border-radius: 6px; }

.history-item { padding: 10px; border-radius: 6px; cursor: pointer; margin-bottom: 4px; transition: all 0.1s; }
.history-item:hover { background: var(--hover); }
.history-name { font-size: 13px; font-weight: 500; margin-bottom: 4px; }
.history-meta { display: flex; gap: 8px; align-items: center; font-size: 11px; }
.score-change { font-weight: 600; }

.task-item { padding: 10px; border-radius: 6px; cursor: pointer; margin-bottom: 4px; transition: all 0.1s; }
.task-item:hover { background: var(--hover); }
.task-name { font-size: 13px; font-weight: 500; margin-bottom: 4px; }
.task-meta { display: flex; gap: 8px; align-items: center; font-size: 11px; }
.task-item.running { border-left: 3px solid var(--amber); }

.empty-state { display: flex; flex-direction: column; align-items: center; justify-content: center; height: 100%; color: var(--text2); }
.empty-small { font-size: 12px; color: var(--text2); padding: 8px; }

.task-header { padding: 16px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: flex-start; }
.variants-table { flex: 1; overflow-y: auto; padding: 0 16px 16px; }

.progress-bar { height: 6px; background: var(--border); border-radius: 3px; overflow: hidden; margin-bottom: 4px; }
.progress-fill { height: 100%; background: var(--primary); transition: width 0.3s ease; }

.chart-section { padding: 16px; border-bottom: 1px solid var(--border); }
.best-section { padding: 16px; border-bottom: 1px solid var(--border); }
.best-card { background: var(--selected-bg); border: 1px solid #3b82f6; border-radius: var(--radius); padding: 16px; }
.best-name { font-size: 15px; font-weight: 700; margin-bottom: 12px; }
.best-metrics { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 12px; }
.best-metric { display: flex; flex-direction: column; }
.best-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.best-value { font-size: 18px; font-weight: 700; }
.best-value.highlight { color: var(--green); }
.best-config code { font-size: 11px; background: rgba(0,0,0,0.05); padding: 8px; border-radius: 4px; display: block; }

.current-strategy { padding: 16px; flex: 1; overflow-y: auto; }
.config-section { margin-bottom: 12px; }
.config-label { font-size: 11px; color: var(--text2); margin-bottom: 4px; }
.config-tags { display: flex; flex-wrap: wrap; gap: 4px; }
.config-tag { font-size: 10px; padding: 2px 6px; background: var(--selected-bg); color: var(--primary); border-radius: 3px; font-family: monospace; }

.config-diff { display: flex; flex-wrap: wrap; gap: 2px; }

.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal-content { background: var(--card); border-radius: var(--radius); padding: 24px; width: 500px; max-width: 90vw; max-height: 90vh; overflow-y: auto; }
.modal-large .modal-content { width: 700px; }
.modal-content h3 { font-size: 16px; font-weight: 600; margin-bottom: 16px; }

.modal-steps { display: flex; gap: 8px; margin-bottom: 20px; }
.step { flex: 1; padding: 8px; text-align: center; font-size: 12px; color: var(--text2); border-radius: 6px; background: var(--bg); }
.step.active { background: var(--selected-bg); color: var(--primary); }
.step.current { font-weight: 600; }

.type-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.type-card { padding: 16px; border: 2px solid var(--border); border-radius: var(--radius); cursor: pointer; text-align: center; transition: all 0.2s; }
.type-card:hover { border-color: var(--primary); }
.type-card.selected { border-color: var(--primary); background: var(--selected-bg); }
.type-icon { font-size: 32px; margin-bottom: 8px; }
.type-name { font-size: 14px; font-weight: 600; margin-bottom: 4px; }
.type-desc { font-size: 12px; color: var(--text2); }

.config-panel { margin-bottom: 16px; }
.config-panel-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.feature-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; max-height: 200px; overflow-y: auto; }
.feature-item { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 4px; cursor: pointer; font-size: 12px; font-family: monospace; }
.feature-item:hover { background: var(--hover); }
.feature-item.selected { background: var(--selected-bg); }
.feature-check { color: var(--primary); font-weight: 600; }

.reward-list { display: flex; flex-direction: column; gap: 6px; }
.reward-item { padding: 10px; border: 1px solid var(--border); border-radius: 6px; cursor: pointer; }
.reward-item:hover { background: var(--hover); }
.reward-item.selected { border-color: var(--primary); background: var(--selected-bg); }
.reward-name { font-size: 13px; font-weight: 500; }
.reward-params { font-size: 11px; color: var(--text2); font-family: monospace; }

.data-list { display: flex; flex-direction: column; gap: 6px; }
.data-item { display: flex; align-items: center; gap: 8px; padding: 8px; border-radius: 6px; font-size: 13px; }
.data-freq { font-size: 11px; color: var(--text2); }

.variant-count { display: flex; align-items: center; gap: 8px; margin-top: 12px; }
.variant-count label { font-size: 13px; color: var(--text2); }
.input-sm { width: 60px; padding: 4px 8px; font-size: 13px; border: 1px solid var(--border); border-radius: 4px; }

.confirm-summary { background: var(--bg); border-radius: var(--radius); padding: 16px; }
.summary-row { display: flex; gap: 12px; margin-bottom: 8px; font-size: 13px; }
.summary-row span { color: var(--text2); min-width: 100px; }

.apply-summary { background: var(--bg); border-radius: var(--radius); padding: 12px; margin-bottom: 12px; }
.apply-row { display: flex; justify-content: space-between; font-size: 13px; margin-bottom: 4px; }
.apply-config code { font-size: 11px; background: rgba(0,0,0,0.05); padding: 8px; border-radius: 4px; display: block; }

.dialog-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
</style>
