/** Shared type definitions for the AlphaForge frontend. */

// ── Factors ────────────────────────────────────────────────────────────────

export interface FactorRow {
  id: string
  factor: string
  category: string
  description: string
  status: string
  tier: string
  source: string
  factor_type: string
  expression: string
  author?: string
  expected_direction?: 'higher_is_long' | 'lower_is_long' | 'neutral'
  forward_period?: number
  submission_status?: 'draft' | 'pending' | 'approved' | 'rejected'
  tags?: string[]
  rebalance_frequency?: 'daily' | 'weekly' | 'monthly'
  computation_cost_hint?: 'low' | 'medium' | 'high'
  license?: 'internal' | 'research' | 'third_party'
  created_at: string | null
}

export interface FactorMetrics {
  factor_id: string
  factor_name: string
  category: string
  description: string
  status: string
  source: string
  expression: string
  ic_mean: number | null
  ic_std: number | null
  ic_ir: number | null
  ic_positive_ratio: number | null
  symbol_count: number | null
  date_count: number | null
  computed_at: string | null
}

// ── Analysis ───────────────────────────────────────────────────────────────

export interface ICStats {
  ic_mean: number
  ic_ir: number
  ic_std: number
  ic_positive_ratio: number
  ic_abs_mean: number
  t_stat: number
  monotonicity: number
  quality_score: number
  ic_min: number
  ic_max: number
}

export interface AnalysisResult {
  factor_name: string
  market: string
  category: string
  formula: string
  symbol_count: number
  date_count: number
  ic_stats: ICStats
  ic_series: Array<{ date: string; ic: number }>
  rank_ic_series: Array<{ date: string; ic: number }>
  ic_histogram: Array<{ bin: string; count: number }>
  decay: Array<{ lag: number; ic: number | null }>
  period_stats: Array<{ period: string; ic: number; ir: number; rankIC: number }>
  nav: Array<{ date: string; LS: number }>
  ls_cumulative: Array<{ date: string; ls_return: number; cumulative: number }>
  group_summary: Array<{ group: string; mean_return: number; annualized: number; sharpe: number }>
  stats: {
    total_dates: number
    mean_ls_return: number
    ls_annualized: number
    ls_sharpe: number
    max_drawdown: number
  }
  computed_at: string | null
}

export interface DecayPoint {
  period: number
  ic_mean: number
  rank_ic_mean: number
  n_dates: number
}

// ── Compute ────────────────────────────────────────────────────────────────

export interface ComputeLog {
  ts: string
  msg: string
}

export interface ComputeState {
  status: string
  progress: number
  total: number
  computed: number
  error: string | null
  task_id?: string
  logs: ComputeLog[]
  phases?: Record<string, { current: number; done: boolean }>
  last_computed_at?: string | null
}

// ── Monitoring ─────────────────────────────────────────────────────────────

export interface MonitoringRow {
  factor_name: string
  stock_pool?: string
  check_date: string | null
  status: string
  recent_ic_mean: number | null
  historical_ic_mean: number | null
  ic_drift: number | null
  alerts: string[]
}

export interface AlertRow {
  id: number
  factor_name: string
  alert_type: string
  severity: string
  message: string
  acknowledged: boolean
  acknowledged_at: string | null
  created_at: string
}

export interface HealthWindowStat {
  ic_mean: number
  icir: number
  positive_ratio: number
}

export interface HealthOverviewRow {
  factor_name: string
  market: string
  n_dates: number
  first_date: string
  last_date: string
  ic_mean: number
  ic_std: number
  icir: number
  positive_ratio: number
  windows: Record<string, HealthWindowStat>
  drift: Record<string, number>
  sign_flip: Record<string, boolean>
  status: string
}

export interface IcSeriesPoint {
  date: string
  ic: number
}

export interface MonitoringHistoryRow {
  id: number
  factor_name: string
  stock_pool: string
  check_date: string | null
  recent_ic_mean: number | null
  historical_ic_mean: number | null
  ic_drift: number | null
  status: string
  alerts: string[]
}

// ── System ─────────────────────────────────────────────────────────────────

export interface SystemInfo {
  hostname: string
  os: string
  os_version: string
  platform: string
  python_version: string
  cpu_cores: number
  total_memory_gb: number
  uptime_seconds: number
}

export interface ResourceUsage {
  cpu_percent: number
  memory_used_gb: number
  memory_total_gb: number
  memory_percent: number
  disk_used_gb: number
  disk_total_gb: number
  disk_percent: number
  timestamp: string
}
