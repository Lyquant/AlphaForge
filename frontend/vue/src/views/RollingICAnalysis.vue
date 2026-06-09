<script setup lang="ts">
/**
 * Rolling IC Analysis — visualize factor IC decay over rolling windows.
 * Shows IC mean, IC IR, IC positive ratio across configurable windows.
 */
import { ref, computed, onMounted, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { advancedAnalysisApi, factorsApi } from '@/services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const router = useRouter()

const factorName = ref('')
const stockPool = ref('')
const window = ref(60)
const step = ref(20)
const startDate = ref('')
const endDate = ref('')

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

async function runRollingIC() {
  if (!factorName.value) { error.value = 'Select a factor'; return }
  loading.value = true; error.value = ''; result.value = null
  try {
    result.value = await advancedAnalysisApi.rollingIC(factorName.value, {
      stock_pool: stockPool.value || undefined,
      window: window.value,
      step: step.value,
      start_date: startDate.value || undefined,
      end_date: endDate.value || undefined,
    }) as any
    await nextTick()
    setTimeout(renderChart, 100)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Rolling IC analysis failed'
  } finally { loading.value = false }
}

function renderChart() {
  const el = document.getElementById('rolling-ic-chart')
  if (!el || !result.value?.windows?.length) return
  chart?.dispose()
  chart = echarts.init(el)

  const windows = result.value.windows
  const labels = windows.map((w: any) => w.start_date.slice(5, 10))
  const icMean = windows.map((w: any) => w.ic_mean)
  const icIR = windows.map((w: any) => w.ic_ir)
  const icPositive = windows.map((w: any) => w.ic_positive_ratio)

  chart.setOption({
    title: { text: `Rolling IC — ${factorName.value} (window=${window.value}, step=${step.value})`, left: 'center', textStyle: { fontSize: 13 } },
    tooltip: { trigger: 'axis' },
    legend: { data: ['IC Mean', 'IC IR', 'IC Positive Ratio'], bottom: 0, textStyle: { fontSize: 10 } },
    grid: { top: 30, right: 20, bottom: 40, left: 60 },
    xAxis: { type: 'category', data: labels, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: [
      { type: 'value', name: 'IC / IC IR', position: 'left', splitLine: { lineStyle: { type: 'dashed' } }, axisLabel: { fontSize: 9 } },
      { type: 'value', name: 'Ratio', min: 0, max: 1, position: 'right', axisLabel: { fontSize: 9, formatter: (v: number) => (v * 100).toFixed(0) + '%' } },
    ],
    series: [
      { name: 'IC Mean', type: 'line', data: icMean, smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#3b82f6' }, areaStyle: { color: 'rgba(59,130,246,0.1)' } },
      { name: 'IC IR', type: 'line', data: icIR, smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#f59e0b' }, yAxisIndex: 0 },
      { name: 'IC Positive Ratio', type: 'line', data: icPositive, smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#059669' }, yAxisIndex: 1 },
    ],
  })
}

function handleResize() { chart?.resize() }
function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function fmtNum(v: number | null, d = 2) { return v != null ? v.toFixed(d) : '—' }
function trendIcon(t: string) {
  if (t === 'improving') return '📈 Improving'
  if (t === 'declining') return '📉 Declining'
  if (t === 'stable') return '➡️ Stable'
  return '⚠️ Insufficient Data'
}

onMounted(async () => { await loadFactors(); window.addEventListener('resize', handleResize) })
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Rolling IC Analysis</h2>
        <span class="stats">Track factor IC stability over rolling windows</span>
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
          <div class="card-header"><span class="card-title">Parameters</span></div>
          <label class="param-label">Window
            <input v-model.number="window" type="number" min="20" max="250" class="input-sm" />
          </label>
          <label class="param-label">Step
            <input v-model.number="step" type="number" min="5" max="100" class="input-sm" />
          </label>
        </div>

        <button class="btn btn-primary" :disabled="loading || !factorName" @click="runRollingIC">
          {{ loading ? 'Computing...' : 'Run Rolling IC' }}
        </button>
      </div>

      <!-- Right: Results -->
      <div class="right-panel">
        <div v-if="error" class="error-banner">{{ error }}</div>
        <div v-if="loading" class="loading-state"><div class="spinner"></div><p>Computing rolling IC...</p></div>

        <template v-if="result && !loading">
          <!-- Trend Banner -->
          <div class="trend-banner" :class="'trend-' + result.trend">
            <span class="trend-icon">{{ trendIcon(result.trend) }}</span>
            <span class="trend-info">{{ result.n_windows }} windows computed</span>
          </div>

          <!-- Chart -->
          <div class="card chart-card">
            <div id="rolling-ic-chart" style="height: 320px;"></div>
          </div>

          <!-- Windows Table -->
          <div class="card">
            <div class="card-header"><span class="card-title">Window Details ({{ result.windows.length }})</span></div>
            <div class="window-table-wrap">
              <table class="af">
                <thead>
                  <tr>
                    <th>Start</th><th>End</th><th>IC Mean</th><th>IC Std</th><th>IC IR</th><th>IC Positive</th><th>N Dates</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="w in result.windows" :key="w.start_date">
                    <td class="mono">{{ w.start_date.slice(5, 10) }}</td>
                    <td class="mono">{{ w.end_date.slice(5, 10) }}</td>
                    <td class="mono" :class="w.ic_mean > 0.03 ? 'positive' : w.ic_mean < -0.03 ? 'negative' : ''">{{ w.ic_mean.toFixed(4) }}</td>
                    <td class="mono">{{ w.ic_std.toFixed(4) }}</td>
                    <td class="mono" :class="w.ic_ir > 0.3 ? 'positive' : w.ic_ir < -0.3 ? 'negative' : ''">{{ w.ic_ir.toFixed(3) }}</td>
                    <td class="mono">{{ (w.ic_positive_ratio * 100).toFixed(1) }}%</td>
                    <td class="mono">{{ w.n_dates }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </template>

        <template v-if="!loading && !result">
          <div class="placeholder">
            <p>Select a factor and configure window/step parameters.</p>
            <p style="margin-top:8px">Rolling IC tracks how factor predictive power changes over time, helping detect decay or regime shifts.</p>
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

.trend-banner { display: flex; align-items: center; gap: 8px; padding: 8px 14px; border-radius: 6px; font-size: 13px; }
.trend-stable { background: rgba(59,130,246,0.1); border: 1px solid rgba(59,130,246,0.2); }
.trend-improving { background: rgba(5,150,105,0.1); border: 1px solid rgba(5,150,105,0.2); }
.trend-declining { background: rgba(220,38,38,0.1); border: 1px solid rgba(220,38,38,0.2); }
.trend-insufficient_data { background: rgba(107,114,128,0.1); border: 1px solid rgba(107,114,128,0.2); }
.trend-info { font-size: 11px; color: var(--text2); }

.chart-card { padding: 0; }
#rolling-ic-chart { padding: 10px; }

.window-table-wrap { overflow-x: auto; max-height: 400px; overflow-y: auto; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); position: sticky; top: 0; background: var(--card); }
.af td { padding: 5px 8px; border-bottom: 1px solid var(--border); }
.mono { font-family: var(--mono); }

.positive { color: #059669; }
.negative { color: #dc2626; }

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
