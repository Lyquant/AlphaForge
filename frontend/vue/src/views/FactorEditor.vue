<script setup lang="ts">
/**
 * Factor Editor — define custom factors via formula expressions.
 * Supports OHLCV fields, rolling windows, EWM, lag, rank, zscore.
 * Backend: POST /api/factor/custom
 */
import { ref, computed, onMounted, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { factorsApi } from '@/services/factors'
import { poolsApi } from '@/services/data'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const router = useRouter()

// Expression
const expression = ref('')
const factorName = ref('')
const stockPool = ref('')
const startDate = ref('')
const endDate = ref('')
const saveFactor = ref(false)
const loading = ref(false)
const saving = ref(false)
const error = ref('')

// Result
const result = ref<any>(null)
const symbols = ref<string[]>([])

// Pools
const pools = ref<any[]>([])

// Factor list for symbol resolution
const factorList = ref<any[]>([])

// ── Syntax Highlighting ──
const KEYWORDS = ['close', 'open', 'high', 'low', 'volume', 'amount', 'vwap',
  'rolling_mean', 'rolling_std', 'rolling_sum', 'rolling_min', 'rolling_max',
  'ewm_mean', 'rank', 'zscore', 'log', 'abs', 'sign', 'lag', 'diff',
  'if_else', 'where', 'ts_max', 'ts_min', 'ts_argmax', 'ts_argmin']

function highlightExpression(expr: string): string {
  if (!expr) return ''
  let html = expr
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  // Keywords
  for (const kw of KEYWORDS) {
    html = html.replace(new RegExp(`\\b(${kw})\\b`, 'g'), '<span class="kw">$1</span>')
  }
  // Numbers
  html = html.replace(/\b(\d+\.?\d*)\b/g, '<span class="num">$1</span>')
  // Strings
  html = html.replace(/'([^']*)'/g, '<span class="str">\'$1\'</span>')
  return html
}
const templates = [
  { label: 'MA Ratio (5/20)', expr: 'close / rolling_mean(close, 20) - 1', name: 'ma_ratio_5_20' },
  { label: 'MA Ratio (10/60)', expr: 'close / rolling_mean(close, 60) - 1', name: 'ma_ratio_10_60' },
  { label: 'Volume Surge', expr: 'volume / rolling_mean(volume, 20)', name: 'vol_surge' },
  { label: 'ROC 10d', expr: '(close - lag(close, 10)) / lag(close, 10)', name: 'roc_10' },
  { label: 'Volatility 20d', expr: 'rolling_std(close / lag(close, 1) - 1, 20)', name: 'vol_20' },
  { label: 'Return Rank', expr: 'rank(close / lag(close, 20) - 1)', name: 'ret_rank_20' },
  { label: 'Z-Score Return', expr: 'zscore(close / lag(close, 10) - 1)', name: 'ret_zscore_10' },
  { label: 'Volume-Return Corr', expr: 'rolling_corr(pct_change(close, 1), pct_change(volume, 1), 20)', name: 'vol_ret_corr_20' },
  { label: 'EWM Momentum', expr: 'ewm_mean(close / lag(close, 1) - 1, 10)', name: 'ewm_mom_10' },
  { label: 'Range Position', expr: '(close - rolling_min(low, 20)) / (rolling_max(high, 20) - rolling_min(low, 20) + 0.01)', name: 'range_pos_20' },
]

const allFactors = computed(() => {
  const cats = new Map<string, string[]>()
  for (const f of factorList.value) {
    const cat = f.category || 'Other'
    if (!cats.has(cat)) cats.set(cat, [])
    cats.get(cat)!.push(f.factor_name)
  }
  return [...cats.entries()].sort((a, b) => a[0].localeCompare(b[0]))
})

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch(_e) { pools.value = [] }
}

async function loadFactorList() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    factorList.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch(_e) { /* ignore */ }
}

async function resolveSymbols() {
  if (stockPool.value) {
    const pool = pools.value.find(p => p.name === stockPool.value)
    if (pool) return pool.symbols || []
  }
  // Default: use first 100 symbols from the first factor with data
  if (factorList.value.length > 0) {
    const resp = await factorsApi.listFactorsWithIC() as any
    const factors = (resp.factors || []).filter((f: any) => f.symbol_count > 0)
    if (factors.length > 0) {
      // Use a small sample
      return factors.slice(0, 50).map((f: any) => f.factor_name)
    }
  }
  return []
}

function useTemplate(t: typeof templates[0]) {
  expression.value = t.expr
  factorName.value = t.name
}

let chart: echarts.ECharts | null = null

async function compute() {
  if (!expression.value.trim()) { error.value = 'Expression is required'; return }
  loading.value = true; error.value = ''; result.value = null
  chart?.dispose(); chart = null

  try {
    const resp = await factorsApi.computeCustom({
      expression: expression.value.trim(),
      stock_pool: stockPool.value || undefined,
      start_date: startDate.value || undefined,
      end_date: endDate.value || undefined,
      factor_name: factorName.value || undefined,
      save: saveFactor.value,
    }) as any

    if (resp.status === 'empty') {
      error.value = 'No data returned. Check expression, stock pool, and date range.'
      loading.value = false
      return
    }

    result.value = resp
    await nextTick()
    setTimeout(renderChart, 50)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || e?.message || 'Computation failed'
  } finally {
    loading.value = false
  }
}

function renderChart() {
  if (!result.value) return
  const el = document.getElementById('custom-chart')
  if (!el) return
  chart?.dispose()
  chart = echarts.init(el)

  const data = result.value.chart_data || []
  if (!data.length) return

  const dates = data.map((d: any) => d.date?.slice(5, 10) || '')
  const means = data.map((d: any) => d.mean ?? 0)
  const stds = data.map((d: any) => d.std ?? 0)

  chart.setOption({
    grid: { top: 30, right: 16, bottom: 28, left: 56 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => (v * 100).toFixed(1) + '%' } },
    tooltip: { trigger: 'axis' },
    series: [
      {
        name: 'Cross-sectional Mean', type: 'line', data: means.map((v: number) => +(v * 100).toFixed(2)),
        smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#3b82f6' },
      },
    ],
  })
}

async function saveAndRegister() {
  if (!result.value || !expression.value.trim()) return
  saving.value = true
  try {
    const resp = await factorsApi.saveCustomFactor({
      expression: expression.value.trim(),
      stock_pool: stockPool.value || undefined,
      start_date: startDate.value || undefined,
      end_date: endDate.value || undefined,
      factor_name: factorName.value || undefined,
    }) as any
    result.value.saved = true
    result.value.factor_name = resp.factor_name
    result.value.factor_id = resp.factor_id
  } catch (e: any) {
    error.value = 'Save failed: ' + (e?.response?.data?.detail || e.message)
  } finally { saving.value = false }
}

function goToAnalysis(name: string) {
  router.push(`/factor/${encodeURIComponent(name)}`)
}

function goToRisk(name: string) {
  router.push({ path: '/factor-risk', query: { factor: name } })
}

onMounted(async () => {
  await loadPools()
  await loadFactorList()
  // Set default date range to last 1 year
  const now = new Date()
  endDate.value = now.toISOString().slice(0, 10)
  const yearAgo = new Date(now)
  yearAgo.setFullYear(yearAgo.getFullYear() - 1)
  startDate.value = yearAgo.toISOString().slice(0, 10)
})
</script>

<template>
  <div class="editor-page">
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Factor Editor</h2>
        <span class="stats">Define custom factors via formula expressions</span>
      </div>
    </div>

    <div class="layout">
      <!-- Left Panel: Editor -->
      <div class="left-panel">
        <!-- Expression -->
        <div class="card">
          <div class="card-title">Expression</div>
          <textarea v-model="expression" class="expr-input"
                    placeholder="e.g. close / rolling_mean(close, 20) - 1"
                    rows="3" />
          <div v-if="expression" class="expr-highlight" v-html="highlightExpression(expression)"></div>
          <div class="form-row">
            <div class="form-group">
              <label>Factor Name</label>
              <input v-model="factorName" class="af-input" placeholder="auto-generated" />
            </div>
          </div>
          <div class="form-row">
            <div class="form-group">
              <label>Stock Pool</label>
              <select v-model="stockPool" class="af-select">
                <option value="">All Stocks</option>
                <option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option>
              </select>
            </div>
            <div class="form-group">
              <label>Start Date</label>
              <input v-model="startDate" type="date" class="af-input" />
            </div>
            <div class="form-group">
              <label>End Date</label>
              <input v-model="endDate" type="date" class="af-input" />
            </div>
          </div>
          <div class="form-group">
            <label class="checkbox-label">
              <input v-model="saveFactor" type="checkbox" />
              Save to factor registry after compute
            </label>
          </div>
          <div v-if="error" class="error-msg">{{ error }}</div>
          <div class="actions">
            <button class="btn btn-primary btn-sm" :disabled="loading || !expression" @click="compute">
              {{ loading ? 'Computing...' : 'Compute' }}
            </button>
            <button class="btn btn-sm" :disabled="!result || saving || result.saved" @click="saveAndRegister">
              {{ saving ? 'Saving...' : result.saved ? '✅ Saved' : 'Save & Register' }}
            </button>
          </div>
        </div>

        <!-- Quick Templates -->
        <div class="card">
          <div class="card-title">Quick Templates</div>
          <div class="template-grid">
            <div v-for="t in templates" :key="t.expr"
                 class="template-chip"
                 @click="useTemplate(t)">
              {{ t.label }}
            </div>
          </div>
        </div>

        <!-- Available Operators -->
        <div class="card">
          <div class="card-title">Available Operators</div>
          <div class="ops-list">
            <div class="ops-group">
              <strong>Fields:</strong> close, open, high, low, volume, amount
            </div>
            <div class="ops-group">
              <strong>Rolling:</strong> rolling_mean, rolling_std, rolling_min, rolling_max, rolling_sum, rolling_corr
            </div>
            <div class="ops-group">
              <strong>Transform:</strong> lag, shift, ewm_mean, rank, zscore, pct_change
            </div>
            <div class="ops-group">
              <strong>Math:</strong> +, -, *, /, %, abs, log, sqrt, sign
            </div>
          </div>
        </div>
      </div>

      <!-- Right Panel: Results -->
      <div class="right-panel">
        <div v-if="!result && !loading" class="placeholder">
          <p>Enter a factor expression and click <strong>Compute</strong>.</p>
          <p class="hint">Use quick templates above to get started.</p>
        </div>

        <div v-if="loading" class="loading">
          <div class="spinner"></div>
          <p>Computing factor...</p>
        </div>

        <template v-if="result">
          <!-- Summary -->
          <div class="card" style="margin-bottom: 12px;">
            <div class="card-header-row">
              <span class="card-title">Result — {{ result.expression }}</span>
              <span v-if="result.saved" class="status-pass">Saved as: {{ result.factor_name }}</span>
              <span v-else class="status-info">Preview mode</span>
            </div>
            <div class="metrics-grid">
              <div class="metric-card">
                <span class="metric-label">Rows</span>
                <span class="metric-value">{{ result.rows?.toLocaleString() ?? 0 }}</span>
              </div>
              <div class="metric-card">
                <span class="metric-label">Symbols</span>
                <span class="metric-value">{{ result.symbol_count ?? 0 }}</span>
              </div>
              <div class="metric-card">
                <span class="metric-label">Dates</span>
                <span class="metric-value">{{ result.date_count ?? 0 }}</span>
              </div>
              <div class="metric-card">
                <span class="metric-label">Mean</span>
                <span class="metric-value">{{ result.stats?.mean != null ? (result.stats.mean * 100).toFixed(2) + '%' : '—' }}</span>
              </div>
              <div class="metric-card">
                <span class="metric-label">Std</span>
                <span class="metric-value">{{ result.stats?.std != null ? (result.stats.std * 100).toFixed(2) + '%' : '—' }}</span>
              </div>
              <div class="metric-card">
                <span class="metric-label">Skew</span>
                <span class="metric-value">{{ result.stats?.skew != null ? result.stats.skew.toFixed(3) : '—' }}</span>
              </div>
            </div>
          </div>

          <!-- Chart -->
          <div class="card card-chart" style="margin-bottom: 12px;">
            <div class="card-title">Cross-Sectional Mean Over Time</div>
            <div id="custom-chart" style="height: 240px;"></div>
          </div>

          <!-- Actions -->
          <div class="card" style="margin-bottom: 12px;">
            <div class="card-title">Next Steps</div>
            <div class="next-actions">
              <button class="btn btn-sm" :disabled="!result.factor_name" @click="goToAnalysis(result.factor_name)">
                → Deep Analysis
              </button>
              <button class="btn btn-sm" @click="router.push({ path: '/factor-screening', query: { factors: result.factor_name } })">
                → Screening
              </button>
              <button class="btn btn-sm" @click="router.push({ path: '/factor-combination', query: { factors: result.factor_name } })">
                → Combination
              </button>
              <button class="btn btn-sm" @click="goToRisk(result.factor_name)">
                → Risk
              </button>
            </div>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }

.layout { display: grid; grid-template-columns: 340px 1fr; gap: 16px; align-items: start; }
.left-panel { display: flex; flex-direction: column; gap: 12px; position: sticky; top: 16px; }
.right-panel { display: flex; flex-direction: column; gap: 12px; min-width: 0; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-title { font-size: 10px; text-transform: uppercase; color: var(--text2); font-weight: 600; margin-bottom: 10px; }
.card-header-row { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }

.expr-input { width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-family: var(--mono); font-size: 13px; resize: vertical; box-sizing: border-box; }
.expr-input:focus { outline: none; border-color: var(--primary); }
.af-input { width: 100%; padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.af-input:focus { outline: none; border-color: var(--primary); }
.af-select { width: 100%; padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; }

.form-row { display: flex; gap: 8px; margin-top: 8px; }
.form-group { flex: 1; display: flex; flex-direction: column; gap: 2px; }
.form-group label { font-size: 10px; color: var(--text2); text-transform: uppercase; }

.checkbox-label { display: flex; align-items: center; gap: 6px; font-size: 12px !important; cursor: pointer; }

.actions { display: flex; gap: 8px; margin-top: 10px; }

.template-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; }
.template-chip { padding: 4px 8px; font-size: 10px; border-radius: 4px; background: var(--bg); cursor: pointer; border: 1px solid var(--border); text-align: center; }
.template-chip:hover { border-color: var(--primary); background: var(--hover); }

.ops-list { display: flex; flex-direction: column; gap: 4px; font-size: 11px; }
.ops-group { color: var(--text2); }
.ops-group strong { color: var(--text); }

.placeholder { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; }
.hint { font-size: 12px; margin-top: 4px; color: var(--text2); }
.loading { text-align: center; padding: 60px; color: var(--text2); }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

.error-msg { font-size: 11px; color: #dc2626; margin-top: 8px; }

.metrics-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.metric-card { text-align: center; padding: 8px; background: var(--bg); border-radius: 6px; }
.metric-label { font-size: 9px; color: var(--text2); text-transform: uppercase; display: block; }
.metric-value { font-size: 14px; font-weight: 700; display: block; }

.next-actions { display: flex; gap: 8px; flex-wrap: wrap; }

.status-pass { font-size: 10px; padding: 2px 8px; background: #dcfce7; color: #15803d; border-radius: 4px; }
.status-info { font-size: 10px; padding: 2px 8px; background: var(--hover); color: var(--text2); border-radius: 4px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: var(--primary); color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }

/* Expression Syntax Highlighting */
.expr-highlight {
  margin-top: 4px; padding: 8px 10px; background: var(--bg);
  border: 1px solid var(--border); border-radius: 4px;
  font-family: var(--mono); font-size: 12px; line-height: 1.5;
  color: var(--text); min-height: 20px;
}
.expr-highlight .kw { color: #c084fc; font-weight: 500; }
.expr-highlight .num { color: #f59e0b; }
.expr-highlight .str { color: #059669; }
</style>
