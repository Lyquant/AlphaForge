<script setup lang="ts">
import { ref } from 'vue'

// ==================== Types ====================
interface ComponentParam {
  name: string
  type: 'int' | 'float' | 'string' | 'bool' | 'enum'
  default: any
  min?: number
  max?: number
  options?: string[]
  description: string
}

interface Component {
  id: string
  name: string
  type: 'environment' | 'agent' | 'reward'
  description: string
  state_dim?: number
  action_type?: string
  params: ComponentParam[]
  compatible_with: string[]
}

// ==================== Mock Data ====================
const environments = ref<Component[]>([
  {
    id: 'env-stock-selection',
    name: 'StockSelection',
    type: 'environment',
    description: '选股环境，每日从股票池选择Top N股票进行组合配置',
    state_dim: 12,
    action_type: 'Discrete (Top N)',
    params: [
      { name: 'top_n', type: 'int', default: 10, min: 3, max: 50, description: '选择股票数量' },
      { name: 'universe_size', type: 'int', default: 100, min: 50, max: 500, description: '股票池大小' },
      { name: 'rebalance_freq', type: 'enum', default: 'daily', options: ['daily', 'weekly', 'monthly'], description: '调仓频率' },
    ],
    compatible_with: ['PPO', 'DQN', 'SAC', 'A2C'],
  },
  {
    id: 'env-minute-timing',
    name: 'MinuteTiming',
    type: 'environment',
    description: '分钟级择时环境，基于分钟K线数据进行短期交易决策',
    state_dim: 24,
    action_type: 'Discrete (9 actions)',
    params: [
      { name: 'timeframe', type: 'int', default: 5, min: 1, max: 60, description: '时间周期(分钟)' },
      { name: 'lookback', type: 'int', default: 20, min: 5, max: 100, description: '回看周期' },
      { name: 'holding_period', type: 'int', default: 1, min: 1, max: 10, description: '持仓周期' },
    ],
    compatible_with: ['PPO', 'DQN'],
  },
  {
    id: 'env-portfolio',
    name: 'Portfolio',
    type: 'environment',
    description: '组合优化环境，支持多资产组合的权重配置和优化',
    state_dim: 8,
    action_type: 'Continuous',
    params: [
      { name: 'assets', type: 'int', default: 20, min: 5, max: 100, description: '资产数量' },
      { name: 'max_weight', type: 'float', default: 0.2, min: 0.05, max: 0.5, description: '单资产最大权重' },
      { name: 'allow_short', type: 'bool', default: false, description: '允许做空' },
    ],
    compatible_with: ['SAC', 'PPO', 'A2C'],
  },
  {
    id: 'env-factor-exposure',
    name: 'FactorExposure',
    type: 'environment',
    description: '因子暴露环境，通过调整因子暴露度进行风险控制',
    state_dim: 16,
    action_type: 'Continuous',
    params: [
      { name: 'factors', type: 'enum', default: 'all', options: ['all', 'size', 'value', 'momentum'], description: '因子类型' },
      { name: 'target_exposure', type: 'float', default: 0, min: -1, max: 1, description: '目标暴露度' },
    ],
    compatible_with: ['SAC', 'PPO'],
  },
])

const agents = ref<Component[]>([
  {
    id: 'agent-ppo',
    name: 'PPO',
    type: 'agent',
    description: 'Proximal Policy Optimization，适合连续和离散动作，稳定性好',
    params: [
      { name: 'lr', type: 'float', default: 0.0003, min: 0.00001, max: 0.01, description: '学习率' },
      { name: 'batch_size', type: 'int', default: 64, min: 16, max: 256, description: '批次大小' },
      { name: 'gamma', type: 'float', default: 0.99, min: 0.9, max: 0.999, description: '折扣因子' },
      { name: 'clip_ratio', type: 'float', default: 0.2, min: 0.1, max: 0.3, description: '裁剪比率' },
      { name: 'entropy_coef', type: 'float', default: 0.01, min: 0, max: 0.1, description: '熵系数' },
    ],
    compatible_with: ['StockSelection', 'MinuteTiming', 'Portfolio', 'FactorExposure'],
  },
  {
    id: 'agent-dqn',
    name: 'DQN',
    type: 'agent',
    description: 'Deep Q-Network，适合离散动作空间，样本效率高',
    params: [
      { name: 'lr', type: 'float', default: 0.001, min: 0.0001, max: 0.01, description: '学习率' },
      { name: 'batch_size', type: 'int', default: 32, min: 16, max: 128, description: '批次大小' },
      { name: 'gamma', type: 'float', default: 0.95, min: 0.9, max: 0.999, description: '折扣因子' },
      { name: 'epsilon', type: 'float', default: 1.0, min: 0, max: 1, description: '探索率' },
      { name: 'target_update_freq', type: 'int', default: 1000, min: 100, max: 10000, description: '目标网络更新频率' },
    ],
    compatible_with: ['StockSelection', 'MinuteTiming'],
  },
  {
    id: 'agent-sac',
    name: 'SAC',
    type: 'agent',
    description: 'Soft Actor-Critic，适合连续动作，自动化熵调节',
    params: [
      { name: 'lr', type: 'float', default: 0.0003, min: 0.00001, max: 0.01, description: '学习率' },
      { name: 'batch_size', type: 'int', default: 256, min: 64, max: 512, description: '批次大小' },
      { name: 'gamma', type: 'float', default: 0.99, min: 0.9, max: 0.999, description: '折扣因子' },
      { name: 'tau', type: 'float', default: 0.005, min: 0.001, max: 0.1, description: '软更新系数' },
      { name: 'entropy_target', type: 'float', default: -1, description: '熵目标' },
    ],
    compatible_with: ['StockSelection', 'Portfolio', 'FactorExposure'],
  },
  {
    id: 'agent-a2c',
    name: 'A2C',
    type: 'agent',
    description: 'Advantage Actor-Critic，简单高效，适合大规模并行训练',
    params: [
      { name: 'lr', type: 'float', default: 0.0005, min: 0.0001, max: 0.01, description: '学习率' },
      { name: 'workers', type: 'int', default: 8, min: 1, max: 32, description: '并行worker数' },
      { name: 'gamma', type: 'float', default: 0.99, min: 0.9, max: 0.999, description: '折扣因子' },
      { name: 'value_loss_coef', type: 'float', default: 0.5, min: 0.1, max: 1, description: '价值损失系数' },
    ],
    compatible_with: ['StockSelection', 'Portfolio'],
  },
])

const rewards = ref<Component[]>([
  {
    id: 'reward-sharpe',
    name: 'Sharpe-based',
    type: 'reward',
    description: '基于夏普比率的奖励函数，鼓励风险调整收益',
    params: [
      { name: 'window', type: 'int', default: 20, min: 5, max: 252, description: '计算窗口(天)' },
      { name: 'risk_free', type: 'float', default: 0.02, min: 0, max: 0.1, description: '无风险利率' },
    ],
    compatible_with: ['StockSelection', 'MinuteTiming', 'Portfolio'],
  },
  {
    id: 'reward-pnl',
    name: 'PnL-based',
    type: 'reward',
    description: '基于盈亏的奖励函数，简单直接',
    params: [
      { name: 'scale', type: 'float', default: 1.0, min: 0.1, max: 10, description: '缩放因子' },
      { name: 'penalize_drawdown', type: 'bool', default: true, description: '是否惩罚回撤' },
      { name: 'dd_penalty', type: 'float', default: 0.1, min: 0, max: 1, description: '回撤惩罚系数' },
    ],
    compatible_with: ['StockSelection', 'MinuteTiming'],
  },
  {
    id: 'reward-risk-adjusted',
    name: 'Risk-adjusted',
    type: 'reward',
    description: '风险调整收益，综合考虑收益和波动率',
    params: [
      { name: 'risk_weight', type: 'float', default: 0.5, min: 0, max: 1, description: '风险权重' },
      { name: 'target_vol', type: 'float', default: 0.15, min: 0.05, max: 0.3, description: '目标波动率' },
    ],
    compatible_with: ['StockSelection', 'Portfolio', 'FactorExposure'],
  },
  {
    id: 'reward-sortino',
    name: 'Sortino-based',
    type: 'reward',
    description: '基于索提诺比率，只考虑下行风险',
    params: [
      { name: 'window', type: 'int', default: 20, min: 5, max: 252, description: '计算窗口(天)' },
      { name: 'target_return', type: 'float', default: 0, description: '目标收益' },
    ],
    compatible_with: ['StockSelection', 'Portfolio'],
  },
  {
    id: 'reward-calmar',
    name: 'Calmar-based',
    type: 'reward',
    description: '基于卡玛比率，关注最大回撤',
    params: [
      { name: 'window', type: 'int', default: 252, min: 60, max: 504, description: '计算窗口(天)' },
    ],
    compatible_with: ['StockSelection', 'Portfolio'],
  },
])

// ==================== State ====================
const activeTab = ref<'environments' | 'agents' | 'rewards'>('environments')
const selectedComponent = ref<Component | null>(null)

const currentComponents = () => {
  if (activeTab.value === 'environments') return environments.value
  if (activeTab.value === 'agents') return agents.value
  return rewards.value
}

function selectComponent(comp: Component) {
  selectedComponent.value = selectedComponent.value?.id === comp.id ? null : comp
}

function useComponent(comp: Component) {
  alert(`Use ${comp.name} - Navigate to create job with this component`)
}

function paramTypeLabel(type: string) {
  const map: Record<string, string> = { int: 'Integer', float: 'Float', string: 'String', bool: 'Boolean', enum: 'Enum' }
  return map[type] || type
}
</script>

<template>
  <div class="component-library-page">
    <div class="page-header">
      <h2>Component Library</h2>
    </div>

    <!-- Tabs -->
    <div class="tabs-bar">
      <button class="tab" :class="{ active: activeTab === 'environments' }" @click="activeTab = 'environments'">
        Environments ({{ environments.length }})
      </button>
      <button class="tab" :class="{ active: activeTab === 'agents' }" @click="activeTab = 'agents'">
        Agents ({{ agents.length }})
      </button>
      <button class="tab" :class="{ active: activeTab === 'rewards' }" @click="activeTab = 'rewards'">
        Reward Functions ({{ rewards.length }})
      </button>
    </div>

    <!-- Component Grid -->
    <div class="component-grid">
      <div
        v-for="comp in currentComponents()"
        :key="comp.id"
        class="component-card"
        :class="{ selected: selectedComponent?.id === comp.id }"
        @click="selectComponent(comp)"
      >
        <div class="card-header">
          <div class="card-icon">
            {{ activeTab === 'environments' ? '🏛️' : activeTab === 'agents' ? '🤖' : '🎯' }}
          </div>
          <div class="card-title">
            <h4>{{ comp.name }}</h4>
            <p class="card-desc">{{ comp.description }}</p>
          </div>
        </div>

        <div class="card-meta">
          <span v-if="comp.state_dim" class="meta-item">
            <span class="meta-label">State:</span>
            <span class="meta-value">{{ comp.state_dim }}D</span>
          </span>
          <span v-if="comp.action_type" class="meta-item">
            <span class="meta-label">Action:</span>
            <span class="meta-value">{{ comp.action_type }}</span>
          </span>
        </div>

        <div class="compatible-tags">
          <span v-for="c in comp.compatible_with" :key="c" class="compat-tag">{{ c }}</span>
        </div>

        <div class="card-actions">
          <button class="btn btn-primary btn-sm" @click.stop="useComponent(comp)">Use</button>
        </div>

        <!-- Expanded Detail -->
        <div v-if="selectedComponent?.id === comp.id" class="card-detail">
          <h5>Parameters</h5>
          <div class="params-list">
            <div v-for="p in comp.params" :key="p.name" class="param-item">
              <div class="param-header">
                <span class="param-name">{{ p.name }}</span>
                <span class="param-type">{{ paramTypeLabel(p.type) }}</span>
              </div>
              <div class="param-desc">{{ p.description }}</div>
              <div class="param-range">
                Default: <strong>{{ p.default }}</strong>
                <span v-if="p.min !== undefined"> | Range: [{{ p.min }}, {{ p.max }}]</span>
                <span v-if="p.options"> | Options: {{ p.options.join(', ') }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.component-library-page { padding: 16px; }

.page-header { margin-bottom: 16px; }
.page-header h2 { font-size: 20px; font-weight: 600; margin: 0; }

.tabs-bar { display: flex; gap: 8px; margin-bottom: 20px; border-bottom: 1px solid var(--border); padding-bottom: 12px; }
.tab { padding: 8px 16px; border: none; background: none; font-size: 14px; color: var(--text2); cursor: pointer; border-radius: 6px; transition: all 0.2s; }
.tab:hover { background: var(--hover); }
.tab.active { background: var(--primary); color: white; }

.component-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 16px; }

.component-card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 16px; transition: all 0.2s; cursor: pointer; }
.component-card:hover { border-color: var(--primary); box-shadow: 0 2px 12px rgba(59,130,246,0.15); }
.component-card.selected { border-color: var(--primary); box-shadow: 0 0 0 2px rgba(59,130,246,0.2); }

.card-header { display: flex; gap: 12px; margin-bottom: 12px; }
.card-icon { font-size: 28px; }
.card-title h4 { font-size: 16px; font-weight: 600; margin: 0 0 4px 0; }
.card-desc { font-size: 12px; color: var(--text2); margin: 0; line-height: 1.4; }

.card-meta { display: flex; gap: 16px; margin-bottom: 12px; font-size: 12px; }
.meta-item { display: flex; gap: 4px; }
.meta-label { color: var(--text2); }
.meta-value { font-weight: 600; color: var(--primary); }

.compatible-tags { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
.compat-tag { font-size: 10px; padding: 2px 8px; background: #e8f0fe; color: var(--primary); border-radius: 4px; }

.card-actions { display: flex; justify-content: flex-end; }

.card-detail { margin-top: 16px; padding-top: 16px; border-top: 1px solid var(--border); }
.card-detail h5 { font-size: 12px; font-weight: 600; color: var(--text2); text-transform: uppercase; margin: 0 0 12px 0; }

.params-list { display: flex; flex-direction: column; gap: 10px; }
.param-item { background: var(--bg); border-radius: 6px; padding: 10px; }
.param-header { display: flex; justify-content: space-between; margin-bottom: 4px; }
.param-name { font-size: 13px; font-weight: 600; font-family: monospace; }
.param-type { font-size: 10px; padding: 2px 6px; background: var(--border); border-radius: 3px; color: var(--text2); }
.param-desc { font-size: 11px; color: var(--text2); margin-bottom: 4px; }
.param-range { font-size: 11px; color: var(--text); }
.param-range strong { color: var(--primary); }
</style>