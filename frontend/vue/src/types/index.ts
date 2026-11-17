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
  formula?: string
  author?: string
  expected_direction?: 'higher_is_long' | 'lower_is_long' | 'neutral'
  forward_period?: number
  submission_status?: 'draft' | 'pending' | 'approved' | 'rejected'
  tags?: string[]
  theoretical_basis?: string
  reference?: string
  reviewer?: string
  review_notes?: string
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
