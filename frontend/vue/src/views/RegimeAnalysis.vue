<script setup lang="ts">
/**
 * Regime Analysis — factor performance across market regimes.
 * Shows bull/bear/neutral IC metrics to detect regime-dependent factor behavior.
 */
import { ref, computed, onMounted, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { advancedAnalysisApi, factorsApi } from '@/services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const router = useRouter()

const factorName = ref('')
const stockPool = ref('')
const benchmark = ref('000300')

const result = ref<any>(null)
const loading = ref(false)
const error = ref('')
const availableFactors = ref<any[]>([])
const factorSearch = ref('')

let chart: echarts.ECharts | null = null

const filteredFactors = computed(() => {
  if (!factorSearch.value) return availableFactors.value
  const q = factorSearch.value.toLowerCase()
  return availableFactors.value.filter(f => f.factor_name.toLowerCase().includes(q))
})

async function loadFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    availableFactors.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch { availableFactors.value = [] }
}

async function runRegimeAnalysis() {
  if (!factorName.value) { error.value = 'Select a factor'; return }
  loading.value = true; error.value = ''; result.value = null
  try {
    result.value = await advancedAnalysisApi.regimeAnalysis(factorName.value, {
      stock_pool: stockPool.value || undefined,
      benchmark: benchmark.value,
    }) as any
    await nextTick()
    setTimeout(renderChart, 100)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Regime analysis failed'
  } finally { loading.value = false }
}

function renderChart() {
  const el = document.getElementById('regime-chart')
  if (!el || !result.value) return
  chart?.dispose()
  chart = echarts.init(el)

  const r = result.value
  const regimes = ['bull', 'bear', 'neutral']
  const icMeans = regimes.map(rk => r[rk]?.ic_mean || 0)
  const icIRs = regimes.map(rk => r[rk]?.ic_ir || 0)

  chart.setOption({
    title: { text: `Regime IC Comparison — ${factorName.value}`, left: 'center', textStyle: { fontSize: 13 } },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    legend: { data: ['IC Mean', 'IC IR'], bottom: 0, textStyle: { fontSize: 10 } },
    grid: { top: 30, right: 20, bottom: 40, left: 60 },
    xAxis: { type: 'category', data: ['Bull', 'Bear', 'Neutral'], axisLabel: { fontSize: 11 } },
    yAxis: { type: 'value', splitLine: { lineStyle: { type: 'dashed' } }, axisLabel: { fontSize: 9 } },
    series: [
      { name: 'IC Mean', type: 'bar', data: icMeans, itemStyle: { color: (p: any) => p.value > 0.03 ? '#059669' : p.value < -0.03 ? '#dc2626' : '#64748b' }, barWidth: 40, label: { show: true, formatter: (p: any) => (p.value * 100).toFixed(2) + '%', position: 'top', fontSize: 10 } },
      { name: 'IC IR', type: 'line', data: icIRs, smooth: true, symbolSize: 8, lineStyle: { width: 2, color: '#f59e0b' }, label: { show: true, formatter: (p: any) => p.value.toFixed(2), position: 'top', fontSize: 10, offset: [0, 10] } },
    ],
  })
}

function handleResize() { chart?.resize() }
function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function fmtNum(v: number | null, d = 2) { return v != null ? v.toFixed(d) : '—' }
function icClass(v: number) { return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : '' }

const regimeLabels = [
  { key: 'bull', icon: '🐂', label: 'Bull Market', desc: 'Market returns above 75th percentile' },
  { key: 'bear', icon: '🐻', label: 'Bear Market', desc: 'Market returns below 25th percentile' },
  { key: 'neutral', icon: '➡️', label: 'Neutral', desc: 'Market returns between 25th-75th percentile' },
]

onMounted(async () => { await loadFactors(); window.addEventListener('resize', handleResize) })
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Market Regime Analysis</h2>
        <span class="stats">Evaluate factor performance across bull/bear/neutral regimes</span>
      </div>
      <button class="btn btn-sm" @click="router.push('/factor-registry')">← Back to Registry</button>
    </div>

    <div class="layout">
      <!-- Left: Config -->
      <div class="left-panel">
        <div class="card">
          <div class="card-header"><span class="card-title">Select Factor</span></div>
          <input v-model="factorSearch" class="input-full" placeholder="Search..." />
          <div class="factor-list">
            <div v-for="f in filteredFactors" :key="f.factor_name"
                 class="factor-item" :class="{ selected: factorName === f.factor_name }"
                 @click="factorName = f.factor_name">
              <span class="factor-name">{{ f.factor_name }}</span>
              <span class="factor-ic">{{ (f.ic_mean * 100).toFixed(2) }}%</span>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-header"><span class="card-title">Config</span></div>
          <label class="param-label">Benchmark
            <input v-model="benchmark" class="input-sm" />
          </label>
        </div>

        <button class="btn btn-primary" :disabled="loading || !factorName" @click="runRegimeAnalysis">
          {{ loading ? 'Computing...' : 'Run Regime Analysis' }}
        </button>
      </div>

      <!-- Right: Results -->
      <div class="right-panel">
        <div v-if="error" class="error-banner">{{ error }}</div>
        <div v-if="loading" class="loading-state"><div class="spinner"></div><p>Analyzing market regimes...</p></div>

        <template v-if="result && !loading">
          <!-- Regime Thresholds -->
          <div class="threshold-info">
            <span>Bull threshold: top {{ result.thresholds?.bull_pct || '—' }}% market return days</span>
            <span>Bear threshold: bottom {{ result.thresholds?.bear_pct || '—' }}% market return days</span>
            <span class="mono">Total dates: {{ result.n_total_dates || '—' }}</span>
          </div>

          <!-- Chart -->
          <div class="card chart-card">
            <div id="regime-chart" style="height: 300px;"></div>
          </div>

          <!-- Regime Cards -->
          <div class="regime-cards">
            <div v-for="reg in regimeLabels" :key="reg.key" class="regime-card" :class="'regime-' + reg.key">
              <div class="regime-header">
                <span class="regime-icon">{{ reg.icon }}</span>
                <span class="regime-title">{{ reg.label }}</span>
              </div>
              <div class="regime-desc">{{ reg.desc }}</div>
              <div class="regime-metrics">
                <div class="regime-metric">
                  <span class="metric-label">N Days</span>
                  <span class="metric-value mono">{{ result[reg.key]?.n_days || '—' }}</span>
                </div>
                <div class="regime-metric">
                  <span class="metric-label">IC Mean</span>
                  <span class="metric-value mono" :class="icClass(result[reg.key]?.ic_mean || 0)">{{ fmtPct(result[reg.key]?.ic_mean) }}</span>
                </div>
                <div class="regime-metric">
                  <span class="metric-label">IC Std</span>
                  <span class="metric-value mono">{{ fmtPct(result[reg.key]?.ic_std) }}</span>
                </div>
                <div class="regime-metric">
                  <span class="metric-label">IC IR</span>
                  <span class="metric-value mono" :class="icClass(result[reg.key]?.ic_ir || 0)">{{ fmtNum(result[reg.key]?.ic_ir) }}</span>
                </div>
                <div class="regime-metric">
                  <span class="metric-label">Positive</span>
                  <span class="metric-value mono">{{ fmtPct(result[reg.key]?.ic_positive_ratio) }}</span>
                </div>
              </div>
            </div>
          </div>

          <!-- Regime Sensitivity -->
          <div class="card">
            <div class="card-title">Regime Sensitivity Analysis</div>
            <div class="sensitivity-summary">
              <p>
                <strong>{{ factorName }}</strong> shows
                <span :class="regimeVerdict(result)">
                  {{ regimeVerdictText(result) }}
                </span>
                behavior across market regimes.
              </p>
              <p class="detail">
                Bull IC: {{ fmtPct(result.bull?.ic_mean) }} vs Bear IC: {{ fmtPct(result.bear?.ic_mean) }}
                — spread: {{ fmtPct((result.bull?.ic_mean || 0) - (result.bear?.ic_mean || 0)) }}
              </p>
            </div>
          </div>
        </template>

        <template v-if="!loading && !result">
          <div class="placeholder">
            <p>Select a factor to analyze its performance across market regimes.</p>
            <p style="margin-top:8px">Factors that perform consistently across bull/bear markets are more robust than those with regime-dependent predictive power.</p>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<script lang="ts">
function regimeVerdict(r: any) {
  if (!r?.bull || !r?.bear) return 'neutral'
  const bull = r.bull.ic_mean || 0
  const bear = r.bear.ic_mean || 0
  const spread = Math.abs(bull - bear)
  if (spread < 0.01) return 'stable'
  return bull > bear ? 'bull-favored' : 'bear-favored'
}
function regimeVerdictText(r: any) {
  const v = regimeVerdict(r)
  if (v === 'stable') return 'consistent'
  if (v === 'bull-favored') return 'bull-market favored'
  if (v === 'bear-favored') return 'bear-market favored'
  return 'insufficient data'
}
</script>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }

.layout { display: grid; grid-template-columns: 300px 1fr; gap: 16px; align-items: start; }
.left-panel { display: flex; flex-direction: column; gap: 12px; position: sticky; top: 16px; }
.right-panel { display: flex; flex-direction: column; gap: 12px; min-width: 0; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-title { font-size: 13px; font-weight: 600; }

.input-full { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.input-sm { width: 80px; padding: 4px 6px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 11px; }
.param-label { display: flex; justify-content: space-between; align-items: center; font-size: 11px; color: var(--text2); margin-bottom: 6px; }

.factor-list { max-height: 280px; overflow-y: auto; }
.factor-item { display: flex; justify-content: space-between; padding: 5px 10px; font-size: 12px; border-radius: 4px; cursor: pointer; }
.factor-item:hover { background: var(--hover); }
.factor-item.selected { background: var(--selected-bg); border-left: 3px solid var(--primary); }
.factor-name { font-weight: 500; }
.factor-ic { font-size: 11px; color: var(--text2); }

.threshold-info { display: flex; gap: 16px; padding: 8px 14px; background: var(--card); border: 1px solid var(--border); border-radius: 6px; font-size: 11px; color: var(--text2); }
.threshold-info span { display: flex; align-items: center; gap: 4px; }

.chart-card { padding: 0; }
#regime-chart { padding: 10px; }

.regime-cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
.regime-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.regime-header { display: flex; align-items: center; gap: 6px; margin-bottom: 4px; }
.regime-icon { font-size: 16px; }
.regime-title { font-size: 13px; font-weight: 600; }
.regime-desc { font-size: 10px; color: var(--text2); margin-bottom: 10px; }
.regime-metrics { display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; }
.regime-metric { text-align: center; padding: 6px; background: var(--bg); border-radius: 4px; }
.metric-label { font-size: 9px; color: var(--text2); text-transform: uppercase; display: block; }
.metric-value { font-size: 13px; font-weight: 600; display: block; margin-top: 2px; }

.sensitivity-summary { padding: 12px 16px; background: var(--bg); border-radius: 6px; font-size: 13px; }
.sensitivity-summary p { margin: 4px 0; }
.sensitivity-summary .detail { font-size: 12px; color: var(--text2); }

.positive { color: #059669; }
.negative { color: #dc2626; }
.mono { font-family: var(--mono); }

.error-banner { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; }
.placeholder { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.loading-state { text-align: center; padding: 60px; color: var(--text2); }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
</style>
