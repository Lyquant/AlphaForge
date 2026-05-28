# Design Document: Strategy Factory Frontend

> Module: Agent → Strategy Factory
> Type: Frontend Design Doc
> Status: Draft

## 1. Summary

策略工厂前端是一个强化学习全流程可视化管理界面，将RL训练流程（Environment → Agent → Training → Evaluation → Registry）组件化，支持批量策略创建、并行训练监控、版本管理和性能对比。

**设计目标**：
- 3步内创建新训练任务
- 实时监控10+训练任务
- 可视化策略版本对比
- 与现有AlphaForge前端风格一致

## 2. Architecture Alternatives

### Alternative A: Monolithic Vue SFC (Recommended)
**方案**：单页面应用，使用Vue 3 Composition API + 内联组件

**优点**：
- 与现有代码库风格一致（现有views都是单文件组件）
- 无需额外状态管理库，使用Vue reactive/computed
- 开发速度快，维护简单
- 与现有MainLayout无缝集成

**缺点**：
- 组件较多时单文件可能较大
- 状态管理分散在多个composables中

**技术栈**：
- Vue 3 Composition API (`<script setup>`)
- ECharts (已项目依赖)
- Axios (已项目依赖)
- CSS Variables (已项目设计系统)

### Alternative B: Modular Component Library
**方案**：拆分为独立组件库 + 页面组合

**优点**：
- 组件复用性高
- 更清晰的关注点分离
- 便于单元测试

**缺点**：
- 增加项目复杂度
- 与现有简单结构不一致
- 过度设计（当前需求不需要）

**决策**：选择Alternative A，保持与现有代码库一致性。

## 3. Component Structure

```
src/views/
├── StrategyFactory.vue          # 工厂总览页
├── TrainingJobs.vue             # 训练任务列表
├── JobDetail.vue                # 任务详情监控
├── StrategyRegistry.vue         # 策略注册表
└── ComponentLibrary.vue         # 组件库

src/components/strategy-factory/
├── JobCard.vue                  # 任务卡片组件
├── JobTable.vue                 # 任务表格组件
├── MetricChart.vue              # 指标图表组件 (ECharts封装)
├── ComponentCard.vue            # 组件卡片
├── JobStepper.vue               # 新建任务引导
├── StrategyCompare.vue          # 策略对比面板
└── StatusBadge.vue              # 状态徽章
```

## 4. Data Flow

```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐
│  Component  │────▶│  Vue View    │────▶│  ECharts    │
│  Library    │     │  (Reactive)  │     │  Charts     │
└─────────────┘     └──────┬───────┘     └─────────────┘
                           │
                    ┌──────▼───────┐
                    │  Composables │
                    │  (State Mgmt)│
                    └──────┬───────┘
                           │
                    ┌──────▼───────┐
                    │  API Service │
                    │  (Axios)     │
                    └──────┬───────┘
                           │
                    ┌──────▼───────┐
                    │  Backend API │
                    │  (FastAPI)   │
                    └──────────────┘
```

### 4.1 Composables Design

```typescript
// composables/useTrainingJobs.ts
export function useTrainingJobs() {
  const jobs = ref<TrainingJob[]>([])
  const loading = ref(false)
  const filters = ref({ status: '', type: '' })
  
  async function loadJobs() { ... }
  async function createJob(data: CreateJobRequest) { ... }
  async function stopJob(id: string) { ... }
  async function deleteJob(id: string) { ... }
  
  // Auto-refresh
  let refreshInterval: NodeJS.Timeout
  function startAutoRefresh(intervalMs = 10000) { ... }
  function stopAutoRefresh() { ... }
  
  return { jobs, loading, filters, loadJobs, createJob, stopJob, deleteJob, startAutoRefresh, stopAutoRefresh }
}

// composables/useJobDetail.ts
export function useJobDetail(jobId: string) {
  const job = ref<TrainingJob | null>(null)
  const metrics = ref<JobMetrics>({ reward: [], sharpe: [], loss: [] })
  const logs = ref<string[]>([])
  
  async function loadJob() { ... }
  async function loadMetrics() { ... }
  async function loadLogs() { ... }
  
  // Real-time refresh (3s interval)
  function startRealTimeUpdate() { ... }
  
  return { job, metrics, logs, loadJob, loadMetrics, loadLogs, startRealTimeUpdate }
}
```

## 5. Page Implementations

### 5.1 StrategyFactory.vue (工厂总览)

**布局**：
- 顶部：统计卡片行（5个指标）
- 左侧：活跃任务列表（Table）
- 右侧：训练指标趋势（ECharts折线图）

**关键交互**：
- 点击任务跳转到详情页
- 图表显示所有运行中任务的聚合指标
- 自动刷新（10s间隔）

### 5.2 TrainingJobs.vue (训练任务列表)

**布局**：
- 顶部：筛选栏（状态、类型、搜索、刷新）
- 主体：任务表格
- 底部：批量操作栏

**表格列**：
| 列 | 内容 |
|----|------|
| 任务ID | J-001格式 |
| 名称 | 用户定义 |
| 组件 | Env + Agent缩写 |
| 状态 | Badge (running/completed/failed) |
| 进度 | 进度条 + 百分比 |
| 最佳指标 | Sharpe/IC |
| 创建时间 | 相对时间 |
| 操作 | 详情/停止/删除 |

### 5.3 JobDetail.vue (任务详情)

**布局**：
- 顶部：任务信息 + 控制按钮（停止/日志）
- 三栏布局：
  - 左：实时指标曲线（3个ECharts）
  - 中：组件配置 + 超参数
  - 右：当前策略输出（权重分布）
- 底部：事件日志（滚动）

**实时更新**：
- 每3秒拉取最新指标
- 图表动态追加数据点
- 日志实时滚动

### 5.4 StrategyRegistry.vue (策略注册表)

**布局**：
- 顶部：筛选栏 + 注册按钮
- 主体：策略家族列表（可展开版本）
- 对比面板：选择2+版本后显示
  - 雷达图对比
  - 净值曲线对比
  - 指标表格对比

### 5.5 ComponentLibrary.vue (组件库)

**布局**：
- Tabs切换：Environments | Agents | Reward Functions
- 卡片网格布局（3列）
- 每个卡片显示：
  - 组件名称
  - 描述
  - 关键参数（状态维度、动作类型等）
  - 使用按钮

## 6. State Management Details

### 6.1 Reactive Data Models

```typescript
interface TrainingJob {
  id: string
  name: string
  environment: string
  agent: string
  reward_fn: string
  status: 'pending' | 'running' | 'completed' | 'failed' | 'stopped'
  progress: number
  current_episode: number
  total_episodes: number
  metrics: {
    reward: number[]
    sharpe: number[]
    loss: number[]
  }
  config: Record<string, any>
  created_at: string
  started_at?: string
  completed_at?: string
  error?: string
}

interface StrategyVersion {
  id: string
  family: string
  version: string // v1.0, v1.1, etc.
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
  config_snapshot: Record<string, any>
}

interface Component {
  id: string
  name: string
  type: 'environment' | 'agent' | 'reward'
  description: string
  params: ComponentParam[]
  compatible_with: string[] // 兼容的组件类型
}

interface ComponentParam {
  name: string
  type: 'int' | 'float' | 'string' | 'bool' | 'enum'
  default: any
  min?: number
  max?: number
  options?: string[]
  description: string
}
```

### 6.2 Auto-refresh Strategy

```typescript
// 使用setInterval轮询，组件卸载时清理
function useAutoRefresh(fn: () => Promise<void>, intervalMs: number) {
  let interval: NodeJS.Timeout | null = null
  
  function start() {
    stop()
    fn() // 立即执行一次
    interval = setInterval(fn, intervalMs)
  }
  
  function stop() {
    if (interval) {
      clearInterval(interval)
      interval = null
    }
  }
  
  onUnmounted(stop)
  
  return { start, stop }
}
```

## 7. API Service Layer

```typescript
// services/strategyFactory.ts
import axios from 'axios'

const api = axios.create({ baseURL: '', timeout: 15000 })

export const strategyFactoryApi = {
  // 组件库
  getEnvironments: () => api.get('/api/strategy-factory/environments'),
  getAgents: () => api.get('/api/strategy-factory/agents'),
  getRewardFunctions: () => api.get('/api/strategy-factory/rewards'),
  
  // 训练任务
  createJob: (data: any) => api.post('/api/strategy-factory/jobs', data),
  listJobs: (params?: any) => api.get('/api/strategy-factory/jobs', { params }),
  getJob: (id: string) => api.get(`/api/strategy-factory/jobs/${id}`),
  getJobMetrics: (id: string) => api.get(`/api/strategy-factory/jobs/${id}/metrics`),
  stopJob: (id: string) => api.post(`/api/strategy-factory/jobs/${id}/stop`),
  deleteJob: (id: string) => api.delete(`/api/strategy-factory/jobs/${id}`),
  batchStop: (ids: string[]) => api.post('/api/strategy-factory/jobs/batch-stop', { ids }),
  batchDelete: (ids: string[]) => api.post('/api/strategy-factory/jobs/batch-delete', { ids }),
  
  // 策略注册
  listStrategies: (params?: any) => api.get('/api/strategy-factory/strategies', { params }),
  registerStrategy: (data: any) => api.post('/api/strategy-factory/strategies'),
  getStrategyVersions: (family: string) => api.get(`/api/strategy-factory/strategies/${family}/versions`),
  compareStrategies: (ids: string[]) => api.post('/api/strategy-factory/strategies/compare', { ids }),
  activateStrategy: (id: string) => api.post(`/api/strategy-factory/strategies/${id}/activate`),
  archiveStrategy: (id: string) => api.post(`/api/strategy-factory/strategies/${id}/archive`),
}
```

## 8. Router Configuration

```typescript
// router/index.ts - 新增路由
{
  path: '/strategy-factory',
  name: 'StrategyFactory',
  component: () => import('../views/StrategyFactory.vue'),
},
{
  path: '/strategy-factory/jobs',
  name: 'TrainingJobs',
  component: () => import('../views/TrainingJobs.vue'),
},
{
  path: '/strategy-factory/jobs/:id',
  name: 'JobDetail',
  component: () => import('../views/JobDetail.vue'),
},
{
  path: '/strategy-factory/registry',
  name: 'StrategyRegistry',
  component: () => import('../views/StrategyRegistry.vue'),
},
{
  path: '/strategy-factory/components',
  name: 'ComponentLibrary',
  component: () => import('../views/ComponentLibrary.vue'),
},
```

## 9. MainLayout Integration

```typescript
// components/MainLayout.vue - sidebarGroups更新
'/agent': [
  { key: 'Strategies', label: 'Strategies', path: '/pipeline', icon: 'pipeline' },
  { key: 'Workspace', label: 'Workspace', path: '/project', icon: 'workspace' },
  { key: 'StrategyFactory', label: 'Strategy Factory', path: '/strategy-factory', icon: 'factory' },
  { key: 'Scheduler', label: 'Scheduler', path: '/scheduler', icon: 'pipeline' },
  { key: 'Tuning', label: 'Tuning', path: '/tuning', icon: 'experiments' },
  { key: 'Compare', label: 'Compare', path: '/compare', icon: 'compare' },
  { key: 'Backtest', label: 'Backtest', path: '/backtest', icon: 'backtest' },
],

// routeToTop更新
'/strategy-factory': '/agent',
'/strategy-factory/jobs': '/agent',
'/strategy-factory/jobs/:id': '/agent',
'/strategy-factory/registry': '/agent',
'/strategy-factory/components': '/agent',
```

## 10. Style Guidelines

### 10.1 CSS Variables (复用现有)
```css
--bg: #f0f2f5;
--card: #fff;
--text: #1a1a2e;
--text2: #6b7280;
--primary: #3b82f6;
--green: #059669;
--red: #dc2626;
--amber: #f59e0b;
--border: #e5e7eb;
--hover: #f9fafb;
--radius: 10px;
```

### 10.2 New Component Styles
```css
/* 进度条 */
.progress-bar {
  height: 6px;
  background: var(--border);
  border-radius: 3px;
  overflow: hidden;
}
.progress-bar-fill {
  height: 100%;
  background: var(--primary);
  transition: width 0.3s ease;
}

/* 任务卡片 */
.job-card {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px;
  transition: all 0.2s;
}
.job-card:hover {
  box-shadow: 0 2px 8px rgba(0,0,0,0.08);
}

/* 组件卡片 */
.component-card {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px;
  cursor: pointer;
  transition: all 0.2s;
}
.component-card:hover {
  border-color: var(--primary);
  box-shadow: 0 2px 12px rgba(59,130,246,0.15);
}
```

## 11. Mock Data for Development

在API实现前，使用以下mock数据结构开发UI：

```typescript
// mocks/strategyFactory.ts
export const mockJobs = [
  {
    id: 'J-001',
    name: 'sel_ppo_v1',
    environment: 'StockSelection',
    agent: 'PPO',
    reward_fn: 'Sharpe-based',
    status: 'running',
    progress: 78,
    current_episode: 780,
    total_episodes: 1000,
    metrics: {
      reward: [0.01, 0.02, 0.015, 0.03, 0.025, 0.04, 0.035, 0.045],
      sharpe: [0.5, 0.8, 0.9, 1.1, 1.0, 1.2, 1.15, 1.23],
      loss: [0.5, 0.4, 0.35, 0.3, 0.28, 0.25, 0.23, 0.22],
    },
    config: { lr: 0.0003, batch_size: 64, gamma: 0.99 },
    created_at: '2024-03-15T10:00:00Z',
    started_at: '2024-03-15T10:01:00Z',
  },
  // ... more mock jobs
]

export const mockComponents = {
  environments: [
    {
      id: 'env-stock-selection',
      name: 'StockSelection',
      type: 'environment',
      description: '选股环境，每日从股票池选择Top N股票',
      params: [
        { name: 'top_n', type: 'int', default: 10, min: 3, max: 50, description: '选择股票数量' },
        { name: 'universe_size', type: 'int', default: 100, min: 50, max: 500, description: '股票池大小' },
      ],
      compatible_with: ['PPO', 'DQN', 'SAC'],
    },
    // ... more
  ],
  agents: [
    {
      id: 'agent-ppo',
      name: 'PPO',
      type: 'agent',
      description: 'Proximal Policy Optimization，适合连续和离散动作',
      params: [
        { name: 'lr', type: 'float', default: 0.0003, min: 0.00001, max: 0.01, description: '学习率' },
        { name: 'batch_size', type: 'int', default: 64, min: 16, max: 256, description: '批次大小' },
        { name: 'gamma', type: 'float', default: 0.99, min: 0.9, max: 0.999, description: '折扣因子' },
      ],
      compatible_with: ['StockSelection', 'MinuteTiming', 'Portfolio'],
    },
    // ... more
  ],
}
```

## 12. Testing Strategy

### 12.1 Component Testing
- JobCard: 渲染不同状态（running/completed/failed）
- MetricChart: 数据更新时图表重绘
- JobStepper: 表单验证和步骤导航

### 12.2 Integration Testing
- 创建任务流程：选择组件 → 配置参数 → 确认创建
- 任务监控：自动刷新、状态更新
- 策略对比：选择多版本、渲染对比图表

## 13. Performance Considerations

### 13.1 Chart Performance
- ECharts实例复用，避免频繁创建/销毁
- 使用`dataset`模式而非直接更新series.data
- 限制图表数据点数量（最多显示500个点）

### 13.2 List Performance
- 虚拟滚动（如果任务列表超过100条）
- 分页加载（默认显示50条）

### 13.3 Network
- 请求防抖（筛选条件变化时延迟300ms请求）
- 错误重试（网络失败时自动重试1次）

## 14. Future Extensions

### 14.1 WebSocket Support
当前使用轮询，未来可升级为WebSocket实现真正的实时推送。

### 14.2 Distributed Training
支持多机分布式训练任务的监控和协调。

### 14.3 AutoML Integration
集成自动超参优化，自动搜索最佳参数组合。
