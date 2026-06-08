<script setup lang="ts">
/**
 * Research Workbench — multi-factor analysis workspace.
 * Factors selected from Screening page via URL query params.
 * Provides: Fama-MacBeth, Attribution, Correlation Matrix, Weight Optimization.
 */
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { factorsApi, advancedAnalysisApi } from '@/services/factors'
import * as echarts from 'echarts'

const route = useRoute()
const router = useRouter()

const activeTab = ref('fama-macbeth')
const analysisLoading = ref(false)
const analysisError = ref('')
const stockPool = ref('')
const pools = ref<any[]>([])
const selectedFactors = ref<Set<string>>(new Set())
const analysisResult = ref<any>(null)

const tabs = [
  { key: 'fama-macbeth', label: 'Fama-MacBeth', icon: '📐' },
  { key: 'attribution', label: 'Attribution', icon: '🎯' },
  { key: 'correlation', label: 'Correlation Matrix', icon: '🔗' },
  { key: 'optimizer', label: 'Weight Optimizer', icon: '⚖️' },
]

// ── Fama-MacBeth ──
const famaData = ref<any>(null)

async function loadFamaMacBeth() {
  const factors = Array.from(selectedFactors.value)
  if (factors.length < 2) { analysisError.value = 'Select at least 2 factors'; return }
  analysisLoading.value = true; analysisError.value = ''; famaData.value = null
  try {
    const resp = await advancedAnalysisApi.famaMacbeth({
      factors, stock_pool: stockPool.value || undefined,
      start_date: '', end_date: '', winsorize_pct: 1.0,
    }) as any
    famaData.value = resp
    await nextTick()
    renderFamaMacBethChart()
  } catch (e: any) {
    analysisError.value = e?.response?.data?.detail || 'Fama-MacBeth failed'
  } finally { analysisLoading.value = false }
}

let famaChart: echarts.ECharts | null = null

function renderFamaMacBethChart() {
  const el = document.getElementById('fama-macbeth-chart')
  if (!el || !famaData.value) return
  famaChart?.dispose()
  famaChart = echarts.init(el)
  const r = famaData.value
  const names = r.factor_names || []
  const coeffs = names.map((n: string) => r.mean_coefficients?.[n] ?? 0)
  const tstats = names.map((n: string) => r.t_statistics?.[n] ?? 0)
  const colors = tstats.map((t: number) => Math.abs(t) > 1.96 ? '#059669' : '#f59e0b')

  famaChart.setOption({
    title: { text: `Fama-MacBeth Regression (n=${r.n_periods} periods)`, textStyle: { fontSize: 13, color: '#94a3b8' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => {
      const i = arr[0]?.dataIndex
      return `<b>${names[i]}</b><br/>Coeff: ${coeffs[i]?.toFixed(6)}<br/>t-stat: ${tstats[i]?.toFixed(2)}<br/>${Math.abs(tstats[i]) > 1.96 ? '✅ Significant' : '⚠️ Not significant'}`
    }},
    grid: { top: 40, right: 16, bottom: 60, left: 60 },
    xAxis: { type: 'category', data: names, axisLabel: { fontSize: 10, rotate: 30, color: '#94a3b8' } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#1e293b' } }, axisLabel: { color: '#94a3b8' } },
    series: [
      { name: 'Coefficient', type: 'bar', data: coeffs, itemStyle: { color: (p: any) => colors[p.dataIndex] }, barMaxWidth: 40 },
      { name: 't-stat', type: 'line', data: tstats, itemStyle: { color: '#3b82f6' }, lineStyle: { width: 2, type: 'dashed' }, symbolSize: 6 },
    ],
    graphic: [{
      type: 'line', shape: { x1: 60, y1: 0, x2: el.clientWidth, y2: 0 },
      style: { stroke: '#dc2626', lineWidth: 1, lineDash: [4, 4] },
    }],
  })
}

// ── Attribution ──
const attributionData = ref<any>(null)

async function loadAttribution() {
  const factors = Array.from(selectedFactors.value)
  if (factors.length < 2) { analysisError.value = 'Select at least 2 factors'; return }
  analysisLoading.value = true; analysisError.value = ''; attributionData.value = null
  try {
    const resp = await advancedAnalysisApi.attribution({
      factors, stock_pool: stockPool.value || undefined,
      start_date: '', end_date: '',
    }) as any
    attributionData.value = resp
    await nextTick()
    renderAttributionChart()
  } catch (e: any) {
    analysisError.value = e?.response?.data?.detail || 'Attribution failed'
  } finally { analysisLoading.value = false }
}

let attrChart: echarts.ECharts | null = null

function renderAttributionChart() {
  const el = document.getElementById('attribution-chart')
  if (!el || !attributionData.value) return
  attrChart?.dispose()
  attrChart = echarts.init(el)
  const r = attributionData.value
  const contribs = r.contributions || []
  const names = contribs.map((c: any) => c.factor)
  const values = contribs.map((c: any) => +c.contribution.toFixed(6))

  attrChart.setOption({
    title: { text: `Factor Attribution — Total Return: ${(r.total_return * 100).toFixed(2)}%`, textStyle: { fontSize: 13, color: '#94a3b8' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => {
      const i = arr[0]?.dataIndex
      return `<b>${names[i]}</b><br/>Contribution: ${(values[i] * 100).toFixed(3)}%<br/>Beta: ${contribs[i]?.beta?.toFixed(4)}`
    }},
    grid: { top: 40, right: 16, bottom: 60, left: 80 },
    xAxis: { type: 'value', axisLabel: { formatter: (v: number) => (v * 100).toFixed(1) + '%', color: '#94a3b8' }, splitLine: { lineStyle: { color: '#1e293b' } } },
    yAxis: { type: 'category', data: names, axisLabel: { color: '#94a3b8' } },
    series: [{
      type: 'bar', data: values,
      itemStyle: { color: (p: any) => p.value > 0 ? '#059669' : '#dc2626' },
      barMaxWidth: 30,
    }],
  })
}

// ── Correlation Matrix ──
const corrData = ref<any>(null)

async function loadCorrelation() {
  const factors = Array.from(selectedFactors.value)
  if (factors.length < 2) { analysisError.value = 'Select at least 2 factors'; return }
  analysisLoading.value = true; analysisError.value = ''; corrData.value = null
  try {
    const resp = await factorsApi.correlationMatrix({ factors, stock_pool: stockPool.value || undefined }) as any
    corrData.value = resp
    await nextTick()
    renderCorrelationMatrix()
  } catch (e: any) {
    analysisError.value = e?.response?.data?.detail || 'Correlation failed'
  } finally { analysisLoading.value = false }
}

let corrChart: echarts.ECharts | null = null

function renderCorrelationMatrix() {
  const el = document.getElementById('correlation-chart')
  if (!el || !corrData.value) return
  corrChart?.dispose()
  corrChart = echarts.init(el)
  const matrix = corrData.value.matrix || []
  const names = corrData.value.factor_names || []
  const n = names.length
  const data: [number, number, number][] = []
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      data.push([j, i, matrix[i]?.[j] ?? 0])
    }
  }

  corrChart.setOption({
    title: { text: `Factor Correlation Matrix (${n}×${n})`, textStyle: { fontSize: 13, color: '#94a3b8' } },
    tooltip: { formatter: (p: any) => `${names[p.data[1]]} ↔ ${names[p.data[0]]}<br/>Corr: ${p.data[2].toFixed(3)}` },
    grid: { top: 40, right: 40, bottom: 60, left: 100 },
    xAxis: { type: 'category', data: names, axisLabel: { fontSize: 10, rotate: 30, color: '#94a3b8' } },
    yAxis: { type: 'category', data: names, axisLabel: { color: '#94a3b8' } },
    visualMap: { min: -1, max: 1, calculable: true, orient: 'horizontal', left: 'center', bottom: 10,
      inRange: { color: ['#dc2626', '#1e293b', '#059669'] }, textStyle: { color: '#94a3b8' } },
    series: [{
      type: 'heatmap', data,
      label: { show: true, fontSize: 10, formatter: (p: any) => p.data[2].toFixed(2) },
      itemStyle: { borderColor: '#0f172a', borderWidth: 2 },
    }],
  })
}

// ── Weight Optimizer ──
const optResult = ref<any>(null)
const optMethod = ref('mvo')

async function runOptimizer() {
  const factors = Array.from(selectedFactors.value)
  if (factors.length < 2) { analysisError.value = 'Select at least 2 factors'; return }
  analysisLoading.value = true; analysisError.value = ''; optResult.value = null
  try {
    const resp = await advancedAnalysisApi.optimizeWeights({
      factors, stock_pool: stockPool.value || undefined,
      method: optMethod.value, risk_aversion: 3.0, max_weight: 0.5,
    }) as any
    optResult.value = resp
    await nextTick()
    renderOptimizerChart()
  } catch (e: any) {
    analysisError.value = e?.response?.data?.detail || 'Optimization failed'
  } finally { analysisLoading.value = false }
}

let optChart: echarts.ECharts | null = null

function renderOptimizerChart() {
  const el = document.getElementById('optimizer-chart')
  if (!el || !optResult.value) return
  optChart?.dispose()
  optChart = echarts.init(el)
  const weights = optResult.value.weights || {}
  const names = Object.keys(weights)
  const values = names.map(n => +(weights[n] * 100).toFixed(1))

  optChart.setOption({
    title: { text: `Optimal Weights (${optMethod.value.toUpperCase()}) — Sharpe: ${optResult.value.portfolio_metrics?.sharpe_ratio?.toFixed(2) ?? '—'}`, textStyle: { fontSize: 13, color: '#94a3b8' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => `<b>${arr[0]?.name}</b><br/>Weight: ${arr[0]?.value}%` },
    grid: { top: 40, right: 16, bottom: 60, left: 60 },
    xAxis: { type: 'category', data: names, axisLabel: { fontSize: 10, rotate: 30, color: '#94a3b8' } },
    yAxis: { type: 'value', axisLabel: { formatter: (v: number) => v + '%', color: '#94a3b8' }, splitLine: { lineStyle: { color: '#1e293b' } } },
    series: [{ type: 'bar', data: values, itemStyle: { color: '#3b82f6' }, barMaxWidth: 40 }],
  })
}

// ── Factor Picker ──
const showPicker = ref(false)
const pickerSearch = ref('')
const pickerFactors = ref<any[]>([])
const pickerLoading = ref(false)

const pickerFiltered = computed(() => {
  if (!pickerSearch.value) return pickerFactors.value.slice(0, 100)
  const q = pickerSearch.value.toLowerCase()
  return pickerFactors.value.filter(f => f.factor_name.toLowerCase().includes(q) || f.category.toLowerCase().includes(q)).slice(0, 100)
})

async function openPicker() {
  showPicker.value = true; pickerSearch.value = ''; pickerLoading.value = true
  try {
    const resp = await factorsApi.listFactorsWithIC(stockPool.value || undefined) as any
    pickerFactors.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch { /* ignored */ }
  finally { pickerLoading.value = false }
}

function togglePickerFactor(name: string) {
  const s = selectedFactors.value
  if (s.has(name)) s.delete(name); else s.add(name)
  selectedFactors.value = new Set(s)
  router.replace({ query: { factors: [...s].join(',') } })
}

function removeFactor(name: string) { togglePickerFactor(name) }

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch { /* ignored */ }
}

onMounted(() => {
  const param = route.query.factors as string
  if (param) param.split(',').map(s => s.trim()).filter(Boolean).forEach(n => selectedFactors.value.add(n))
  loadPools()
})

onUnmounted(() => {
  famaChart?.dispose(); attrChart?.dispose(); corrChart?.dispose(); optChart?.dispose()
})

function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
</script>

<template>
  <div class="research-workbench">
    <!-- Header -->
    <div class="wb-header">
      <h2 class="wb-title">🔬 Multi-Factor Workbench</h2>
      <div class="wb-tags">
        <span v-for="name in Array.from(selectedFactors)" :key="name" class="wb-tag">
          {{ name }}
          <span class="wb-tag-remove" @click="removeFactor(name)">×</span>
        </span>
        <button class="wb-tag-add" @click="openPicker()">+ Add</button>
      </div>
      <div class="wb-controls">
        <select v-model="stockPool" class="wb-select">
          <option value="">All Stocks</option>
          <option v-for="p in pools" :key="p.name" :value="p.name">{{ p.name }}</option>
        </select>
        <button class="wb-btn-sm" @click="router.push('/factor-screening')">← Screening</button>
      </div>
    </div>

    <!-- Factor Picker Modal -->
    <div v-if="showPicker" class="picker-overlay" @click.self="showPicker = false">
      <div class="picker-modal">
        <div class="picker-header"><h3>Add Factors</h3><button class="picker-close" @click="showPicker = false">✕</button></div>
        <input v-model="pickerSearch" placeholder="Search factors..." class="picker-search" />
        <div class="picker-list">
          <div v-for="f in pickerFiltered" :key="f.factor_name" class="picker-item" :class="{ selected: selectedFactors.has(f.factor_name) }" @click="togglePickerFactor(f.factor_name)">
            <input type="checkbox" :checked="selectedFactors.has(f.factor_name)" />
            <span class="picker-name">{{ f.factor_name }}</span>
            <span class="picker-ic">{{ f.ic_mean != null ? (f.ic_mean * 100).toFixed(2) + '%' : '—' }}</span>
          </div>
          <div v-if="pickerLoading" class="picker-empty">Loading...</div>
          <div v-if="!pickerLoading && pickerFiltered.length === 0" class="picker-empty">No factors found</div>
        </div>
        <div class="picker-footer"><span>{{ selectedFactors.size }} selected</span></div>
      </div>
    </div>

    <!-- Tabs -->
    <div class="wb-tabs">
      <button v-for="tab in tabs" :key="tab.key" class="wb-tab" :class="{ active: activeTab === tab.key }" @click="activeTab = tab.key">
        {{ tab.icon }} {{ tab.label }}
      </button>
    </div>

    <!-- Error Banner -->
    <div v-if="analysisError" class="wb-error">{{ analysisError }}</div>

    <!-- Content -->
    <div class="wb-content">
      <!-- Fama-MacBeth -->
      <div v-if="activeTab === 'fama-macbeth'" class="wb-panel">
        <div class="wb-panel-header">
          <span class="wb-panel-title">Fama-MacBeth Two-Pass Regression</span>
          <button class="wb-btn" :disabled="analysisLoading || selectedFactors.size < 2" @click="loadFamaMacBeth()">
            {{ analysisLoading ? 'Running...' : famaData ? '↻ Re-run' : '▶ Run Regression' }}
          </button>
        </div>
        <div class="wb-chart-wrap" v-if="famaData">
          <div id="fama-macbeth-chart" class="wb-chart"></div>
          <div class="wb-table-wrap">
            <table class="wb-table">
              <thead><tr><th>Factor</th><th>Mean Coeff</th><th>SE</th><th>t-stat</th><th>p-value</th><th>Significant</th></tr></thead>
              <tbody>
                <tr v-for="n in famaData.factor_names" :key="n">
                  <td class="mono">{{ n }}</td>
                  <td class="mono">{{ (famaData.mean_coefficients?.[n] ?? 0).toFixed(6) }}</td>
                  <td class="mono">{{ (famaData.se_coefficients?.[n] ?? 0).toFixed(6) }}</td>
                  <td class="mono" :style="{ color: Math.abs(famaData.t_statistics?.[n] ?? 0) > 1.96 ? '#059669' : '#f59e0b' }">{{ (famaData.t_statistics?.[n] ?? 0).toFixed(2) }}</td>
                  <td class="mono">{{ (famaData.p_values?.[n] ?? 1).toFixed(4) }}</td>
                  <td>{{ famaData.significant?.[n] ? '✅ Yes' : '❌ No' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
        <div v-else class="wb-placeholder">Select 2+ factors, then click "Run Regression"</div>
      </div>

      <!-- Attribution -->
      <div v-if="activeTab === 'attribution'" class="wb-panel">
        <div class="wb-panel-header">
          <span class="wb-panel-title">Factor Attribution (Time-Series Regression)</span>
          <button class="wb-btn" :disabled="analysisLoading || selectedFactors.size < 2" @click="loadAttribution()">
            {{ analysisLoading ? 'Running...' : attributionData ? '↻ Re-run' : '▶ Run Attribution' }}
          </button>
        </div>
        <div class="wb-chart-wrap" v-if="attributionData">
          <div id="attribution-chart" class="wb-chart"></div>
          <div class="wb-table-wrap">
            <table class="wb-table">
              <thead><tr><th>Factor</th><th>Contribution</th><th>Beta</th><th>% of Total</th></tr></thead>
              <tbody>
                <tr v-for="c in attributionData.contributions" :key="c.factor">
                  <td class="mono">{{ c.factor }}</td>
                  <td class="mono" :style="{ color: c.contribution > 0 ? '#059669' : '#dc2626' }">{{ (c.contribution * 100).toFixed(3) }}%</td>
                  <td class="mono">{{ c.beta?.toFixed(4) }}</td>
                  <td class="mono">{{ c.pct_of_total?.toFixed(1) }}%</td>
                </tr>
              </tbody>
            </table>
            <div class="wb-table-summary">
              Total Return: {{ (attributionData.total_return * 100).toFixed(2) }}% | Alpha: {{ (attributionData.alpha * 100).toFixed(2) }}% | R²: {{ attributionData.r_squared?.toFixed(4) }}
            </div>
          </div>
        </div>
        <div v-else class="wb-placeholder">Select 2+ factors, then click "Run Attribution"</div>
      </div>

      <!-- Correlation Matrix -->
      <div v-if="activeTab === 'correlation'" class="wb-panel">
        <div class="wb-panel-header">
          <span class="wb-panel-title">Factor Correlation Matrix (Spearman)</span>
          <button class="wb-btn" :disabled="analysisLoading || selectedFactors.size < 2" @click="loadCorrelation()">
            {{ analysisLoading ? 'Loading...' : corrData ? '↻ Refresh' : '▶ Load Matrix' }}
          </button>
        </div>
        <div class="wb-chart-wrap" v-if="corrData">
          <div id="correlation-chart" class="wb-chart"></div>
        </div>
        <div v-else class="wb-placeholder">Select 2+ factors, then click "Load Matrix"</div>
      </div>

      <!-- Weight Optimizer -->
      <div v-if="activeTab === 'optimizer'" class="wb-panel">
        <div class="wb-panel-header">
          <span class="wb-panel-title">Portfolio Weight Optimization</span>
          <div class="wb-opt-controls">
            <select v-model="optMethod" class="wb-select-sm">
              <option value="mvo">MVO (Markowitz)</option>
              <option value="risk_parity">Risk Parity</option>
              <option value="ic_weight">IC-Weighted</option>
              <option value="ir_weight">IR-Weighted</option>
              <option value="equal_weight">Equal Weight</option>
            </select>
            <button class="wb-btn" :disabled="analysisLoading || selectedFactors.size < 2" @click="runOptimizer()">
              {{ analysisLoading ? 'Optimizing...' : optResult ? '↻ Re-run' : '▶ Optimize' }}
            </button>
          </div>
        </div>
        <div class="wb-chart-wrap" v-if="optResult">
          <div id="optimizer-chart" class="wb-chart"></div>
          <div class="wb-table-wrap">
            <table class="wb-table">
              <thead><tr><th>Factor</th><th>Weight</th><th>Mean Ret</th><th>Volatility</th><th>Sharpe</th><th>Max DD</th></tr></thead>
              <tbody>
                <tr v-for="(w, n) in optResult.weights" :key="n">
                  <td class="mono">{{ n }}</td>
                  <td class="mono" style="color: #3b82f6; font-weight: 600">{{ (w * 100).toFixed(1) }}%</td>
                  <td class="mono">{{ optResult.factor_stats?.[n]?.mean_return?.toFixed(6) ?? '—' }}</td>
                  <td class="mono">{{ optResult.factor_stats?.[n]?.volatility?.toFixed(4) ?? '—' }}</td>
                  <td class="mono">{{ optResult.factor_stats?.[n]?.sharpe?.toFixed(3) ?? '—' }}</td>
                  <td class="mono">{{ ((optResult.factor_stats?.[n]?.max_drawdown ?? 0) * 100).toFixed(2) }}%</td>
                </tr>
              </tbody>
            </table>
            <div class="wb-table-summary">
              Portfolio — Total Return: {{ (optResult.portfolio_metrics?.total_return * 100).toFixed(2) }}% | Annual: {{ (optResult.portfolio_metrics?.annual_return * 100).toFixed(2) }}% | Vol: {{ (optResult.portfolio_metrics?.annual_volatility * 100).toFixed(2) }}% | Sharpe: {{ optResult.portfolio_metrics?.sharpe_ratio?.toFixed(2) }}
            </div>
          </div>
        </div>
        <div v-else class="wb-placeholder">Select 2+ factors, choose method, then click "Optimize"</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.research-workbench { display: flex; flex-direction: column; height: 100vh; background: #0f172a; color: #e2e8f0; }

/* Header */
.wb-header { display: flex; align-items: center; padding: 8px 16px; background: #1e293b; border-bottom: 1px solid #334155; gap: 12px; }
.wb-title { font-size: 16px; font-weight: 600; margin: 0; white-space: nowrap; }

/* Tags */
.wb-tags { display: flex; align-items: center; gap: 6px; flex: 1; overflow-x: auto; }
.wb-tag { display: inline-flex; align-items: center; gap: 4px; padding: 3px 8px; background: #1e3a5f; border: 1px solid #3b82f6; border-radius: 4px; font-size: 11px; font-family: monospace; white-space: nowrap; }
.wb-tag-remove { cursor: pointer; color: #94a3b8; font-size: 13px; line-height: 1; }
.wb-tag-remove:hover { color: #f87171; }
.wb-tag-add { background: none; border: 1px dashed #475569; border-radius: 4px; padding: 3px 8px; color: #94a3b8; font-size: 11px; cursor: pointer; }
.wb-tag-add:hover { border-color: #3b82f6; color: #3b82f6; }

/* Controls */
.wb-controls { display: flex; align-items: center; gap: 8px; margin-left: auto; }
.wb-select { background: #334155; border: 1px solid #475569; border-radius: 4px; padding: 4px 8px; color: #e2e8f0; font-size: 12px; }
.wb-btn-sm { background: #334155; border: 1px solid #475569; border-radius: 4px; padding: 4px 10px; color: #e2e8f0; font-size: 12px; cursor: pointer; }
.wb-btn-sm:hover { background: #475569; }

/* Picker Modal */
.picker-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.6); display: flex; align-items: center; justify-content: center; z-index: 300; }
.picker-modal { background: #1e293b; border: 1px solid #334155; border-radius: 8px; width: 500px; max-height: 70vh; display: flex; flex-direction: column; }
.picker-header { display: flex; justify-content: space-between; align-items: center; padding: 12px 16px; border-bottom: 1px solid #334155; }
.picker-header h3 { margin: 0; font-size: 14px; }
.picker-close { background: none; border: none; color: #94a3b8; cursor: pointer; font-size: 16px; }
.picker-search { width: calc(100% - 32px); margin: 8px 16px; background: #334155; border: 1px solid #475569; border-radius: 4px; padding: 6px 10px; color: #e2e8f0; font-size: 13px; }
.picker-list { flex: 1; overflow-y: auto; max-height: 40vh; padding: 4px 0; }
.picker-item { display: flex; align-items: center; gap: 8px; padding: 6px 16px; cursor: pointer; }
.picker-item:hover { background: #334155; }
.picker-item.selected { background: #1e3a5f; }
.picker-name { flex: 1; font-size: 12px; font-family: monospace; }
.picker-ic { font-size: 11px; color: #94a3b8; min-width: 50px; text-align: right; }
.picker-empty { text-align: center; padding: 20px; color: #64748b; font-size: 12px; }
.picker-footer { display: flex; justify-content: space-between; align-items: center; padding: 8px 16px; border-top: 1px solid #334155; font-size: 12px; color: #94a3b8; }

/* Tabs */
.wb-tabs { display: flex; gap: 2px; padding: 8px 16px 0; background: #0f172a; overflow-x: auto; }
.wb-tab { background: #1e293b; border: 1px solid #334155; border-bottom: none; border-radius: 6px 6px 0 0; padding: 6px 12px; color: #94a3b8; font-size: 11px; cursor: pointer; white-space: nowrap; }
.wb-tab.active { background: #1e293b; border-color: #3b82f6; color: #e2e8f0; }
.wb-tab:hover:not(.active) { background: #334155; }

/* Error */
.wb-error { padding: 8px 16px; background: #7f1d1d; color: #fca5a5; font-size: 12px; }

/* Content */
.wb-content { flex: 1; overflow: hidden; display: flex; flex-direction: column; }
.wb-panel { flex: 1; display: flex; flex-direction: column; overflow: hidden; }
.wb-panel-header { display: flex; align-items: center; justify-content: space-between; padding: 8px 16px; background: #1e293b; border-bottom: 1px solid #334155; }
.wb-panel-title { font-size: 13px; font-weight: 600; color: #e2e8f0; }

/* Button */
.wb-btn { background: #3b82f6; border: none; border-radius: 4px; padding: 6px 14px; color: white; font-size: 12px; cursor: pointer; font-weight: 600; }
.wb-btn:hover:not(:disabled) { background: #2563eb; }
.wb-btn:disabled { opacity: 0.5; cursor: not-allowed; }

/* Chart */
.wb-chart-wrap { flex: 1; display: flex; flex-direction: column; overflow: hidden; }
.wb-chart { width: 100%; height: 50%; min-height: 250px; }
.wb-table-wrap { flex: 1; overflow: auto; padding: 8px 16px; }
.wb-table { width: 100%; border-collapse: collapse; font-size: 11px; }
.wb-table th { text-align: left; padding: 6px 8px; color: #94a3b8; font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid #334155; }
.wb-table td { padding: 5px 8px; border-bottom: 1px solid #1e293b; }
.wb-table .mono { font-family: monospace; font-size: 10px; }
.wb-table-summary { margin-top: 8px; padding: 6px 10px; background: #1e293b; border-radius: 4px; font-size: 11px; color: #94a3b8; }

/* Optimizer controls */
.wb-opt-controls { display: flex; align-items: center; gap: 8px; }
.wb-select-sm { background: #334155; border: 1px solid #475569; border-radius: 4px; padding: 4px 8px; color: #e2e8f0; font-size: 11px; }

/* Placeholder */
.wb-placeholder { flex: 1; display: flex; align-items: center; justify-content: center; color: #64748b; font-size: 14px; }
</style>
