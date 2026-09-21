/**
 * Shared type definitions for the AlphaForge frontend.
 * Previously duplicated across 10+ view files.
 */

// ── Trading ────────────────────────────────────────────────────────────────

export interface AccountInfo {
  account_id: string
  account_type: string
  balance: number
  available: number
  market_value: number
  pnl: number
  pnl_percent: number
  connected: boolean
  strategy_count: number
  position_count: number
}

export interface Position {
  symbol: string
  name: string
  quantity: number
  available_quantity: number
  cost_price: number
  current_price: number
  pnl: number
  pnl_percent: number
  direction: string
}

export interface Order {
  order_id: string
  symbol: string
  direction: string
  price: number
  volume: number
  status: string
  created_at: string
  filled_at: string | null
  filled_price: number | null
  filled_volume: number | null
  error: string | null
}

export interface StrategyStatus {
  strategy_id: string
  name: string
  status: string
  enabled: boolean
  last_run: string | null
  run_count: number
}

export interface Signal {
  id: number
  strategy_id: string
  symbol: string
  direction: string
  price_type: string
  price: number | null
  volume: number
  status: string
  timestamp: string
  account_id: string
}

// ── Tasks ──────────────────────────────────────────────────────────────────

type TaskType = 'training' | 'backtest' | 'hpo' | 'factor_mining' | 'factor_testing' | 'factor_compute'
type TaskStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
type TaskPriority = 'high' | 'medium' | 'low'

export interface Task {
  id: string
  name: string
  type: TaskType
  env: string | null
  status: TaskStatus
  progress: number
  priority: number
  params: Record<string, any>
  metrics: Record<string, any> | null
  error: string | null
  created_at: string
  started_at: string | null
  completed_at: string | null
  duration_seconds: number | null
  node_id?: string
  worker_name?: string
  // Structured progress info (during execution)
  progress_detail?: ProgressDetail
  // Type-specific metrics views (after completion)
  rl_metrics?: RLMetrics
  factor_metrics?: FactorMetrics
}

export interface ProgressDetail {
  stage?: string
  stage_progress?: number
  detail?: string
  eta_seconds?: number
  worker?: { cpu_pct?: number; memory_pct?: number }
}

export interface RLMetrics {
  algorithm?: string
  timesteps?: number
  obs_dim?: number
  action_dim?: number
  training_steps?: number
  total_return?: number
  sharpe?: number
  max_drawdown?: number
  test_return?: number
  test_sharpe?: number
}

export interface FactorMetrics {
  candidates_count?: number
  ic_mean?: number
  ic_ir?: number
  factors_processed?: number
  total_factors?: number
}

// ── Models & Experiments ───────────────────────────────────────────────────

export interface Model {
  id: string
  name: string
  model_type: string
  version: string
  status: string
  metrics: Record<string, any>
  path: string
  description: string
  created_at: string
  notes: string
}

export interface Run {
  id: string
  name: string
  model_type: string
  status: string
  params: Record<string, any>
  metrics: Record<string, any>
  started_at: string
  completed_at: string | null
  duration_seconds: number
  error: string | null
}

// ── Factors ────────────────────────────────────────────────────────────────

export interface Factor {
  name: string
  description: string
  category: string
  ic_mean: number
  ic_std: number
  icir: number
  t_stat: number
  p_value: number
  sample_count: number
  status: string
  created_at: string
}

export interface FactorMiningJob {
  id: string
  status: 'queued' | 'running' | 'completed' | 'failed'
  progress: number
  factors_found: number
  error: string | null
  started_at: string
  completed_at: string | null
}

// ── Data ───────────────────────────────────────────────────────────────────

export interface SyncStatus {
  frequency: string
  status: 'idle' | 'running' | 'completed' | 'failed'
  progress: number
  message: string
  last_sync: string | null
}

export interface Pool {
  id: string
  name: string
  description: string
  pool_type: string
  symbol_count: number
  symbols: string[]
  created_at: string
  updated_at: string
}

export interface SyncHistoryEntry {
  id: number
  frequency: string
  status: string
  started_at: string
  finished_at: string
  duration_sec: number
  symbols_stored: number
  symbols_skipped: number
  symbols_failed: number
  log: string
  error: string
}

// ── System ─────────────────────────────────────────────────────────────────

export interface SystemInfo {
  hostname: string
  platform: string
  python_version: string
  cpu_count: number
  memory_total_gb: number
  memory_used_gb: number
  disk_total_gb: number
  disk_used_gb: number
  uptime_seconds: number
}

export interface ResourceUsage {
  cpu_percent: number
  memory_percent: number
  memory_used_mb: number
  memory_total_mb: number
  disk_percent: number
}

export interface GPUInfo {
  name: string
  memory_total_mb: number
  memory_used_mb: number
  utilization_percent: number
  temperature_c: number
}

export interface Endpoint {
  id: string
  name: string
  endpoint_type: string
  url: string
  status: string
  last_heartbeat: string | null
  capabilities: string[]
}

// ── User ───────────────────────────────────────────────────────────────────

export interface User {
  username: string
  role: string
  created_at: string
  last_login: string
}

// ── API Response Wrappers ──────────────────────────────────────────

export interface ModelsListResponse {
  models: Model[]
}

export interface RunsListResponse {
  runs: Run[]
}

export interface TasksListResponse {
  tasks: Task[]
}

export interface StrategiesListResponse {
  strategies: Record<string, any>[]
}

export interface AccountsListResponse {
  accounts: AccountInfo[]
}

export interface FactorsListResponse {
  factors: Factor[]
}

export interface StrategyDeployRequest {
  model_id: string
  strategy_type: string
  config: Record<string, any>
  universe: string[]
  execution_mode: string
  target_url: string
}

// ── Strategy (unified Strategy Layer) ──────────────────────────────────

export interface UnifiedStrategy {
  id: string
  name: string
  type: 'factor' | 'ml' | 'rule'
  status: 'draft' | 'backtesting' | 'deployed' | 'stopped'
  factors: string[]
  method: string
  top_n: number
  stock_pool: string
  initial_capital: number
  created_at: string
  deployed: boolean
  deployed_accounts: string[]
  // Performance
  sharpe: number | null
  annual_return: number | null
  max_drawdown: number | null
  win_rate: number | null
  // ML-specific
  model_id?: string
  model_type?: string
}

export interface BacktestMetrics {
  sharpe_ratio: number
  annual_return: number
  max_drawdown: number
  win_rate: number
  total_return: number
  volatility: number
  sortino_ratio: number
  calmar_ratio: number
  total_trades: number
}

export interface BacktestResult {
  metrics: BacktestMetrics
  equity_curve: Array<{ date: string; value: number }>
  trades: Array<{ date: string; side: string; symbol: string; quantity: number; price: number }>
}

export interface StrategyInfo {
  strategy_id: string
  name: string
  strategy_type: string
  execution_mode: 'live' | 'paper'
  enabled: boolean
  last_run: string | null
  run_count: number
}

export interface StudioBacktestRequest {
  strategy_type: string
  model_id: string
  factor_names: string[]
  config: Record<string, any>
  universe: string[]
  start_date: string
  end_date: string
}

export interface StudioBacktestResponse {
  metrics: Record<string, any>
  equity_curve: Array<{ date: string; value: number }>
  trades: Array<{ date: string; side: string; symbol: string; quantity: number; price: number }>
}

// ── UI Helpers ─────────────────────────────────────────────────────────────

type StatusColor = 'green' | 'red' | 'amber' | 'blue' | 'purple' | 'cyan' | 'orange'

export interface BadgeProps {
  text: string
  color?: StatusColor
}
