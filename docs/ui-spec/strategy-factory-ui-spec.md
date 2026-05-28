# UI Specification: Strategy Factory (策略工厂)

> Feature: 强化学习全流程组件化策略迭代平台
> Module: Agent → Strategy Factory
> Scale: Medium

## 1. Overview

### 1.1 Purpose
策略工厂是一个可视化的强化学习策略研发平台，将RL训练全流程（Environment → Agent → Training → Evaluation → Registry）组件化，支持大量策略的批量创建、并行训练、版本管理和性能对比。

### 1.2 Core Problems Solved
1. **策略迭代效率低**：手动创建和训练策略流程繁琐
2. **训练过程不透明**：无法直观监控多个训练任务的状态和进度
3. **策略管理混乱**：大量策略版本缺乏统一管理和对比机制
4. **组件复用困难**：Environment、Agent等组件无法快速组合

### 1.3 Success Criteria
- 用户可在3步内创建新的策略训练任务
- 支持同时监控10+训练任务的实时状态
- 策略对比可在同一视图展示关键指标差异
- 组件库提供5+预置Environment和3+预置Agent类型

## 2. User Roles & Scenarios

### 2.1 Primary User: Quant Researcher (量化研究员)
**场景1：快速策略迭代**
- 选择预置Environment（如StockSelection）和Agent（如PPO）
- 配置超参数范围
- 启动批量训练（如10个不同参数组合）
- 监控训练进度，查看实时指标曲线
- 对比结果，选择最佳策略注册到策略库

**场景2：自定义组件组合**
- 从组件库拖拽Environment和Agent
- 配置自定义Reward Function
- 设置训练循环参数
- 启动训练并监控

**场景3：策略版本管理**
- 查看策略家族的历史版本
- 对比不同版本的性能指标
- 回滚到历史版本或基于历史版本创建新变体

## 3. Page Structure

### 3.1 Route: `/strategy-factory`
隶属于Agent模块，在MainLayout的sidebar中新增"Strategy Factory"入口。

### 3.2 Sub-pages
| 子页面 | 路径 | 描述 |
|--------|------|------|
| 工厂总览 | `#factory-overview` | 训练任务概览、资源使用、活跃策略统计 |
| 组件库 | `#component-library` | Environment、Agent、Reward Function组件列表 |
| 训练任务 | `#training-jobs` | 创建、管理、监控训练任务 |
| 策略注册表 | `#strategy-registry` | 已注册策略的版本管理和性能对比 |
| 任务详情 | `#job-detail/:id` | 单个训练任务的详细监控面板 |

## 4. Component Design

### 4.1 Factory Overview Page
```
┌─────────────────────────────────────────────────────────┐
│ 策略工厂                                    [+ 新建任务] │
├─────────────────────────────────────────────────────────┤
│ [统计卡片行]                                              │
│ ┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐                │
│ │活跃 │ │今日 │ │已注册│ │最佳 │ │GPU  │                │
│ │任务 │ │完成 │ │策略 │ │Sharpe│ │使用 │                │
│ │  12 │ │  45 │ │ 128 │ │ 2.34│ │ 78% │                │
│ └─────┘ └─────┘ └─────┘ └─────┘ └─────┘                │
├──────────────────────────┬──────────────────────────────┤
│ 活跃任务列表             │ 训练指标趋势                  │
│ ┌──────────────────────┐ │ ┌──────────────────────────┐ │
│ │ 任务 | 状态 | 进度   │ │ │  [ECharts 折线图]        │ │
│ │ J001 | ●●● | 78%    │ │ │  X轴: 时间                │ │
│ │ J002 | ●●○ | 45%    │ │ │  Y轴: Reward/Sharpe       │ │
│ │ J003 | ○○○ | 排队中 │ │ └──────────────────────────┘ │
│ └──────────────────────┘ │                              │
└──────────────────────────┴──────────────────────────────┘
```

### 4.2 Component Library Page
```
┌─────────────────────────────────────────────────────────┐
│ 组件库                                                    │
│ [Tabs: Environments | Agents | Reward Functions]         │
├─────────────────────────────────────────────────────────┤
│ ┌─────────────────┐ ┌─────────────────┐ ┌─────────────┐ │
│ │ StockSelection  │ │ MinuteTiming    │ │ Portfolio   │ │
│ │ 选股环境         │ │ 分钟级择时       │ │ 组合优化     │ │
│ │ 状态: 12维      │ │ 状态: 24维      │ │ 状态: 8维   │ │
│ │ 动作: 连续      │ │ 动作: 离散(9)   │ │ 动作: 连续  │ │
│ │ [使用] [详情]   │ │ [使用] [详情]   │ │ [使用][详情]│ │
│ └─────────────────┘ └─────────────────┘ └─────────────┘ │
│ ┌─────────────────┐ ┌─────────────────┐ ┌─────────────┐ │
│ │ PPO Agent       │ │ DQN Agent       │ │ SAC Agent   │ │
│ │ 近端策略优化     │ │ 深度Q网络       │ │ 柔性动作评论 │ │
│ │ 适合: 连续动作  │ │ 适合: 离散动作  │ │ 适合: 连续  │ │
│ │ [使用] [详情]   │ │ [使用] [详情]   │ │ [使用][详情]│ │
│ └─────────────────┘ └─────────────────┘ └─────────────┘ │
└─────────────────────────────────────────────────────────┘
```

### 4.3 Training Jobs Page
```
┌─────────────────────────────────────────────────────────┐
│ 训练任务                                    [+ 新建任务] │
│ [筛选: 全部状态 ▼] [筛选: 全部类型 ▼] [搜索...] [刷新]   │
├─────────────────────────────────────────────────────────┤
│ ┌─────────────────────────────────────────────────────┐ │
│ │ 任务列表 (Table)                                     │ │
│ │ 任务ID │ 名称 │ 组件 │ 状态 │ 进度 │ 指标 │ 操作    │ │
│ │ J-001 │ sel_v1│PPO+ │ ●●● │ 78% │ S:1.2│ 详情 停止│ │
│ │       │       │Stock│     │     │      │        │ │
│ │ J-002 │ tim_v2│DQN+ │ ●●○ │ 45% │ S:0.8│ 详情 停止│ │
│ │       │       │Time │     │     │      │        │ │
│ └─────────────────────────────────────────────────────┘ │
├─────────────────────────────────────────────────────────┤
│ [批量操作: 启动选中 | 停止选中 | 删除选中]                │
└─────────────────────────────────────────────────────────┘
```

### 4.4 New Job Creation Flow (Modal/Stepper)
```
┌─────────────────────────────────────────────────────────┐
│ 新建训练任务                                              │
│ [Step 1: 选择组件] → [Step 2: 配置参数] → [Step 3: 确认] │
├─────────────────────────────────────────────────────────┤
│ Step 1: 选择组件                                          │
│ Environment: [StockSelection ▼]                          │
│ Agent:       [PPO ▼]                                     │
│ Reward:      [Sharpe-based ▼]                            │
│                                                         │
│ Step 2: 配置参数                                          │
│ 训练轮数:    [1000      ] episodes                       │
│ 学习率:      [0.0003    ]                                │
│ Batch Size:  [64         ]                               │
│ 并行任务数:  [5          ] (批量创建不同参数组合)          │
│                                                         │
│ Step 3: 确认                                              │
│ 将创建 5 个训练任务，参数范围:                             │
│ lr: [0.0001, 0.0003, 0.001, 0.003, 0.01]                │
│ [取消] [创建任务]                                         │
└─────────────────────────────────────────────────────────┘
```

### 4.5 Job Detail Page
```
┌─────────────────────────────────────────────────────────┐
│ ← 返回  任务 J-001: sel_v1                  [停止] [日志]│
├─────────────────────────────────────────────────────────┤
│ [状态卡片]                                               │
│ 状态: ●●● 运行中  │ 进度: 780/1000  │ 耗时: 2h34m       │
├──────────────────┬──────────────────┬───────────────────┤
│ 实时指标曲线     │ 组件配置         │ 策略输出          │
│ ┌──────────────┐ │ Environment:     │ 当前权重:         │
│ │ [Reward]     │ │ StockSelection   │ AAPL: 0.15        │
│ │ [Sharpe]     │ │ Agent: PPO       │ MSFT: 0.12        │
│ │ [Loss]       │ │ Reward: Sharpe   │ GOOGL: 0.10       │
│ │              │ │                  │ ...               │
│ │              │ │ 超参数:          │                   │
│ │              │ │ lr: 0.0003       │                   │
│ │              │ │ batch: 64        │                   │
│ └──────────────┘ │                  │                   │
├──────────────────┴──────────────────┴───────────────────┤
│ 事件日志                                                  │
│ [14:23:01] Episode 780 completed, reward=0.045          │
│ [14:22:58] Episode 779 completed, reward=0.038          │
│ ...                                                       │
└─────────────────────────────────────────────────────────┘
```

### 4.6 Strategy Registry Page
```
┌─────────────────────────────────────────────────────────┐
│ 策略注册表                                [注册新策略]    │
│ [筛选: 全部环境 ▼] [筛选: 全部Agent ▼] [搜索...]         │
├─────────────────────────────────────────────────────────┤
│ 策略家族: StockSelection-PPO                              │
│ ┌─────────────────────────────────────────────────────┐ │
│ │ 版本 │ 创建时间 │ Sharpe │ 收益 │ 回撤 │ 状态 │ 操作│ │
│ │ v1.0 │ 2024-01  │ 1.23   │ 15%  │ -8%  │ 激活 │ 对比│ │
│ │ v1.1 │ 2024-02  │ 1.45   │ 18%  │ -6%  │ 备用 │ 对比│ │
│ │ v1.2 │ 2024-03  │ 1.38   │ 16%  │ -7%  │ 归档 │ 对比│ │
│ └─────────────────────────────────────────────────────┘ │
│                                                         │
│ [对比面板 - 选择2+版本后显示]                             │
│ ┌─────────────────────────────────────────────────────┐ │
│ │ 指标对比雷达图 [ECharts]                              │ │
│ │ 净值曲线对比 [ECharts]                                │ │
│ └─────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────┘
```

## 5. State Management

### 5.1 Reactive State (Vue Composition API)
```typescript
// strategyFactory.ts
interface TrainingJob {
  id: string
  name: string
  environment: string
  agent: string
  reward_fn: string
  status: 'pending' | 'running' | 'completed' | 'failed' | 'stopped'
  progress: number // 0-100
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
}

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
  }
  status: 'active' | 'backup' | 'archived'
  created_at: string
}

// Composables
useTrainingJobs()   // 管理训练任务列表和状态
useJobDetail(id)    // 管理单个任务的实时监控
useStrategyRegistry() // 管理策略版本
useComponentLibrary() // 管理可用组件
```

### 5.2 Auto-refresh Strategy
- 工厂总览页：每10秒刷新任务状态
- 任务详情页：每3秒刷新实时指标
- 策略注册表：手动刷新或策略完成时自动刷新

## 6. API Integration Points

### 6.1 Required API Endpoints (前端需要，后端待实现)
```typescript
// strategyFactoryApi.ts
export const strategyFactoryApi = {
  // 组件库
  getEnvironments: () => api.get('/api/strategy-factory/environments'),
  getAgents: () => api.get('/api/strategy-factory/agents'),
  getRewardFunctions: () => api.get('/api/strategy-factory/rewards'),
  
  // 训练任务
  createJob: (data: CreateJobRequest) => api.post('/api/strategy-factory/jobs', data),
  listJobs: (params?: JobFilterParams) => api.get('/api/strategy-factory/jobs', { params }),
  getJob: (id: string) => api.get(`/api/strategy-factory/jobs/${id}`),
  getJobMetrics: (id: string) => api.get(`/api/strategy-factory/jobs/${id}/metrics`),
  stopJob: (id: string) => api.post(`/api/strategy-factory/jobs/${id}/stop`),
  deleteJob: (id: string) => api.delete(`/api/strategy-factory/jobs/${id}`),
  
  // 策略注册
  listStrategies: (params?: StrategyFilterParams) => api.get('/api/strategy-factory/strategies', { params }),
  registerStrategy: (data: RegisterStrategyRequest) => api.post('/api/strategy-factory/strategies'),
  getStrategyVersions: (family: string) => api.get(`/api/strategy-factory/strategies/${family}/versions`),
  compareStrategies: (ids: string[]) => api.post('/api/strategy-factory/strategies/compare', { ids }),
}
```

### 6.2 Mock Data for UI Development
在API实现前，使用mock数据开发UI组件。

## 7. Integration with Existing System

### 7.1 Router Addition
```typescript
// router/index.ts - 新增路由
{ path: '/strategy-factory', name: 'StrategyFactory', component: () => import('../views/StrategyFactory.vue') },
{ path: '/strategy-factory/jobs', name: 'TrainingJobs', component: () => import('../views/TrainingJobs.vue') },
{ path: '/strategy-factory/jobs/:id', name: 'JobDetail', component: () => import('../views/JobDetail.vue') },
{ path: '/strategy-factory/registry', name: 'StrategyRegistry', component: () => import('../views/StrategyRegistry.vue') },
{ path: '/strategy-factory/components', name: 'ComponentLibrary', component: () => import('../views/ComponentLibrary.vue') },
```

### 7.2 MainLayout Update
在`/agent`的sidebarGroups中新增：
```typescript
'/agent': [
  // ... 现有项
  { key: 'StrategyFactory', label: 'Strategy Factory', path: '/strategy-factory', icon: 'factory' },
  // ...
]
```

### 7.3 Style Consistency
- 使用现有CSS变量（--card, --border, --primary等）
- 表格使用`.af` class
- 按钮使用`.btn`, `.btn-sm`, `.btn-primary`等
- 状态徽章使用`.badge.green/.amber/.red/.blue`

## 8. Responsive Behavior

### 8.1 Breakpoints
- Desktop (>1200px): 完整布局，多列展示
- Tablet (768-1200px): 折叠侧边栏，单列主内容
- Mobile (<768px): 全屏卡片，堆叠布局

### 8.2 Chart Resizing
所有ECharts图表监听window.resize事件，自动重绘。

## 9. Accessibility & UX

### 9.1 Key UX Features
- 任务创建流程使用Stepper引导，降低认知负担
- 实时监控页面使用WebSocket或短轮询，避免手动刷新
- 策略对比支持一键选择，可视化差异
- 批量操作支持，提升大量策略迭代效率

### 9.2 Error Handling
- 训练失败时显示错误原因和日志片段
- 网络断开时显示重连提示
- 表单验证即时反馈

## 10. Prototype Assets

原型代码将放置在 `docs/ui-spec/assets/strategy-factory/` 目录下。
