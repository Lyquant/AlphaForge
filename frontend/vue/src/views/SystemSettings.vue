<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { systemApi } from '../services/system'

const activeTab = ref('data')
const loading = ref(false)
const saving = ref(false)
const saved = ref(false)

// ── Settings state ─────────────────────────────────────────────
interface FreqConfig { auto_sync: boolean; retention_days: number }
interface SourceConfig { primary: string; fallbacks: string[] }

const data = reactive({
  stock_pool: '沪深A股',
  frequencies: {
    daily:   { auto_sync: true,  retention_days: 730 } as FreqConfig,
    minute:  { auto_sync: true,  retention_days: 90 }  as FreqConfig,
    tick:    { auto_sync: false, retention_days: 30 }  as FreqConfig,
  },
  sources: {
    daily_bars:  { primary: 'baostock', fallbacks: ['akshare'] } as SourceConfig,
    fundamental: { primary: 'akshare',  fallbacks: ['baostock'] } as SourceConfig,
    stock_info:  { primary: 'baostock', fallbacks: ['akshare'] } as SourceConfig,
  },
  validation: {
    enabled: true,
    source: 'tushare',
    sample_pct: 0.1,
    sample_max_symbols: 20,
    close_tolerance: 0.001,
    volume_tolerance: 0.001,
  },
  schedule: {
    sync_time_utc: '08:00',
    sync_on_weekend: false,
    sync_on_startup: true,
  },
  sync_limits: {
    batch_size: 50,
    request_delay_seconds: 0.1,
    max_concurrent_requests: 5,
    http_timeout_seconds: 30,
  },
})

const factor = reactive({
  compute_pool_workers: 2,
  analysis_pool_workers: 3,
  compute_job_timeout_seconds: 1800,
  defaults: { max_symbols_per_pool: 5000, max_factors_per_query: 50, max_analysis_symbols: 100, default_lookback_years: 2, default_factor_limit: 200, default_forward_period: 1, default_ic_bins: 12, default_n_groups: 5 },
  portfolio: { initial_capital: 1000000, top_n: 30, cash_buffer: 0.05, commission_rate: 0.0003, stamp_duty_rate: 0.0005, slippage_bps: 3.0 },
  risk: { max_drawdown_pct: 0.15, max_single_weight: 0.10, var_confidence: 0.95, risk_aversion: 3.0, max_weight: 0.5 },
  feature_flags: { enable_industry_neutral: true, enable_genetic_programming: true, enable_sse_notifications: true },
  data_retention: {
    factor_values_years: 2,
    factor_ic_timeseries_years: 1,
    factor_compression_months: 6,
    live_factor_ic_days: 30,
    factor_monitoring_log_days: 30,
    factor_alerts_days: 90,
  },
  monitoring: { lookback_days: 60, alert_threshold_warning: 0.5, alert_threshold_critical: 1.0 },
  fama_macbeth: { winsorize_pct: 1.0, max_factors_per_regression: 20 },
  multiple_testing: { alpha: 0.05, method: 'bh' },
  synthesis: { evolution_generations: 20, evolution_population: 50, mutation_rate: 0.1, crossover_rate: 0.7 },
  notifications: { max_notifications: 200, poll_interval_seconds: 2 },
})

const backtest = reactive({
  initial_capital: 1000000.0,
  cost: { commission_rate: 0.00025, commission_min: 5.0, stamp_duty_rate: 0.0005, transfer_fee_rate: 0.00001, slippage_rate: 0.001 },
  engine: { top_n: 30, benchmark: '000300' },
})

const auth = reactive({
  token_expiry_hours: 24,
  token_expiry_remember_days: 7,
  rate_limit_max: 10,
  rate_limit_window_seconds: 60,
  bcrypt_rounds: 12,
})

const system = reactive({
  compute_job_timeout_seconds: 1800,
  cleanup_policies: { compute_log_retention_days: 30, analysis_job_retention_days: 90, minute_data_retention_days: 90, daily_data_retention_days: 3650 },
})

// ── Sync status ─────────────────────────────────────────────
const syncStatus = reactive({
  running: false,
  last_sync_time: '',
  last_sync_frequency: '',
  last_sync_status: '',
  last_error: '',
  total_syncs: 0,
})
const syncLoading = ref(false)
const syncResult = ref('')

const stockPools = ref<string[]>([])
const stockPoolLoading = ref(false)

async function loadStockPools() {
  stockPoolLoading.value = true
  try {
    const resp = await (await fetch('/api/data/pools/', { credentials: 'include' })).json()
    const pools = (resp as any).pools || []
    stockPools.value = pools.map((p: any) => p.name)
  } catch (e) {
    console.error('Failed to load stock pools:', e)
    stockPools.value = []
  }
  stockPoolLoading.value = false
}

async function loadSyncStatus() {
  try {
    const resp = await (fetch('/api/data/sync/status') as any)
    const s = await (resp as any).json()
    Object.assign(syncStatus, s)
  } catch (e) {
    console.error('Failed to load sync status:', e)
  }
}

async function triggerSync(frequency: string) {
  syncLoading.value = true
  syncResult.value = ''
  try {
    const resp = await fetch(`/api/data/sync/${frequency}`, { method: 'POST' })
    const r = await resp.json()
    syncResult.value = r.status === 'ok' ? 'Sync completed ✓' : `Sync failed: ${r.error}`
    await loadSyncStatus()
    setTimeout(() => { syncResult.value = '' }, 3000)
  } catch (e: any) {
    syncResult.value = `Sync failed: ${e.message}`
  } finally {
    syncLoading.value = false
  }
}

// ── Fetch settings ─────────────────────────────────────────────
async function loadSettings() {
  loading.value = true
  try {
    const resp = await systemApi.settings()
    const s = (resp as any).data || (resp as any)

    // Data
    if (s.data) {
      data.stock_pool = s.data.stock_pool || data.stock_pool
      if (s.data.frequencies) {
        for (const [k, v] of Object.entries(s.data.frequencies)) {
          if (data.frequencies[k as keyof typeof data.frequencies]) {
            Object.assign(data.frequencies[k as keyof typeof data.frequencies], v)
          }
        }
      }
      if (s.data.sources) {
        for (const [k, v] of Object.entries(s.data.sources)) {
          if (data.sources[k as keyof typeof data.sources]) {
            Object.assign(data.sources[k as keyof typeof data.sources], v)
          }
        }
      }
      if (s.data.schedule) Object.assign(data.schedule, s.data.schedule)
      if (s.data.sync_limits) Object.assign(data.sync_limits, s.data.sync_limits)
      if (s.data.validation) Object.assign(data.validation, s.data.validation)
    }

    // Factor
    if (s.factor) {
      factor.compute_pool_workers = s.factor.compute_pool_workers ?? factor.compute_pool_workers
      factor.analysis_pool_workers = s.factor.analysis_pool_workers ?? factor.analysis_pool_workers
      factor.compute_job_timeout_seconds = s.factor.compute_job_timeout_seconds ?? factor.compute_job_timeout_seconds
      if (s.factor.defaults) Object.assign(factor.defaults, s.factor.defaults)
      if (s.factor.portfolio) Object.assign(factor.portfolio, s.factor.portfolio)
      if (s.factor.risk) Object.assign(factor.risk, s.factor.risk)
      if (s.factor.feature_flags) Object.assign(factor.feature_flags, s.factor.feature_flags)
      if (s.factor.data_retention) Object.assign(factor.data_retention, s.factor.data_retention)
      if (s.factor.monitoring) Object.assign(factor.monitoring, s.factor.monitoring)
      if (s.factor.fama_macbeth) Object.assign(factor.fama_macbeth, s.factor.fama_macbeth)
      if (s.factor.multiple_testing) Object.assign(factor.multiple_testing, s.factor.multiple_testing)
      if (s.factor.synthesis) Object.assign(factor.synthesis, s.factor.synthesis)
      if (s.factor.notifications) Object.assign(factor.notifications, s.factor.notifications)
    }

    // Backtest
    if (s.backtest) {
      backtest.initial_capital = s.backtest.initial_capital ?? backtest.initial_capital
      if (s.backtest.cost) Object.assign(backtest.cost, s.backtest.cost)
      if (s.backtest.engine) Object.assign(backtest.engine, s.backtest.engine)
    }

    // Auth
    if (s.auth) {
      Object.assign(auth, s.auth)
    }

    // System
    if (s.system) {
      system.compute_job_timeout_seconds = s.system.compute_job_timeout_seconds ?? system.compute_job_timeout_seconds
      if (s.system.cleanup_policies) Object.assign(system.cleanup_policies, s.system.cleanup_policies)
    }
  } catch (e) {
    console.error('Failed to load settings:', e)
  } finally {
    loading.value = false
  }
}

// ── Save ───────────────────────────────────────────────────────
async function saveData() { await saveSection({ data }) }
async function saveFactor() { await saveSection({ factor }) }
async function saveBacktest() { await saveSection({ backtest }) }
async function saveAuth() { await saveSection({ auth }) }
async function saveSystem() { await saveSection({ system }) }

async function saveSection(body: any) {
  saving.value = true
  saved.value = false
  try {
    await systemApi.updateSettings(body)
    saved.value = true
    setTimeout(() => { saved.value = false }, 2000)
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Failed to save settings')
  } finally {
    saving.value = false
  }
}

// ── Source options ─────────────────────────────────────────────
const sourceOptions = [
  { value: 'baostock', label: 'BaoStock' },
  { value: 'akshare', label: 'AkShare' },
  { value: 'tushare', label: 'TuShare (validation only)' },
]

onMounted(() => { loadSettings(); loadSyncStatus(); loadStockPools() })
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Settings</h2>
        <span class="stats">Centralized configuration for all modules</span>
      </div>
      <div class="header-actions">
        <span v-if="saved" class="save-success">Saved ✓</span>
        <button class="btn btn-primary btn-sm" :disabled="saving || loading" @click="activeTab === 'data' ? saveData() : activeTab === 'factor' ? saveFactor() : activeTab === 'backtest' ? saveBacktest() : activeTab === 'auth' ? saveAuth() : saveSystem()">
          {{ saving ? 'Saving...' : 'Save' }}
        </button>
      </div>
    </div>

    <!-- Tab bar -->
    <div class="tabs-bar">
      <button class="tab-btn" :class="{ active: activeTab === 'data' }" @click="activeTab = 'data'">Data</button>
      <button class="tab-btn" :class="{ active: activeTab === 'factor' }" @click="activeTab = 'factor'">Factor</button>
      <button class="tab-btn" :class="{ active: activeTab === 'backtest' }" @click="activeTab = 'backtest'">Backtest</button>
      <button class="tab-btn" :class="{ active: activeTab === 'auth' }" @click="activeTab = 'auth'">Auth</button>
      <button class="tab-btn" :class="{ active: activeTab === 'system' }" @click="activeTab = 'system'">System</button>
    </div>

    <div v-if="loading" class="loading">Loading settings...</div>

    <!-- ════════════════ DATA TAB ════════════════ -->
    <div v-if="activeTab === 'data' && !loading" class="tab-content">
      <div class="card">
        <h3>Sync Defaults</h3>
        <div class="form-row">
          <label class="field-label">Default Stock Pool</label>
          <select v-model="data.stock_pool" class="text-input" style="max-width:300px" :disabled="stockPoolLoading">
            <option v-for="pool in stockPools" :key="pool" :value="pool">{{ pool }}</option>
          </select>
        </div>
        <p class="hint">Stock pool used as default for data sync. Only active stock pools are listed.</p>
      </div>

      <div class="card">
        <h3>Auto Sync & Retention</h3>
        <table class="af settings-table">
          <thead>
            <tr>
              <th>Frequency</th>
              <th>Auto Sync</th>
              <th>Retention (days)</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(cfg, freq) in data.frequencies" :key="freq">
              <td><span class="badge" :class="freq">{{ freq }}</span></td>
              <td>
                <label class="toggle-label">
                  <input type="checkbox" v-model="cfg.auto_sync" />
                  <span class="toggle-track"><span class="toggle-thumb"></span></span>
                </label>
              </td>
              <td>
                <input v-model.number="cfg.retention_days" type="number" min="1" max="3650" class="num-input" />
              </td>
            </tr>
          </tbody>
        </table>
        <p class="hint">Auto sync runs on schedule. Retention prunes data older than the specified days.</p>
      </div>

      <div class="card">
        <h3>Sync Schedule</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr>
              <td>Sync Time (UTC)</td>
              <td>
                <input v-model="data.schedule.sync_time_utc" type="time" class="time-input" />
                <span class="unit">UTC ({{ (parseInt(data.schedule.sync_time_utc.split(':')[0]) + 8) % 24 }}:00 CST)</span>
              </td>
            </tr>
            <tr>
              <td>Sync on Weekends</td>
              <td>
                <label class="toggle-label">
                  <input type="checkbox" v-model="data.schedule.sync_on_weekend" />
                  <span class="toggle-track"><span class="toggle-thumb"></span></span>
                </label>
              </td>
            </tr>
            <tr>
              <td>Sync on Startup</td>
              <td>
                <label class="toggle-label">
                  <input type="checkbox" v-model="data.schedule.sync_on_startup" />
                  <span class="toggle-track"><span class="toggle-thumb"></span></span>
                </label>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Manual Sync</h3>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
          <button class="btn btn-sm btn-primary" :disabled="syncLoading" @click="triggerSync('daily')">Sync Daily</button>
          <span v-if="syncResult" class="sync-result" :class="syncResult.includes('✓') ? 'ok' : 'err'">{{ syncResult }}</span>
        </div>
        <div v-if="syncStatus.last_sync_time" class="sync-status">
          <span>Last sync: <strong>{{ syncStatus.last_sync_frequency }}</strong> at {{ syncStatus.last_sync_time.slice(0, 19) }}</span>
          <span class="status-dot" :class="syncStatus.last_sync_status === 'ok' ? 'ok' : 'err'"></span>
        </div>
        <div v-else class="sync-status text-muted">No syncs yet</div>
      </div>

      <div class="card">
        <h3>Sync Rate Limits</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr>
              <td>Batch Size</td>
              <td><input v-model.number="data.sync_limits.batch_size" type="number" min="1" max="500" class="num-input" /></td>
            </tr>
            <tr>
              <td>Request Delay (seconds)</td>
              <td><input v-model.number="data.sync_limits.request_delay_seconds" type="number" step="0.05" min="0" max="10" class="num-input" /></td>
            </tr>
            <tr>
              <td>Max Connections</td>
              <td><input v-model.number="data.sync_limits.max_concurrent_requests" type="number" min="1" max="50" class="num-input" /></td>
            </tr>
            <tr>
              <td>HTTP Timeout (seconds)</td>
              <td><input v-model.number="data.sync_limits.http_timeout_seconds" type="number" min="5" max="120" class="num-input" /></td>
            </tr>
          </tbody>
        </table>
        <p class="hint">Lower values are gentler on the upstream data provider but slower.</p>
      </div>

      <div class="card">
        <h3>Data Sources</h3>
        <table class="af settings-table">
          <thead>
            <tr>
              <th>Data Type</th>
              <th>Primary Source</th>
              <th>Fallbacks</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(src, dtype) in data.sources" :key="dtype">
              <td class="mono">{{ dtype }}</td>
              <td>
                <select v-model="src.primary" class="af-select">
                  <option v-for="opt in sourceOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
                </select>
              </td>
              <td>
                <template v-if="src.fallbacks.length">
                  <span v-for="(fb, i) in src.fallbacks" :key="i" class="info-tag">{{ fb }}</span>
                </template>
                <span v-else class="text-muted">None</span>
              </td>
            </tr>
          </tbody>
        </table>
        <p class="hint">Primary source is tried first; fallbacks are tried in order if primary fails.</p>
      </div>

      <div class="card">
        <h3>Data Validation</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr>
              <td>Enabled</td>
              <td><input v-model="data.validation.enabled" type="checkbox" /></td>
            </tr>
            <tr>
              <td>Validator</td>
              <td>
                <select v-model="data.validation.source" class="af-select">
                  <option value="tushare">TuShare</option>
                </select>
              </td>
            </tr>
            <tr>
              <td>Sample Fraction</td>
              <td><input v-model.number="data.validation.sample_pct" type="number" step="0.05" min="0" max="1" class="num-input" /></td>
            </tr>
            <tr>
              <td>Max Sampled Symbols</td>
              <td><input v-model.number="data.validation.sample_max_symbols" type="number" min="0" max="500" class="num-input" /></td>
            </tr>
            <tr>
              <td>Close Tolerance (relative)</td>
              <td><input v-model.number="data.validation.close_tolerance" type="number" step="0.0001" min="0" max="1" class="num-input" /></td>
            </tr>
            <tr>
              <td>Volume Tolerance (relative)</td>
              <td><input v-model.number="data.validation.volume_tolerance" type="number" step="0.0001" min="0" max="1" class="num-input" /></td>
            </tr>
          </tbody>
        </table>
        <p class="hint">
          A sampled fraction of symbols is cross-checked against the validator each sync.
          Rows outside the sample stay marked <span class="mono">unchecked</span>, not verified.
          Requires <span class="mono">TUSHARE_TOKEN</span>; without it validation is skipped.
        </p>
      </div>
    </div>

    <!-- ════════════════ FACTOR TAB ════════════════ -->
    <div v-if="activeTab === 'factor' && !loading" class="tab-content">
      <div class="card">
        <h3>Compute</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr>
              <td>Compute Pool Workers</td>
              <td><input v-model.number="factor.compute_pool_workers" type="number" min="1" max="8" class="num-input" /></td>
            </tr>
            <tr>
              <td>Analysis Pool Workers</td>
              <td><input v-model.number="factor.analysis_pool_workers" type="number" min="1" max="8" class="num-input" /></td>
            </tr>
            <tr>
              <td>Compute Timeout (seconds)</td>
              <td><input v-model.number="factor.compute_job_timeout_seconds" type="number" min="60" max="7200" class="num-input" /></td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Analysis Defaults</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr><td>Max Symbols Per Pool</td><td><input v-model.number="factor.defaults.max_symbols_per_pool" type="number" min="100" class="num-input" /></td></tr>
            <tr><td>Max Factors Per Query</td><td><input v-model.number="factor.defaults.max_factors_per_query" type="number" min="1" class="num-input" /></td></tr>
            <tr><td>Max Analysis Symbols</td><td><input v-model.number="factor.defaults.max_analysis_symbols" type="number" min="10" class="num-input" /></td></tr>
            <tr><td>Default Lookback (years)</td><td><input v-model.number="factor.defaults.default_lookback_years" type="number" min="1" class="num-input" /></td></tr>
            <tr><td>Default Factor Limit</td><td><input v-model.number="factor.defaults.default_factor_limit" type="number" min="10" class="num-input" /></td></tr>
            <tr><td>Default Forward Period</td><td><input v-model.number="factor.defaults.default_forward_period" type="number" min="1" class="num-input" /></td></tr>
            <tr><td>Default IC Bins</td><td><input v-model.number="factor.defaults.default_ic_bins" type="number" min="2" class="num-input" /></td></tr>
            <tr><td>Default N Groups</td><td><input v-model.number="factor.defaults.default_n_groups" type="number" min="2" class="num-input" /></td></tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Portfolio</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr><td>Initial Capital</td><td><input v-model.number="factor.portfolio.initial_capital" type="number" min="10000" class="num-input" /></td></tr>
            <tr><td>Top N Stocks</td><td><input v-model.number="factor.portfolio.top_n" type="number" min="1" class="num-input" /></td></tr>
            <tr><td>Cash Buffer</td><td><input v-model.number="factor.portfolio.cash_buffer" type="number" step="0.01" min="0" max="0.5" class="num-input" /></td></tr>
            <tr><td>Commission Rate</td><td><input v-model.number="factor.portfolio.commission_rate" type="number" step="0.0001" min="0" class="num-input" /></td></tr>
            <tr><td>Stamp Duty Rate</td><td><input v-model.number="factor.portfolio.stamp_duty_rate" type="number" step="0.0001" min="0" class="num-input" /></td></tr>
            <tr><td>Slippage (bps)</td><td><input v-model.number="factor.portfolio.slippage_bps" type="number" step="0.5" min="0" class="num-input" /></td></tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Risk</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr><td>Max Drawdown %</td><td><input v-model.number="factor.risk.max_drawdown_pct" type="number" step="0.01" min="0" max="1" class="num-input" /></td></tr>
            <tr><td>Max Single Weight</td><td><input v-model.number="factor.risk.max_single_weight" type="number" step="0.01" min="0" max="1" class="num-input" /></td></tr>
            <tr><td>VaR Confidence</td><td><input v-model.number="factor.risk.var_confidence" type="number" step="0.01" min="0.5" max="0.999" class="num-input" /></td></tr>
            <tr><td>Risk Aversion</td><td><input v-model.number="factor.risk.risk_aversion" type="number" step="0.5" min="0.1" class="num-input" /></td></tr>
            <tr><td>Max Weight</td><td><input v-model.number="factor.risk.max_weight" type="number" step="0.05" min="0" max="1" class="num-input" /></td></tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Feature Flags</h3>
        <table class="af settings-table">
          <thead><tr><th>Feature</th><th>Enabled</th></tr></thead>
          <tbody>
            <tr>
              <td>Industry Neutral</td>
              <td>
                <label class="toggle-label">
                  <input type="checkbox" v-model="factor.feature_flags.enable_industry_neutral" />
                  <span class="toggle-track"><span class="toggle-thumb"></span></span>
                </label>
              </td>
            </tr>
            <tr>
              <td>Genetic Programming</td>
              <td>
                <label class="toggle-label">
                  <input type="checkbox" v-model="factor.feature_flags.enable_genetic_programming" />
                  <span class="toggle-track"><span class="toggle-thumb"></span></span>
                </label>
              </td>
            </tr>
            <tr>
              <td>SSE Notifications</td>
              <td>
                <label class="toggle-label">
                  <input type="checkbox" v-model="factor.feature_flags.enable_sse_notifications" />
                  <span class="toggle-track"><span class="toggle-thumb"></span></span>
                </label>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Data Retention</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr>
              <td>Factor Values Retention</td>
              <td><input v-model.number="factor.data_retention.factor_values_years" type="number" min="1" max="10" class="num-input" /> <span class="unit">years</span></td>
            </tr>
            <tr>
              <td>IC Timeseries Retention</td>
              <td><input v-model.number="factor.data_retention.factor_ic_timeseries_years" type="number" min="1" max="10" class="num-input" /> <span class="unit">years</span></td>
            </tr>
            <tr>
              <td>Compression Threshold</td>
              <td><input v-model.number="factor.data_retention.factor_compression_months" type="number" min="1" max="24" class="num-input" /> <span class="unit">months</span></td>
            </tr>
            <tr>
              <td>Live Factor IC Retention</td>
              <td><input v-model.number="factor.data_retention.live_factor_ic_days" type="number" min="1" max="365" class="num-input" /> <span class="unit">days</span></td>
            </tr>
            <tr>
              <td>Monitoring Log Retention</td>
              <td><input v-model.number="factor.data_retention.factor_monitoring_log_days" type="number" min="1" max="365" class="num-input" /> <span class="unit">days</span></td>
            </tr>
            <tr>
              <td>Alerts Retention (acknowledged)</td>
              <td><input v-model.number="factor.data_retention.factor_alerts_days" type="number" min="1" max="365" class="num-input" /> <span class="unit">days</span></td>
            </tr>
          </tbody>
        </table>
        <p class="hint">Retention policies are applied by TimescaleDB automatically. After changing these values, run: <code class="inline-code">python backend/scripts/timescale_optimizations.py</code> to apply new policies.</p>
      </div>

      <div class="card">
        <h3>Monitoring</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr><td>Lookback Days</td><td><input v-model.number="factor.monitoring.lookback_days" type="number" min="7" max="365" class="num-input" /></td></tr>
            <tr><td>IC Drift Warning Threshold</td><td><input v-model.number="factor.monitoring.alert_threshold_warning" type="number" step="0.1" min="0" max="1" class="num-input" /></td></tr>
            <tr><td>IC Drift Critical Threshold</td><td><input v-model.number="factor.monitoring.alert_threshold_critical" type="number" step="0.1" min="0" max="1" class="num-input" /></td></tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Fama-MacBeth</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr><td>Winsorize %</td><td><input v-model.number="factor.fama_macbeth.winsorize_pct" type="number" step="0.5" min="0" max="10" class="num-input" /></td></tr>
            <tr><td>Max Factors Per Regression</td><td><input v-model.number="factor.fama_macbeth.max_factors_per_regression" type="number" min="1" max="50" class="num-input" /></td></tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Synthesis / Evolution</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr><td>Evolution Generations</td><td><input v-model.number="factor.synthesis.evolution_generations" type="number" min="1" max="100" class="num-input" /></td></tr>
            <tr><td>Population Size</td><td><input v-model.number="factor.synthesis.evolution_population" type="number" min="10" max="200" class="num-input" /></td></tr>
            <tr><td>Mutation Rate</td><td><input v-model.number="factor.synthesis.mutation_rate" type="number" step="0.05" min="0" max="1" class="num-input" /></td></tr>
            <tr><td>Crossover Rate</td><td><input v-model.number="factor.synthesis.crossover_rate" type="number" step="0.05" min="0" max="1" class="num-input" /></td></tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Notifications</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr><td>Max Notifications</td><td><input v-model.number="factor.notifications.max_notifications" type="number" min="10" max="1000" class="num-input" /></td></tr>
            <tr><td>Poll Interval (seconds)</td><td><input v-model.number="factor.notifications.poll_interval_seconds" type="number" min="1" max="30" class="num-input" /></td></tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ════════════════ TRADING TAB ════════════════ -->
    <div v-if="activeTab === 'backtest' && !loading" class="tab-content">
      <div class="card">
        <h3>Engine</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr><td>Initial Capital</td><td><input v-model.number="backtest.initial_capital" type="number" min="10000" class="num-input" /></td></tr>
            <tr><td>Top N Stocks</td><td><input v-model.number="backtest.engine.top_n" type="number" min="1" max="200" class="num-input" /></td></tr>
            <tr><td>Benchmark</td><td><input v-model="backtest.engine.benchmark" class="text-input" style="width:100px" /></td></tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Cost Model</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr><td>Commission Rate</td><td><input v-model.number="backtest.cost.commission_rate" type="number" step="0.00005" min="0" max="0.01" class="num-input" /></td></tr>
            <tr><td>Commission Min (CNY)</td><td><input v-model.number="backtest.cost.commission_min" type="number" min="0" class="num-input" /></td></tr>
            <tr><td>Stamp Duty Rate</td><td><input v-model.number="backtest.cost.stamp_duty_rate" type="number" step="0.0001" min="0" max="0.01" class="num-input" /></td></tr>
            <tr><td>Transfer Fee Rate</td><td><input v-model.number="backtest.cost.transfer_fee_rate" type="number" step="0.00001" min="0" class="num-input" /></td></tr>
            <tr><td>Slippage Rate</td><td><input v-model.number="backtest.cost.slippage_rate" type="number" step="0.0005" min="0" max="0.05" class="num-input" /></td></tr>
          </tbody>
        </table>
        <p class="hint">These values should match your actual broker costs for accurate backtest results.</p>
      </div>
    </div>

    <!-- ════════════════ WORKER TAB ════════════════ -->
    <div v-if="activeTab === 'auth' && !loading" class="tab-content">
      <div class="card">
        <h3>Tokens</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr><td>Token Expiry (hours)</td><td><input v-model.number="auth.token_expiry_hours" type="number" min="1" max="168" class="num-input" /></td></tr>
            <tr><td>Token Expiry "Remember Me" (days)</td><td><input v-model.number="auth.token_expiry_remember_days" type="number" min="1" max="30" class="num-input" /></td></tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Rate Limiting</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr><td>Max Attempts Per Window</td><td><input v-model.number="auth.rate_limit_max" type="number" min="1" max="100" class="num-input" /></td></tr>
            <tr><td>Rate Limit Window (seconds)</td><td><input v-model.number="auth.rate_limit_window_seconds" type="number" min="10" max="600" class="num-input" /></td></tr>
          </tbody>
        </table>
      </div>
    </div>
    <div v-if="activeTab === 'system' && !loading" class="tab-content">
      <div class="card">
        <h3>Timeouts</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value</th></tr></thead>
          <tbody>
            <tr>
              <td>Compute Job Timeout (seconds)</td>
              <td><input v-model.number="system.compute_job_timeout_seconds" type="number" min="60" max="7200" class="num-input" /></td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Cleanup Policies</h3>
        <table class="af settings-table">
          <thead><tr><th>Setting</th><th>Value (days)</th></tr></thead>
          <tbody>
            <tr><td>Compute Log Retention</td><td><input v-model.number="system.cleanup_policies.compute_log_retention_days" type="number" min="1" class="num-input" /></td></tr>
            <tr><td>Analysis Job Retention</td><td><input v-model.number="system.cleanup_policies.analysis_job_retention_days" type="number" min="1" class="num-input" /></td></tr>
            <tr><td>Minute Data Retention</td><td><input v-model.number="system.cleanup_policies.minute_data_retention_days" type="number" min="1" class="num-input" /></td></tr>
            <tr><td>Daily Data Retention</td><td><input v-model.number="system.cleanup_policies.daily_data_retention_days" type="number" min="1" class="num-input" /></td></tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }
.header-actions { display: flex; gap: 8px; align-items: center; }
.save-success { font-size: 12px; color: #059669; font-weight: 600; }

/* Tabs */
.tabs-bar { display: flex; gap: 0; border-bottom: 1px solid var(--border); margin-bottom: 16px; }
.tab-btn { padding: 6px 16px; border: none; background: none; font-size: 12px; color: var(--text2); cursor: pointer; border-bottom: 2px solid transparent; transition: all 0.15s; }
.tab-btn:hover { color: var(--text1); }
.tab-btn.active { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; }

.loading { text-align: center; padding: 40px; color: var(--text2); font-size: 13px; }
.tab-content { display: flex; flex-direction: column; gap: 16px; max-width: 640px; }

/* Cards */
.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 16px; }
.card h3 { margin: 0 0 10px; font-size: 14px; font-weight: 600; }

/* Tables */
.settings-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.settings-table th { text-align: left; padding: 6px 6px; color: var(--text2); font-weight: 600; font-size: 9px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.settings-table td { padding: 6px 6px; border-bottom: 1px solid var(--border); }

/* Inputs */
.text-input { flex: 1; padding: 4px 8px; font-size: 12px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); }
.text-input:focus { outline: none; border-color: var(--primary); }
.num-input { width: 80px; padding: 3px 6px; font-size: 11px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-family: var(--mono); text-align: right; }
.num-input:focus { outline: none; border-color: var(--primary); }
.af-select { padding: 3px 6px; font-size: 11px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); }

/* Toggle */
.toggle-label { display: inline-flex; align-items: center; cursor: pointer; }
.toggle-label input { display: none; }
.toggle-track { width: 28px; height: 14px; background: #ccc; border-radius: 7px; position: relative; transition: background 0.2s; }
.toggle-label input:checked + .toggle-track { background: var(--primary); }
.toggle-thumb { width: 10px; height: 10px; background: white; border-radius: 50%; position: absolute; top: 2px; left: 2px; transition: left 0.2s; }
.toggle-label input:checked + .toggle-track .toggle-thumb { left: 16px; }

/* Badges & tags */
.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }
.badge.daily { background: #dbeafe; color: #1e40af; }
.badge.minute { background: #ede9fe; color: #6d28d9; }
.badge.tick { background: #ffedd5; color: #c2410c; }
.info-tag { font-size: 10px; padding: 2px 6px; background: #f0fdf4; color: #166534; border-radius: 4px; border: 1px solid #bbf7d0; }
.text-muted { font-size: 11px; color: var(--text2); }
.mono { font-family: var(--mono); }
.hint { margin: 8px 0 0; font-size: 10px; color: var(--text2); }
.unit { font-size: 10px; color: var(--text2); margin-left: 4px; }
.inline-code { font-family: var(--mono); background: var(--bg); padding: 1px 4px; border-radius: 3px; font-size: 10px; }
.time-input { padding: 3px 6px; font-size: 11px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-family: var(--mono); }
.time-input:focus { outline: none; border-color: var(--primary); }
.sync-result { font-size: 11px; font-weight: 600; }
.sync-result.ok { color: #059669; }
.sync-result.err { color: #dc2626; }
.sync-status { margin-top: 8px; font-size: 11px; display: flex; align-items: center; gap: 6px; }
.status-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.status-dot.ok { background: #059669; }
.status-dot.err { background: #dc2626; }

/* Form row */
.form-row { display: flex; align-items: center; gap: 12px; margin-bottom: 8px; }
.field-label { min-width: 160px; font-size: 12px; color: var(--text2); }

/* Buttons */
.btn { padding: 5px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); cursor: pointer; }
.btn:disabled { opacity: 0.4; cursor: default; }
.btn-primary { background: var(--primary, #409EFF); color: white; border-color: var(--primary, #409EFF); }
.btn-sm { padding: 4px 10px; font-size: 11px; }
</style>
