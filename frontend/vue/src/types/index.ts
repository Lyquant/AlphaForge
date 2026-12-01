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
  deleted_at?: string | null
  ic_mean?: number | null
  ic_std?: number | null
  ic_ir?: number | null
  ic_positive_ratio?: number | null
  date_count?: number | null
  symbol_count?: number | null
  computed_at?: string | null
  current_version?: number
  ic_version?: number | null
  ic_stale?: boolean
}

export interface FactorVersionRow {
  version: number
  expression: string
  processors: string[]
  forward_period: number
  note: string
  created_by: string
  created_at: string | null
}

export interface CorrelationMatrix {
  factor_names: string[]
  method: string
  matrix: (number | null)[][]
  rank_matrix: (number | null)[][] | null
  counts: number[][]
  dates: number
}

export interface CompareFactorRow {
  factor_name: string
  category: string
  description: string
  expression: string
  source: string
  batch_id: string
  version: number
  ic_mean: number | null
  ic_ir: number | null
  ic_positive_ratio: number | null
  date_count: number
  symbol_count: number
  t_stat: number | null
  p_value: number | null
  q_value: number | null
  ic_series: { date: string; ic: number }[]
}

export interface CompareResult {
  market: string
  universe: string
  interval: string
  factors: CompareFactorRow[]
  correlation: CorrelationMatrix
}

export interface SignificanceRow {
  factor_name: string
  category: string
  source: string
  batch_id: string
  ic_mean: number
  ic_ir: number
  ic_positive_ratio: number
  date_count: number
  t_stat: number | null
  p_value: number | null
  q_value: number | null
  significant: boolean
}

export interface FactorMetricBlock {
  ic_mean: number | null
  ic_ir: number | null
  ic_positive_ratio: number | null
  rank_ic_mean: number | null
  rank_icir: number | null
  n_dates: number | null
}

export interface OrthogonalizeRow {
  factor_name: string
  raw: FactorMetricBlock
  orthogonalized: FactorMetricBlock
}

export interface OrthogonalizeResult {
  market: string
  universe: string
  interval: string
  method: string
  order: string[]
  forward_period: number
  dates: number
  factors: OrthogonalizeRow[]
  correlation_before: CorrelationMatrix
  correlation_after: CorrelationMatrix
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
  market?: string
  universe?: string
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
  market?: string
  universe?: string
  interval?: string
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
  universe: string
  interval?: string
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
  interval?: string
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

// ── Data ────────────────────────────────────────────────────────────────────

export interface DataDatasetState {
  dataset: string
  source: string
  watermark: string | null
  last_run_at: string | null
  last_status: string
  last_error: string | null
  rows_loaded: number
}

export interface DataDataset {
  name: string
  tushare_api: string | null
  table: string
  fields: string[]
  primary_key: string[]
  cursor: string
  providers: string[]
  status: 'ready' | 'pending' | 'blocked'
  tushare_points: number
  description: string
  note: string
  tags: string[]
  rows: number
  symbols: number
  min_date: string | null
  max_date: string | null
  state: DataDatasetState
}

export interface DataSource {
  name: string
  label: string
  installed: boolean
  configured: boolean
  detail: string
  last_error: string
  capabilities: string[]
}

export interface DataRun {
  id: number
  dataset: string
  source: string
  mode: string
  status: string
  started_at: string | null
  finished_at: string | null
  rows_loaded: number
  error: string | null
  note: string
}

export interface DataJob {
  id: string
  status: string
  progress: number
  total: number
  computed: number
  skipped: number
  current_factor: string
  params: Record<string, unknown>
  error: string | null
  created_at: string | null
  started_at: string | null
  completed_at: string | null
}

// ── Indicators ─────────────────────────────────────────────────────────────

export interface IndicatorParam {
  name: string
  label: string
  default: number | boolean | string
  minimum?: number | null
  maximum?: number | null
  step?: number | null
  kind?: string
  options?: string[]
}

export interface IndicatorDef {
  key: string
  label: string
  category: string
  description: string
  params: IndicatorParam[]
  outputs: string[]
  panel: string
  formula: string
  defaults: Record<string, number | boolean | string>
  custom?: boolean
  source?: string
}

export interface IndicatorSymbol {
  market: string
  symbol: string
  name: string
  industry: string
}

export type LineStyle = 'solid' | 'dashed' | 'dotted'

export interface ActiveIndicator {
  id: string
  key: string
  params: Record<string, number>
  color: string
  visible: boolean
  panel: 'overlay' | 'subpanel'
  lineWidth?: number
  lineStyle?: LineStyle
  opacity?: number
  precision?: number | null
  /** Empty means visible on every timeframe. */
  timeframes?: string[]
  /** Empty means the chart's own interval; otherwise compute on this one. */
  interval?: string
  outputColors?: Record<string, string>
}

export interface ChartMarker {
  date: string
  side: 'buy' | 'sell'
  price: number
  shares: number
  reason?: string
}

export interface ChartEquityPoint {
  date: string
  equity: number
  benchmark: number | null
}

export interface ChartStrategy {
  id: string
  runId: string
  sourceId: string
  strategyName: string
  runName: string
  market: string
  interval: string
  color: string
  visible: boolean
  markers: ChartMarker[]
  equity: ChartEquityPoint[]
  metrics: Record<string, number | null>
  status: 'ready' | 'loading' | 'error'
  error?: string
}

export interface SavedChartStrategy {
  runId: string
  sourceId: string
  strategyName: string
  runName: string
  market: string
  color: string
  visible: boolean
}
