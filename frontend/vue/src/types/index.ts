/**
 * Shared type definitions for the AlphaForge frontend.
 * Previously duplicated across 10+ view files.
 */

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

export interface FactorsListResponse {
  factors: Factor[]
}

// ── UI Helpers ─────────────────────────────────────────────────────────────

type StatusColor = 'green' | 'red' | 'amber' | 'blue' | 'purple' | 'cyan' | 'orange'

export interface BadgeProps {
  text: string
  color?: StatusColor
}
