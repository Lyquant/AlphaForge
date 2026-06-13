<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { systemApi } from '../services/system'

const activeTab = ref('data')
const loading = ref(false)
const saving = ref(false)
const savedMsg = ref('')

// ── Settings state ─────────────────────────────────────────────
interface FreqConfig { auto_sync: boolean; retention_days: number }
interface SourceConfig { primary: string; fallbacks: string[] }

const data = reactive({
  qmt_url: 'http://localhost:9000',
  frequencies: {
    daily:   { auto_sync: true,  retention_days: 730 } as FreqConfig,
    minute:  { auto_sync: true,  retention_days: 90 }  as FreqConfig,
    tick:    { auto_sync: false, retention_days: 30 }  as FreqConfig,
  },
  sources: {
    daily_bars:  { primary: 'qmt', fallbacks: ['akshare', 'baostock'] } as SourceConfig,
    minute_bars: { primary: 'qmt', fallbacks: [] } as SourceConfig,
    fundamental: { primary: 'akshare', fallbacks: ['baostock'] } as SourceConfig,
  },
})

const factor = reactive({
  compute_pool_workers: 2,
  analysis_pool_workers: 3,
  compute_job_timeout_seconds: 1800,
  defaults: { max_symbols_per_pool: 5000, max_factors_per_query: 50, max_analysis_symbols: 100, default_lookback_years: 2, default_factor_limit: 200, default_forward_period: 1, default_ic_bins: 12, default_n_groups: 5 },
  mining: { min_abs_ic: 0.02, min_ir: 0.3, min_symbols: 50, train_ratio: 0.7, max_mine_candidates: 200 },
  portfolio: { initial_capital: 1000000, top_n: 30, cash_buffer: 0.05, commission_rate: 0.0003, stamp_duty_rate: 0.0005, slippage_bps: 3.0 },
  risk: { max_drawdown_pct: 0.15, max_single_weight: 0.10, var_confidence: 0.95, risk_aversion: 3.0, max_weight: 0.5 },
  feature_flags: { enable_industry_neutral: true, enable_genetic_programming: true, enable_sse_notifications: true },
})

const system = reactive({
  compute_job_timeout_seconds: 1800,
  heartbeat_timeout_seconds: 120,
  poll_error_max: 20,
  cleanup_policies: { compute_log_retention_days: 30, analysis_job_retention_days: 90, minute_data_retention_days: 90, daily_data_retention_days: 3650 },
})

// ── Fetch settings ─────────────────────────────────────────────
async function loadSettings() {
  loading.value = true
  try {
    const resp = await systemApi.settings()
    const s = (resp as any).data || (resp as any)

    // Data
    if (s.data) {
      data.qmt_url = s.data.qmt_url || data.qmt_url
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
    }

    // Factor
    if (s.factor) {
      factor.compute_pool_workers = s.factor.compute_pool_workers ?? factor.compute_pool_workers
      factor.analysis_pool_workers = s.factor.analysis_pool_workers ?? factor.analysis_pool_workers
      factor.compute_job_timeout_seconds = s.factor.compute_job_timeout_seconds ?? factor.compute_job_timeout_seconds
      if (s.factor.defaults) Object.assign(factor.defaults, s.factor.defaults)
      if (s.factor.mining) Object.assign(factor.mining, s.factor.mining)
      if (s.factor.portfolio) Object.assign(factor.portfolio, s.factor.portfolio)
      if (s.factor.risk) Object.assign(factor.risk, s.factor.risk)
      if (s.factor.feature_flags) Object.assign(factor.feature_flags, s.factor.feature_flags)
    }

    // System
    if (s.system) {
      system.compute_job_timeout_seconds = s.system.compute_job_timeout_seconds ?? system.compute_job_timeout_seconds
      system.heartbeat_timeout_seconds = s.system.heartbeat_timeout_seconds ?? system.heartbeat_timeout_seconds
      system.poll_error_max = s.system.poll_error_max ?? system.poll_error_max
      if (s.system.cleanup_policies) Object.assign(system.cleanup_policies, s.system.cleanup_policies)
    }
  } catch (e) {
    console.error('Failed to load settings:', e)
  } finally {
    loading.value = false
  }
}

// ── Save ───────────────────────────────────────────────────────
async function saveData() {
  await saveSection('data', { data })
}
async function saveFactor() {
  await saveSection('factor', { factor })
}
async function saveSystem() {
  await saveSection('system', { system })
}

async function saveSection(section: string, body: any) {
  saving.value = true
  savedMsg.value = ''
  try {
    await systemApi.updateSettings(body)
    savedMsg.value = 'Saved ✓'
    setTimeout(() => { savedMsg.value = '' }, 2000)
  } catch (e: any) {
    savedMsg.value = 'Save failed: ' + (e.response?.data?.detail || e.message)
  } finally {
    saving.value = false
  }
}

// ── Source options ─────────────────────────────────────────────
const sourceOptions = [
  { value: 'qmt', label: 'QMT' },
  { value: 'akshare', label: 'AkShare' },
  { value: 'baostock', label: 'BaoStock' },
]

onMounted(loadSettings)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Settings</h2>
      <div class="header-actions">
        <span v-if="savedMsg" class="saved-msg">{{ savedMsg }}</span>
      </div>
    </div>

    <!-- Tab bar -->
    <div class="tabs-bar">
      <button class="tab-btn" :class="{ active: activeTab === 'data' }" @click="activeTab = 'data'">Data</button>
      <button class="tab-btn" :class="{ active: activeTab === 'factor' }" @click="activeTab = 'factor'">Factor</button>
      <button class="tab-btn" :class="{ active: activeTab === 'system' }" @click="activeTab = 'system'">System</button>
    </div>

    <div v-if="loading" class="loading">Loading settings...</div>

    <!-- ════════════════ DATA TAB ════════════════ -->
    <div v-if="activeTab === 'data' && !loading" class="tab-content">
      <div class="card">
        <div class="card-header"><h3>QMT Connection</h3></div>
        <div class="form-row">
          <label class="field-label">QMT Terminal URL</label>
          <input v-model="data.qmt_url" class="af-input" placeholder="http://192.168.1.100:9000" />
          <span class="hint">Address of the QMT trading terminal. Change requires restart to take effect.</span>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><h3>Auto Sync & Retention</h3></div>
        <table class="af">
          <thead><tr><th>Frequency</th><th>Auto Sync</th><th>Retention (days)</th></tr></thead>
          <tbody>
            <tr v-for="(cfg, freq) in data.frequencies" :key="freq">
              <td class="freq-label">{{ freq }}</td>
              <td>
                <label class="toggle">
                  <input type="checkbox" v-model="cfg.auto_sync" />
                  <span class="toggle-track"><span class="toggle-thumb"></span></span>
                </label>
              </td>
              <td><input v-model.number="cfg.retention_days" type="number" min="1" max="3650" class="num-input" /></td>
            </tr>
          </tbody>
        </table>
        <span class="hint">Auto sync runs at 16:00 on trading days. Retention prunes data older than the specified days.</span>
      </div>

      <div class="card">
        <div class="card-header"><h3>Data Sources</h3></div>
        <table class="af">
          <thead><tr><th>Data Type</th><th>Primary Source</th><th>Fallbacks</th></tr></thead>
          <tbody>
            <tr v-for="(src, dtype) in data.sources" :key="dtype">
              <td class="freq-label">{{ dtype }}</td>
              <td>
                <select v-model="src.primary" class="af-select">
                  <option v-for="opt in sourceOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
                </select>
              </td>
              <td class="fallbacks-cell">
                <template v-if="src.fallbacks.length">
                  <span v-for="(fb, i) in src.fallbacks" :key="i" class="fallback-tag">{{ fb }}</span>
                </template>
                <span v-else class="text-muted">None</span>
              </td>
            </tr>
          </tbody>
        </table>
        <span class="hint">Primary source is tried first; fallbacks are tried in order if primary fails.</span>
      </div>

      <div class="save-row">
        <button class="btn btn-primary" :disabled="saving" @click="saveData">{{ saving ? 'Saving...' : 'Save Data Settings' }}</button>
      </div>
    </div>

    <!-- ════════════════ FACTOR TAB ════════════════ -->
    <div v-if="activeTab === 'factor' && !loading" class="tab-content">
      <div class="card">
        <div class="card-header"><h3>Compute</h3></div>
        <div class="settings-grid">
          <div class="form-row">
            <label class="field-label">Compute Pool Workers</label>
            <input v-model.number="factor.compute_pool_workers" type="number" min="1" max="8" class="num-input" />
            <span class="hint">Max concurrent factor compute threads (1–8)</span>
          </div>
          <div class="form-row">
            <label class="field-label">Analysis Pool Workers</label>
            <input v-model.number="factor.analysis_pool_workers" type="number" min="1" max="8" class="num-input" />
            <span class="hint">Max concurrent analysis threads (1–8)</span>
          </div>
          <div class="form-row">
            <label class="field-label">Compute Timeout (seconds)</label>
            <input v-model.number="factor.compute_job_timeout_seconds" type="number" min="60" max="7200" class="num-input" />
            <span class="hint">Kill compute jobs that exceed this duration</span>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><h3>Analysis Defaults</h3></div>
        <div class="settings-grid">
          <div class="form-row">
            <label class="field-label">Max Symbols Per Pool</label>
            <input v-model.number="factor.defaults.max_symbols_per_pool" type="number" min="100" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Max Factors Per Query</label>
            <input v-model.number="factor.defaults.max_factors_per_query" type="number" min="1" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Max Analysis Symbols</label>
            <input v-model.number="factor.defaults.max_analysis_symbols" type="number" min="10" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Default Lookback (years)</label>
            <input v-model.number="factor.defaults.default_lookback_years" type="number" min="1" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Default Factor Limit</label>
            <input v-model.number="factor.defaults.default_factor_limit" type="number" min="10" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Default Forward Period</label>
            <input v-model.number="factor.defaults.default_forward_period" type="number" min="1" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Default IC Bins</label>
            <input v-model.number="factor.defaults.default_ic_bins" type="number" min="2" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Default N Groups</label>
            <input v-model.number="factor.defaults.default_n_groups" type="number" min="2" class="num-input" />
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><h3>Mining</h3></div>
        <div class="settings-grid">
          <div class="form-row">
            <label class="field-label">Min |IC|</label>
            <input v-model.number="factor.mining.min_abs_ic" type="number" step="0.01" min="0" max="1" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Min IR</label>
            <input v-model.number="factor.mining.min_ir" type="number" step="0.05" min="0" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Min Symbols</label>
            <input v-model.number="factor.mining.min_symbols" type="number" min="10" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Train Ratio</label>
            <input v-model.number="factor.mining.train_ratio" type="number" step="0.05" min="0.1" max="0.95" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Max Mine Candidates</label>
            <input v-model.number="factor.mining.max_mine_candidates" type="number" min="10" class="num-input" />
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><h3>Portfolio</h3></div>
        <div class="settings-grid">
          <div class="form-row">
            <label class="field-label">Initial Capital</label>
            <input v-model.number="factor.portfolio.initial_capital" type="number" min="10000" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Top N Stocks</label>
            <input v-model.number="factor.portfolio.top_n" type="number" min="1" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Cash Buffer</label>
            <input v-model.number="factor.portfolio.cash_buffer" type="number" step="0.01" min="0" max="0.5" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Commission Rate</label>
            <input v-model.number="factor.portfolio.commission_rate" type="number" step="0.0001" min="0" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Stamp Duty Rate</label>
            <input v-model.number="factor.portfolio.stamp_duty_rate" type="number" step="0.0001" min="0" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Slippage (bps)</label>
            <input v-model.number="factor.portfolio.slippage_bps" type="number" step="0.5" min="0" class="num-input" />
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><h3>Risk</h3></div>
        <div class="settings-grid">
          <div class="form-row">
            <label class="field-label">Max Drawdown %</label>
            <input v-model.number="factor.risk.max_drawdown_pct" type="number" step="0.01" min="0" max="1" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Max Single Weight</label>
            <input v-model.number="factor.risk.max_single_weight" type="number" step="0.01" min="0" max="1" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">VaR Confidence</label>
            <input v-model.number="factor.risk.var_confidence" type="number" step="0.01" min="0.5" max="0.999" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Risk Aversion</label>
            <input v-model.number="factor.risk.risk_aversion" type="number" step="0.5" min="0.1" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Max Weight</label>
            <input v-model.number="factor.risk.max_weight" type="number" step="0.05" min="0" max="1" class="num-input" />
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><h3>Feature Flags</h3></div>
        <div class="settings-grid">
          <div class="form-row toggle-row">
            <label class="field-label">Industry Neutral</label>
            <label class="toggle">
              <input type="checkbox" v-model="factor.feature_flags.enable_industry_neutral" />
              <span class="toggle-track"><span class="toggle-thumb"></span></span>
            </label>
          </div>
          <div class="form-row toggle-row">
            <label class="field-label">Genetic Programming</label>
            <label class="toggle">
              <input type="checkbox" v-model="factor.feature_flags.enable_genetic_programming" />
              <span class="toggle-track"><span class="toggle-thumb"></span></span>
            </label>
          </div>
          <div class="form-row toggle-row">
            <label class="field-label">SSE Notifications</label>
            <label class="toggle">
              <input type="checkbox" v-model="factor.feature_flags.enable_sse_notifications" />
              <span class="toggle-track"><span class="toggle-thumb"></span></span>
            </label>
          </div>
        </div>
      </div>

      <div class="save-row">
        <button class="btn btn-primary" :disabled="saving" @click="saveFactor">{{ saving ? 'Saving...' : 'Save Factor Settings' }}</button>
      </div>
    </div>

    <!-- ════════════════ SYSTEM TAB ════════════════ -->
    <div v-if="activeTab === 'system' && !loading" class="tab-content">
      <div class="card">
        <div class="card-header"><h3>Timeouts</h3></div>
        <div class="settings-grid">
          <div class="form-row">
            <label class="field-label">Compute Job Timeout (seconds)</label>
            <input v-model.number="system.compute_job_timeout_seconds" type="number" min="60" max="7200" class="num-input" />
            <span class="hint">Maximum duration before a compute job is killed</span>
          </div>
          <div class="form-row">
            <label class="field-label">Heartbeat Timeout (seconds)</label>
            <input v-model.number="system.heartbeat_timeout_seconds" type="number" min="30" max="600" class="num-input" />
            <span class="hint">Mark a worker offline after no heartbeat for this duration</span>
          </div>
          <div class="form-row">
            <label class="field-label">Max Poll Errors</label>
            <input v-model.number="system.poll_error_max" type="number" min="1" max="100" class="num-input" />
            <span class="hint">Shut down worker after this many consecutive poll failures</span>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><h3>Cleanup Policies</h3></div>
        <div class="settings-grid">
          <div class="form-row">
            <label class="field-label">Compute Log Retention (days)</label>
            <input v-model.number="system.cleanup_policies.compute_log_retention_days" type="number" min="1" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Analysis Job Retention (days)</label>
            <input v-model.number="system.cleanup_policies.analysis_job_retention_days" type="number" min="1" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Minute Data Retention (days)</label>
            <input v-model.number="system.cleanup_policies.minute_data_retention_days" type="number" min="1" class="num-input" />
          </div>
          <div class="form-row">
            <label class="field-label">Daily Data Retention (days)</label>
            <input v-model.number="system.cleanup_policies.daily_data_retention_days" type="number" min="1" class="num-input" />
          </div>
        </div>
      </div>

      <div class="save-row">
        <button class="btn btn-primary" :disabled="saving" @click="saveSystem">{{ saving ? 'Saving...' : 'Save System Settings' }}</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.page-header h2 { margin: 0; font-size: 18px; }
.saved-msg { color: var(--green); font-size: 13px; font-weight: 600; }

.tabs-bar { display: flex; gap: 0; border-bottom: 1px solid var(--border); margin-bottom: 20px; }
.tab-btn { padding: 8px 20px; border: none; background: none; font-size: 13px; color: var(--text2); cursor: pointer; border-bottom: 2px solid transparent; transition: all 0.15s; }
.tab-btn:hover { color: var(--text1); }
.tab-btn.active { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; }

.loading { text-align: center; padding: 40px; color: var(--text2); }
.tab-content { max-width: 720px; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 16px; margin-bottom: 16px; }
.card-header { margin-bottom: 12px; }
.card-header h3 { margin: 0; font-size: 14px; font-weight: 600; }

.form-row { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }
.form-row:last-child { margin-bottom: 0; }
.field-label { min-width: 200px; font-size: 12px; color: var(--text2); }
.hint { font-size: 10px; color: var(--text3); }

.settings-grid { display: flex; flex-direction: column; gap: 2px; }

.af-input { flex: 1; padding: 6px 10px; border: 1px solid var(--border); border-radius: 4px; font-size: 13px; background: var(--card); color: var(--text1); }
.af-input:focus { outline: none; border-color: var(--primary); }

.num-input { width: 120px; padding: 6px 10px; border: 1px solid var(--border); border-radius: 4px; font-size: 13px; background: var(--card); color: var(--text1); text-align: right; }
.num-input:focus { outline: none; border-color: var(--primary); }

.af-select { padding: 6px 10px; border: 1px solid var(--border); border-radius: 4px; font-size: 13px; background: var(--card); color: var(--text1); }

.toggle { display: inline-flex; align-items: center; cursor: pointer; }
.toggle input { display: none; }
.toggle-track { width: 36px; height: 20px; background: var(--border); border-radius: 10px; position: relative; transition: background 0.15s; }
.toggle-thumb { width: 16px; height: 16px; background: #fff; border-radius: 50%; position: absolute; top: 2px; left: 2px; transition: transform 0.15s; }
.toggle input:checked + .toggle-track { background: var(--primary); }
.toggle input:checked + .toggle-track .toggle-thumb { transform: translateX(16px); }

.toggle-row .field-label { min-width: 200px; }

table.af { width: 100%; border-collapse: collapse; font-size: 13px; }
table.af th { text-align: left; padding: 6px 10px; border-bottom: 1px solid var(--border); color: var(--text2); font-weight: 600; font-size: 11px; text-transform: uppercase; }
table.af td { padding: 8px 10px; border-bottom: 1px solid var(--border); }
.freq-label { font-weight: 600; font-family: var(--mono, monospace); }

.fallback-tag { display: inline-block; padding: 2px 8px; background: var(--border); border-radius: 3px; font-size: 11px; margin-right: 4px; font-family: var(--mono, monospace); }
.text-muted { color: var(--text3); font-size: 12px; }

.save-row { display: flex; justify-content: flex-end; padding: 12px 0; }
.btn { padding: 8px 16px; border: none; border-radius: 6px; font-size: 13px; font-weight: 600; cursor: pointer; }
.btn-primary { background: var(--primary); color: #fff; }
.btn-primary:disabled { opacity: 0.6; cursor: not-allowed; }
</style>
