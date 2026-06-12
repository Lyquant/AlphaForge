<script setup lang="ts">
import { ref, watch, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { factorsApi, notesApi, industryIcApi, factorExposureApi } from '@/services/factors'
import * as echarts from 'echarts'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const route = useRoute()
const router = useRouter()

const factorName = ref('')
const libId = ref('')
const libName = ref('')
const loading = ref(false)
const analyzing = ref(false)
const error = ref('')
const showFormula = ref(false)
const neutralization = ref<'none' | 'market_cap' | 'industry'>('none')

// ── Time Range ──
const startDate = ref('')
const endDate = ref('')
const forwardPeriod = ref('1')

// ── Factor Switcher ──
const factorList = ref<any[]>([])
const switcherOpen = ref(false)
const switcherSearch = ref('')
const filteredSwitcher = ref<any[]>([])

async function loadFactorList() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    factorList.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch(_e) { /* ignore */ }
}

function openSwitcher() {
  switcherOpen.value = true
  switcherSearch.value = ''
  updateFilteredSwitcher()
  setTimeout(() => {
    const input = document.getElementById('switcher-search') as HTMLInputElement
    input?.focus()
  }, 100)
}

function updateFilteredSwitcher() {
  if (!switcherSearch.value) {
    filteredSwitcher.value = factorList.value.slice(0, 50)
  } else {
    const q = switcherSearch.value.toLowerCase()
    filteredSwitcher.value = factorList.value
      .filter(f => f.factor_name.toLowerCase().includes(q) || f.category.toLowerCase().includes(q))
      .slice(0, 50)
  }
}

function selectFactor(name: string) {
  switcherOpen.value = false
  router.push(`/factor/${encodeURIComponent(name)}`)
}

// Keyboard shortcut: "/" to open switcher
function handleKeydown(e: KeyboardEvent) {
  if (e.key === '/' && !switcherOpen.value && !showFormula.value) {
    // Don't trigger when focused on input/select/textarea
    const tag = (e.target as HTMLElement)?.tagName
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return
    e.preventDefault()
    openSwitcher()
  }
  if (e.key === 'Escape' && switcherOpen.value) {
    switcherOpen.value = false
  }
}

function createPortfolio() {
  router.push({ path: '/factor-combination', query: { factors: factorName.value } })
}

async function generatePoolFromFactor() {
  if (!factorName.value || !result.value) return
  try {
    // Get top N stocks by factor value and create a pool
    const api = (await import('@/services/client')).default
    const resp = await api.get('/factor/analysis', { params: { factor_name: factorName.value } }) as any
    if (!resp || !result.value?.group_summary) { alert('No group data available'); return }
    // Simple approach: create pool name and navigate to Stock Pools with suggestion
    alert(`To create a pool from ${factorName.value}:\n1. Go to Data → Stock Pools\n2. Click "+ New Pool"\n3. Filter by ${factorName.value} conditions`)
    router.push('/data-pools')
  } catch(_e) { /* ignored */ }
}

function runBacktest() {
  router.push(`/factor/${encodeURIComponent(factorName.value)}/backtest`)
}

// ── Research Notes ──
const showNotes = ref(false)
const notes = ref<any[]>([])
const newNoteText = ref('')
const newNoteTags = ref('')
const noteSubmitting = ref(false)
const showSettings = ref(false)

async function loadNotes() {
  try {
    const resp = await notesApi.list({ search: factorName.value }) as any
    notes.value = (resp.notes || []).filter((n: any) =>
      n.factors?.includes(factorName.value)
    )
  } catch(_e) { notes.value = [] }
}

async function saveNote() {
  if (!newNoteText.value.trim()) return
  noteSubmitting.value = true
  try {
    const stats = result.value?.ic_stats || {}
    const rs = result.value?.stats || {}
    await notesApi.create({
      factors: [factorName.value],
      notes: newNoteText.value.trim(),
      tags: newNoteTags.value.split(',').map(t => t.trim()).filter(Boolean),
      title: `Note on ${factorName.value}`,
      ic_mean: stats.ic_mean,
      ic_ir: stats.ic_ir,
      sharpe: rs.ls_sharpe,
      annual_return: rs.ls_annualized,
      max_drawdown: rs.max_drawdown,
    })
    newNoteText.value = ''
    newNoteTags.value = ''
    await loadNotes()
  } catch (e: any) {
    alert('Failed to save note: ' + (e?.response?.data?.detail || 'Unknown'))
  } finally { noteSubmitting.value = false }
}

async function deleteNote(noteId: string) {
  try {
    await notesApi.delete(noteId)
    await loadNotes()
  } catch(_e) { /* ignored */ }
}

// Load notes when result loads
const origRenderAllCharts = function() { /* placeholder */ }

let icChart: echarts.ECharts | null = null
let navChart: echarts.ECharts | null = null
let lsChart: echarts.ECharts | null = null
let decayChart: echarts.ECharts | null = null
let decayTrendChart: echarts.ECharts | null = null
let rollingChart: echarts.ECharts | null = null
let regimeChart: echarts.ECharts | null = null
let stressChart: echarts.ECharts | null = null

// ── Advanced Single-Factor Analysis (auto-loaded lazily) ──
const rollingIC = ref<any>(null)
const rollingLoading = ref(false)
const regimeData = ref<any>(null)
const regimeLoading = ref(false)
const stressData = ref<any>(null)
const stressLoading = ref(false)
const advancedLoaded = ref(false)

// ── Industry-Neutral IC ──
const industryIc = ref<any>(null)
const industryIcLoading = ref(false)
const industryBreakdown = ref<any>(null)
const industryBreakdownLoading = ref(false)

async function loadIndustryIc() {
  if (!factorName.value || industryIcLoading.value) return
  industryIcLoading.value = true
  try {
    const resp = await industryIcApi.get(factorName.value) as any
    industryIc.value = resp
    // Also load breakdown
    const bd = await industryIcApi.breakdown(factorName.value) as any
    industryBreakdown.value = bd
  } catch(_e) { /* ignore */ }
  finally { industryIcLoading.value = false }
}

// ── Tab Navigation (replaces long scroll) ──
const tabs = [
  { id: 'ic', label: '📊 IC Overview', sections: ['sec-ic'] },
  { id: 'economic', label: '💰 Economic', sections: ['sec-economic'] },
  { id: 'stability', label: '📈 Stability', sections: ['sec-decay', 'sec-robustness'] },
  { id: 'advanced', label: '🔬 Advanced', sections: ['sec-industry-ic', 'sec-rolling', 'sec-regime', 'sec-stress'] },
  { id: 'more', label: '⋯ More', sections: ['sec-peer', 'sec-diagnostics', 'sec-comparison', 'sec-notes'] },
]
const activeTab = ref('ic')
const loadedTabs = ref(new Set<string>(['ic'])) // lazy load

function switchTab(tabId: string) {
  activeTab.value = tabId
  loadedTabs.value.add(tabId)
}

// ── TOC Navigation (within tab) ──
const sections = ref([
  { id: 'sec-ic', label: 'IC Analysis' },
  { id: 'sec-economic', label: 'Economic Value' },
  { id: 'sec-robustness', label: 'Robustness' },
  { id: 'sec-decay', label: 'IC Decay' },
  { id: 'sec-industry-ic', label: 'Industry-Neutral IC' },
  { id: 'sec-rolling', label: 'Rolling IC' },
  { id: 'sec-regime', label: 'Regime' },
  { id: 'sec-stress', label: 'Stress Test' },
  { id: 'sec-peer', label: 'Peer Correlation' },
  { id: 'sec-diagnostics', label: 'Factor Diagnostics' },
  { id: 'sec-comparison', label: 'Top Factors' },
  { id: 'sec-notes', label: 'Notes' },
])
const activeSection = ref('sec-ic')

function scrollToSection(id: string) {
  const el = document.getElementById(id)
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

// Track active section on scroll
function updateActiveSection() {
  for (const s of [...sections.value].reverse()) {
    const el = document.getElementById(s.id)
    if (el && el.getBoundingClientRect().top <= 120) {
      activeSection.value = s.id
      return
    }
  }
  activeSection.value = sections.value[0]?.id || ''
}

async function loadRollingIC() {
  if (!factorName.value || rollingIC.value || rollingLoading.value) return
  rollingLoading.value = true
  try {
    const resp = await advancedAnalysisApi.rollingIC(factorName.value, { stock_pool: undefined, window: 60, step: 20 }) as any
    rollingIC.value = resp
    await nextTick()
    renderRollingICChart()
  } catch(_e) { /* ignore */ }
  finally { rollingLoading.value = false }
}

function renderRollingICChart() {
  const el = document.getElementById('rolling-ic-chart')
  if (!el || !rollingIC.value) return
  rollingChart?.dispose()
  rollingChart = echarts.init(el)
  const series = rollingIC.value.rolling_ic || []
  if (!series.length) return
  const dates = series.map((d: any) => d.end_date?.slice(5, 10) || '')
  const icVals = series.map((d: any) => +(d.ic_mean * 100).toFixed(2))
  rollingChart.setOption({
    grid: { top: 8, right: 16, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', axisLabel: { fontSize: 9, formatter: (v: number) => v.toFixed(1) + '%' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => `${arr[0]?.name}<br/>Rolling IC: ${arr[0]?.value?.toFixed(2)}%` },
    series: [{ type: 'bar', data: icVals, barMaxWidth: 10, itemStyle: { color: (p: any) => p.value > 0 ? '#059669' : '#dc2626' } }],
  })
}

async function loadRegime() {
  if (!factorName.value || regimeData.value || regimeLoading.value) return
  regimeLoading.value = true
  try {
    const resp = await advancedAnalysisApi.regimeAnalysis(factorName.value, { stock_pool: undefined }) as any
    regimeData.value = resp
    await nextTick()
    renderRegimeChart()
  } catch(_e) { /* ignore */ }
  finally { regimeLoading.value = false }
}

function renderRegimeChart() {
  const el = document.getElementById('regime-chart')
  if (!el || !regimeData.value) return
  regimeChart?.dispose()
  regimeChart = echarts.init(el)
  const regimes = ['bull', 'bear', 'neutral']
  const labels = ['Bull', 'Bear', 'Neutral']
  const icMeans = regimes.map(reg => regimeData.value[reg]?.ic_mean ?? 0)
  const icIRs = regimes.map(reg => regimeData.value[reg]?.ic_ir ?? 0)
  regimeChart.setOption({
    grid: { top: 30, right: 16, bottom: 28, left: 50 },
    xAxis: { type: 'category', data: labels },
    yAxis: { type: 'value', axisLabel: { fontSize: 9, formatter: (v: number) => v.toFixed(3) } },
    tooltip: { trigger: 'axis' },
    series: [
      { name: 'IC', type: 'bar', data: icMeans, itemStyle: { color: (p: any) => p.value > 0 ? '#059669' : '#dc2626' } },
      { name: 'IR', type: 'line', data: icIRs, itemStyle: { color: '#f59e0b' }, lineStyle: { width: 3 } },
    ],
  })
}

async function loadStress() {
  if (!factorName.value || stressData.value || stressLoading.value) return
  stressLoading.value = true
  try {
    const resp = await advancedAnalysisApi.stressTest({ factor_name: factorName.value, stock_pool: undefined }) as any
    stressData.value = resp
    await nextTick()
    renderStressChart()
  } catch(_e) { /* ignore */ }
  finally { stressLoading.value = false }
}

function renderStressChart() {
  const el = document.getElementById('stress-chart')
  if (!el || !stressData.value?.scenarios) return
  stressChart?.dispose()
  stressChart = echarts.init(el)
  const scenarios = stressData.value.scenarios
  const names = Object.keys(scenarios)
  const descs = names.map(n => scenarios[n].description)
  const icVals = names.map(n => scenarios[n].ic_mean ?? 0)
  stressChart.setOption({
    grid: { top: 30, right: 16, bottom: 28, left: 100 },
    xAxis: { type: 'value', axisLabel: { fontSize: 9, formatter: (v: number) => v.toFixed(3) } },
    yAxis: { type: 'category', data: names, axisLabel: { fontSize: 10 } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => {
      const i = arr[0]?.dataIndex
      return `${descs[i]}<br/>Days: ${scenarios[names[i]]?.n_dates}<br/>IC: ${icVals[i]?.toFixed(4)}`
    }},
    series: [{ type: 'bar', data: icVals, itemStyle: { color: (p: any) => p.value > 0 ? '#059669' : '#dc2626' } }],
  })
}

// ── Decay Trend ──
const decayWindows = ref<any[]>([])
const decayTrend = ref('')
const decayLoading = ref(false)

async function loadDecayTrend() {
  if (!factorName.value) return
  decayLoading.value = true
  try {
    const resp = await factorsApi.decayHistory(factorName.value) as any
    decayWindows.value = resp.windows || []
    decayTrend.value = resp.trend || ''
    await nextTick()
    setTimeout(renderDecayTrendChart, 50)
  } catch(_e) { /* ignore */ }
  finally { decayLoading.value = false }
}

function renderDecayTrendChart() {
  const el = document.getElementById('decay-trend-chart')
  if (!el || !decayWindows.value.length) return
  decayTrendChart?.dispose()
  decayTrendChart = echarts.init(el)

  const windows = decayWindows.value
  const dates = windows.map(w => w.end_date.slice(5, 10))
  const icMeans = windows.map(w => +(w.ic_mean * 100).toFixed(2))
  const colors = icMeans.map(v => v > 0 ? '#059669' : '#dc2626')

  decayTrendChart.setOption({
    grid: { top: 8, right: 16, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => v.toFixed(1) + '%' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => `${arr[0]?.name}<br/>IC: ${arr[0]?.value?.toFixed(2)}%` },
    series: [{
      type: 'line', data: icMeans, smooth: true, showSymbol: true, symbolSize: 5,
      lineStyle: { width: 2, color: '#3b82f6' },
      areaStyle: { color: 'rgba(59,130,246,0.1)' },
      itemStyle: { color: (p: any) => p.value > 0 ? '#059669' : '#dc2626' },
    }],
  })
}

interface AnalysisResult {
  id?: string; analysis_id?: string; library_id?: string; library_name?: string
  stock_pool?: string; factor_name?: string
  category: string; description: string; formula: string
  factor_type?: string  // 'time_series' | 'cross_sectional' | 'hybrid'
  symbol_count: number; date_count: number
  ic_stats: {
    ic_mean: number; ic_ir: number; ic_std: number; ic_positive_ratio: number
    ic_abs_mean: number; t_stat: number; monotonicity: number; quality_score: number
    ic_min: number; ic_max: number
  }
  ic_series: Array<{ date: string; ic: number }>
  ic_histogram: Array<{ bin: string; count: number }>
  decay: Array<{ lag: number; ic: number }>
  period_stats: Array<{ period: string; ic: number; ir: number; rankIC: number }>
  peer_correlation: Array<{ factor: string; correlation: number }>
  n_groups: number
  nav: Array<{ date: string; LS: number; [key: string]: string | number }>
  ls_cumulative: Array<{ date: string; ls_return: number; cumulative: number }>
  group_summary: Array<{ group: string; mean_return: number; annualized: number; sharpe: number }>
  stats: { total_dates: number; n_groups: number; mean_ls_return: number; ls_annualized: number; ls_sharpe: number; max_drawdown: number }
  signal_stability: { avg_rank_corr: number; avg_turnover: number; top10_turnover: number }
  computed_at?: string
}

const result = ref<AnalysisResult | null>(null)

// ── Top Factors Comparison ──
const topFactors = ref<any[]>([])

async function loadTopFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    let factors = (resp.factors || []).filter((f: any) => f.ic_mean != null)
    // Filter by same category if available
    if (result.value?.category) {
      const cat = result.value.category.toLowerCase()
      const sameCat = factors.filter((f: any) => f.category?.toLowerCase() === cat)
      if (sameCat.length >= 3) factors = sameCat
    }
    // Sort by |IC| descending
    factors.sort((a: any, b: any) => Math.abs(b.ic_mean || 0) - Math.abs(a.ic_mean || 0))
    topFactors.value = factors.slice(0, 10)
  } catch(_e) { topFactors.value = [] }
}

function getParams() {
  const fn = (route.params.factor as string) || ''
  const lid = (route.query.lib as string) || ''
  return { factorName: fn, libId: lid }
}

async function runAnalysis() {
  const { factorName: fn, libId: lid } = getParams()
  factorName.value = fn
  libId.value = lid
  if (!fn) return

  loading.value = true; error.value = ''; result.value = null; libName.value = ''
  disposeCharts()

  try {
    if (lid) {
      const resp = await factorsApi.analysis(fn, '', lid, startDate.value || undefined, endDate.value || undefined, parseInt(forwardPeriod.value), neutralization.value)
      result.value = resp as any
      if ((resp as any)?.library_name) libName.value = (resp as any).library_name
    } else {
      const resp = await factorsApi.analysis(fn, undefined, undefined, startDate.value || undefined, endDate.value || undefined, parseInt(forwardPeriod.value), neutralization.value)
      result.value = resp as any
    }
    await nextTick()
    setTimeout(renderAllCharts, 50)
    loadTopFactors()
  } catch (e: any) {
    error.value = e.response?.data?.detail || 'Analysis failed'
  } finally {
    loading.value = false
  }
}

watch(() => [route.params.factor, route.query.lib], () => { runAnalysis() })

onMounted(() => { runAnalysis(); loadFactorList(); loadDecayTrend(); loadNotes(); window.addEventListener('keydown', handleKeydown); window.addEventListener('resize', handleResize); window.addEventListener('scroll', updateActiveSection);
  // Auto-scroll to hash section (e.g., #sec-industry-ic from Screening)
  if (window.location.hash) {
    nextTick(() => setTimeout(() => scrollToSection(window.location.hash.slice(1)), 2000))
  }
})
// Auto-load advanced analysis after main result renders
watch(() => result.value, async (r) => {
  if (r && !advancedLoaded.value) {
    advancedLoaded.value = true
    await nextTick()
    loadRollingIC()
    loadIndustryIc()
    loadRegime()
    loadStress()
  }
}, { once: true })
onUnmounted(() => { disposeCharts(); decayTrendChart?.dispose(); decayTrendChart = null; window.removeEventListener('keydown', handleKeydown); window.removeEventListener('resize', handleResize); window.removeEventListener('scroll', updateActiveSection) })

function goBack() {
  router.push('/factor-registry')
}

async function reAnalyze() {
  if (!factorName.value || analyzing.value) return
  analyzing.value = true; error.value = ''
  try {
    const api = (await import('@/services/client')).default
    await api.post(`/factor/analysis/${encodeURIComponent(factorName.value)}/compute`, null, {
      params: { stock_pool: '' },
    })
    // Poll for completion (5s interval, max 30 attempts = 2.5min)
    for (let i = 0; i < 30; i++) {
      await new Promise(r => setTimeout(r, 5000))
      try {
        const status = await api.get(`/factor/analysis/${encodeURIComponent(factorName.value)}/compute/progress`) as any
        if (status.status === 'completed' || status.status === 'failed') break
      } catch(_e) { /* progress endpoint may not be ready yet */ }
    }
    await runAnalysis()
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Re-analysis failed'
  } finally { analyzing.value = false }
}

function fmtPct(v: number) { return (v * 100).toFixed(2) + '%' }
function icClass(v: number) { return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : '' }
function fmtDate(d: string) { return d.slice(5, 10) }
function scoreClass(v: number) { if (v >= 70) return 'score-good'; if (v >= 40) return 'score-ok'; return 'score-weak' }
function monoClass(v: number) { if (v >= 0.6) return 'positive'; if (v <= 0.3) return 'negative'; return '' }
function corrColor(c: number) { if (c > 0) return `rgba(5, 150, 105, ${Math.min(Math.abs(c), 1)})`; return `rgba(220, 38, 38, ${Math.min(Math.abs(c), 1)})` }

// ── Export Report ──
function exportReport() {
  if (!result.value) return
  const r = result.value
  const s = r.ic_stats
  const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><title>Factor Analysis: ${r.factor_name || factorName.value}</title>
<style>body{font-family:system-ui,sans-serif;max-width:900px;margin:0 auto;padding:20px;background:#111;color:#e0e0e0}
h1{font-size:20px;margin-bottom:4px}h2{font-size:14px;color:#888;border-bottom:1px solid #333;padding-bottom:4px;margin-top:24px}
table{width:100%;border-collapse:collapse;font-size:12px}th,td{padding:4px 8px;border-bottom:1px solid #333;text-align:left}
th{color:#888;font-size:10px;text-transform:uppercase}.pos{color:#059669}.neg{color:#dc2626}
.meta{color:#666;font-size:11px;margin-bottom:16px}.formula{background:#1a1a1a;padding:12px;border-radius:6px;font-family:monospace;font-size:12px;white-space:pre-wrap;line-height:1.6}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
</style></head><body>
<h1>${r.factor_name || factorName.value}</h1>
<p class="meta">${r.category || ''} ${r.description ? '— ' + r.description : ''} ${r.computed_at ? '· Generated ' + r.computed_at : ''}</p>

<h2>IC Statistics</h2>
<table><tbody>
<tr><td>IC Mean</td><td class="${s.ic_mean > 0.03 ? 'pos' : s.ic_mean < -0.03 ? 'neg' : ''}">${(s.ic_mean * 100).toFixed(2)}%</td></tr>
<tr><td>IC Std</td><td>${(s.ic_std * 100).toFixed(2)}%</td></tr>
<tr><td>|IC| Mean</td><td>${(s.ic_abs_mean * 100).toFixed(2)}%</td></tr>
<tr><td>IC Range</td><td>${(s.ic_min * 100).toFixed(2)}% ~ ${(s.ic_max * 100).toFixed(2)}%</td></tr>
<tr><td>IC IR</td><td>${s.ic_ir.toFixed(2)}</td></tr>
<tr><td>t-stat</td><td>${s.t_stat.toFixed(2)}</td></tr>
<tr><td>Hit Rate</td><td>${(s.ic_positive_ratio * 100).toFixed(1)}%</td></tr>
<tr><td>Monotonicity</td><td>${(s.monotonicity * 100).toFixed(1)}%</td></tr>
<tr><td>Score</td><td>${s.quality_score.toFixed(1)} / 100</td></tr>
</tbody></table>

${r.formula ? `<h2>Formula</h2><div class="formula">${r.formula}</div>` : ''}

<div class="grid2">
<div>
<h2>Economic Value</h2>
<table><tbody>
<tr><td>LS Mean Return</td><td>${(r.stats?.mean_ls_return * 100)?.toFixed(2) ?? '—'}%</td></tr>
<tr><td>LS Annualized</td><td>${(r.stats?.ls_annualized * 100)?.toFixed(2) ?? '—'}%</td></tr>
<tr><td>LS Sharpe</td><td>${r.stats?.ls_sharpe?.toFixed(2) ?? '—'}</td></tr>
<tr><td>Max Drawdown</td><td class="neg">${(r.stats?.max_drawdown * 100)?.toFixed(2) ?? '—'}%</td></tr>
</tbody></table>
</div>
<div>
<h2>IC Decay</h2>
<table><thead><tr><th>Lag</th><th>IC</th></tr></thead><tbody>` +
  (r.decay || []).map(d => `<tr><td>${d.lag}D</td><td class="${d.ic > 0.03 ? 'pos' : d.ic < -0.03 ? 'neg' : ''}">${(d.ic * 100).toFixed(2)}%</td></tr>`).join('') +
  `</tbody></table>
</div>
</div>

${r.period_stats?.length ? `<h2>Period Breakdown</h2>
<table><thead><tr><th>Period</th><th>IC</th><th>IR</th><th>Rank IC</th></tr></thead><tbody>` +
  r.period_stats.map(p => `<tr><td>${p.period}</td><td class="${p.ic > 0.03 ? 'pos' : p.ic < -0.03 ? 'neg' : ''}">${(p.ic * 100).toFixed(2)}%</td><td>${p.ir?.toFixed(2) ?? '—'}</td><td>${(p.rankIC * 100).toFixed(2)}%</td></tr>`).join('') +
  `</tbody></table>` : ''}

${r.group_summary?.length ? `<h2>Group Performance</h2>
<table><thead><tr><th>Group</th><th>Mean Ret</th><th>Ann.</th><th>Sharpe</th></tr></thead><tbody>` +
  r.group_summary.map(g => `<tr><td>${g.group}</td><td>${(g.mean_return * 100).toFixed(2)}%</td><td>${(g.annualized * 100).toFixed(2)}%</td><td>${g.sharpe?.toFixed(2) ?? '—'}</td></tr>`).join('') +
  `</tbody></table>` : ''}

${r.signal_stability ? `<h2>Signal Stability</h2>
<table><tbody>
<tr><td>Avg Rank Corr</td><td>${r.signal_stability.avg_rank_corr?.toFixed(4) ?? '—'}</td></tr>
<tr><td>Avg Turnover</td><td>${r.signal_stability.avg_turnover?.toFixed(4) ?? '—'}</td></tr>
<tr><td>Top10 Turnover</td><td>${r.signal_stability.top10_turnover?.toFixed(4) ?? '—'}</td></tr>
</tbody></table>` : ''}

${r.peer_correlation?.length ? `<h2>Peer Correlation (Top 5)</h2>
<table><thead><tr><th>Factor</th><th>Correlation</th></tr></thead><tbody>` +
  r.peer_correlation.map(p => `<tr><td>${p.factor}</td><td>${p.correlation?.toFixed(3) ?? '—'}</td></tr>`).join('') +
  `</tbody></table>` : ''}

<p class="meta" style="margin-top:32px;">Exported ${new Date().toISOString().slice(0, 19)} · AlphaForge v2.0</p>
</body></html>`
  const blob = new Blob([html], { type: 'text/html' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = `factor-analysis-${r.factor_name || factorName.value}-${new Date().toISOString().slice(0, 10)}.html`
  a.click(); URL.revokeObjectURL(url)
}

// ── Charts ──

function renderAllCharts() { renderIcChart(); renderNavChart(); renderLsChart(); renderDecayChart() }

function renderIcChart() {
  const el = document.getElementById('ic-chart')
  if (!el || !result.value) return
  if (icChart) icChart.dispose()
  icChart = echarts.init(el)
  const data = result.value.ic_series.slice(-60)
  if (!data.length) return
  const dates = data.map(d => fmtDate(d.date))
  const icVals = data.map(d => +(d.ic * 100).toFixed(2))
  const cumVals = data.map((_, i) => { let sum = 0; for (let j = 0; j <= i; j++) sum += data[j].ic; return +sum.toFixed(4) })
  icChart.setOption({
    grid: { top: 8, right: 50, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: [
      { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => v.toFixed(0) + '%' } },
      { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9 } },
    ],
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => { const idx = arr[0]?.dataIndex; if (idx == null) return ''; return `${dates[idx]}<br/>IC: ${icVals[idx].toFixed(2)}%<br/>Cum IC: ${cumVals[idx].toFixed(4)}` } },
    series: [
      { name: 'IC', type: 'bar', data: icVals, barMaxWidth: 10, yAxisIndex: 0, itemStyle: { color: (p: any) => p.value > 0 ? '#059669' : '#dc2626' } },
      { name: 'Cum IC', type: 'line', data: cumVals, smooth: true, lineStyle: { width: 1.5, color: '#3b82f6' }, yAxisIndex: 1, showSymbol: false },
    ],
  })
}

function renderNavChart() {
  const el = document.getElementById('nav-chart')
  if (!el || !result.value) return
  if (navChart) navChart.dispose()
  navChart = echarts.init(el)
  const nav = result.value.nav
  if (!nav.length) return
  const step = Math.max(1, Math.floor(nav.length / 80))
  const data = nav.filter((_: any, i: number) => i % step === 0)
  const dates = data.map((d: any) => fmtDate(d.date))
  const allColors = ['#dc2626', '#f59e0b', '#6b7280', '#059669', '#3b82f6', '#8b5cf6', '#06b6d4']
  const n = result.value.n_groups
  const groups = Array.from({ length: n }, (_: unknown, i: number) => `Q${i + 1}`).filter((g: string) => data[0] && g in data[0])
  const colors = allColors.slice(0, groups.length)
  navChart.setOption({
    grid: { top: 8, right: 16, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9 } },
    tooltip: { trigger: 'axis' },
    series: [
      ...groups.map((g: string, i: number) => ({ name: g, type: 'line', data: data.map((d: any) => (d as Record<string, unknown>)[g] ?? 1), smooth: true, lineStyle: { width: 1.5, color: colors[i] }, showSymbol: false })),
      { name: 'LS', type: 'line', data: data.map((d: any) => d.LS ?? 1), smooth: true, lineStyle: { width: 2, color: '#8b5cf6', type: 'dashed' }, showSymbol: false },
    ],
  })
}

function renderLsChart() {
  const el = document.getElementById('ls-chart')
  if (!el || !result.value) return
  if (lsChart) lsChart.dispose()
  lsChart = echarts.init(el)
  const ls = result.value.ls_cumulative
  if (!ls.length) return
  const step = Math.max(1, Math.floor(ls.length / 80))
  const data = ls.filter((_: unknown, i: number) => i % step === 0)
  const dates = data.map((d: any) => fmtDate(d.date))
  lsChart.setOption({
    grid: { top: 8, right: 16, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => (v * 100).toFixed(0) + '%' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => `${arr[0]?.name}<br/>LS: ${((arr[0]?.value ?? 0) * 100).toFixed(2)}%` },
    series: [{ type: 'line', data: data.map((d: any) => d.cumulative), smooth: true, lineStyle: { width: 2, color: '#8b5cf6' }, showSymbol: false }],
  })
}

function disposeCharts() {
  icChart?.dispose(); icChart = null
  navChart?.dispose(); navChart = null
  lsChart?.dispose(); lsChart = null
  decayChart?.dispose(); decayChart = null
  rollingChart?.dispose(); rollingChart = null
  regimeChart?.dispose(); regimeChart = null
  stressChart?.dispose(); stressChart = null
}

function exportChart(chart: echarts.ECharts | null, name: string) {
  if (!chart) return
  const url = chart.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: '#111' })
  const a = document.createElement('a')
  a.href = url; a.download = `${factorName.value}-${name}-${new Date().toISOString().slice(0, 10)}.png`
  a.click()
}

function renderDecayChart() {
  const el = document.getElementById('decay-chart')
  if (!el || !result.value) return
  if (decayChart) decayChart.dispose()
  decayChart = echarts.init(el)
  const decay = result.value.decay
  if (!decay || !decay.length) return
  decayChart.setOption({
    title: { text: '', left: 'center', textStyle: { fontSize: 10, color: '#6b7280' } },
    grid: { top: 10, right: 16, bottom: 28, left: 48 },
    xAxis: { type: 'category', data: decay.map(d => d.lag + 'D'), axisLabel: { fontSize: 9 } },
    yAxis: { type: 'value', scale: true, splitLine: { show: false }, axisLabel: { fontSize: 9, formatter: (v: number) => v.toFixed(2) + '%' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => `${arr[0]?.name}<br/>IC: ${(arr[0]?.value ?? 0).toFixed(2)}%` },
    series: [{
      type: 'line',
      data: decay.map(d => +((d.ic * 100).toFixed(2))),
      smooth: true,
      lineStyle: { width: 2, color: '#f59e0b' },
      areaStyle: { color: 'rgba(245,158,11,0.15)' },
      showSymbol: true,
      symbolSize: 6,
    }],
  })
}

function handleResize() {
  icChart?.resize()
  navChart?.resize()
  lsChart?.resize()
  decayChart?.resize()
}
</script>

<template>
  <div>
    <!-- ResearchWorkflowNav hidden — page has back button + factor switcher -->
    <div class="page-header">
      <div>
        <button class="back-btn" @click="goBack">← Back</button>
        <h2 class="inline" @click="openSwitcher" style="cursor: pointer" :title="'Click to switch factor (or press /)'">{{ factorName }}</h2>
        <span v-if="result?.factor_type" class="type-badge" :class="'type-' + result.factor_type">{{ result.factor_type === 'cross_sectional' ? 'CS' : result.factor_type === 'hybrid' ? 'HYB' : 'TS' }}</span>
        <span v-if="libName" class="lib-tag">{{ libName }}</span>
        <button v-if="result?.factor_type === 'cross_sectional'" class="btn btn-sm btn-pool-gen" @click="generatePoolFromFactor" title="Generate stock pool from this factor">📦 Generate Pool</button>
        <button class="btn btn-sm btn-analyze" @click="reAnalyze" :disabled="analyzing" :title="'Re-run analysis for this factor'">
          {{ analyzing ? '⏳ Analyzing...' : '↻ Re-Analyze' }}
        </button>
      </div>
      <div class="header-actions">
        <button class="btn btn-xs btn-settings" @click="showSettings = !showSettings" :class="{ active: showSettings }">
          {{ showSettings ? '▲ Settings' : '⚙️ Settings' }}
        </button>
        <button class="btn btn-sm" @click="router.push('/factor-screening')" title="Screening">Screening</button>
        <button class="btn btn-sm" @click="router.push('/factor-correlation')" title="Correlation Matrix">Correlation</button>
        <button class="btn btn-sm" @click="runBacktest">Backtest</button>
        <button class="btn btn-sm" @click="router.push({ path: '/factor-risk', query: { factor: factorName } })" title="Risk & Validation">🛡️ Risk</button>
        <button class="btn btn-primary btn-sm" @click="createPortfolio">+ Portfolio</button>
        <button class="btn btn-sm" @click="exportReport" :disabled="!result" title="Export analysis report">📄 Export</button>
        <button class="btn btn-sm" @click="showNotes = !showNotes" title="Research Notes">📝 Notes</button>
      </div>
    </div>

    <!-- Settings Panel (collapsible) -->
    <div v-if="showSettings" class="settings-panel">
      <div class="settings-row">
        <label>Forward Period</label>
        <select v-model="forwardPeriod" title="Forward Return Period">
          <option value="1">1-day fwd</option>
          <option value="5">5-day fwd</option>
          <option value="10">10-day fwd</option>
          <option value="20">20-day fwd</option>
        </select>
        <label>Start</label>
        <input v-model="startDate" type="date" />
        <label>End</label>
        <input v-model="endDate" type="date" />
        <button class="btn btn-xs" @click="runAnalysis" title="Apply">▶ Apply</button>
      </div>
      <div class="settings-row">
        <label>Neutralization</label>
        <button class="neut-btn" :class="{ active: neutralization === 'none' }" @click="neutralization = 'none'; runAnalysis()">Raw</button>
        <button class="neut-btn" :class="{ active: neutralization === 'market_cap' }" @click="neutralization = 'market_cap'; runAnalysis()">Mkt-Cap</button>
        <button class="neut-btn" :class="{ active: neutralization === 'industry' }" @click="neutralization = 'industry'; runAnalysis()">Industry</button>
      </div>
    </div>

    <!-- TOC Sidebar -->
    <div class="toc-sidebar" :class="{ visible: result }">
      <div class="toc-title">Sections</div>
      <div v-for="s in sections" :key="s.id"
           class="toc-item" :class="{ active: activeSection === s.id }"
           @click="scrollToSection(s.id)">
        {{ s.label }}
      </div>
    </div>

    <!-- Factor Switcher Modal -->
    <div v-if="switcherOpen" class="switcher-overlay" @click.self="switcherOpen = false">
      <div class="switcher-modal">
        <input id="switcher-search" v-model="switcherSearch" @input="updateFilteredSwitcher" class="switcher-input" placeholder="Search factors..." />
        <div class="switcher-list">
          <div v-for="f in filteredSwitcher" :key="f.factor_name"
               class="switcher-item" :class="{ active: f.factor_name === factorName }"
               @click="selectFactor(f.factor_name)">
            <span class="switcher-name">{{ f.factor_name }}</span>
            <span class="switcher-ic" :class="f.ic_mean > 0.03 ? 'positive' : f.ic_mean < -0.03 ? 'negative' : ''">{{ (f.ic_mean * 100).toFixed(2) }}%</span>
          </div>
          <div v-if="!filteredSwitcher.length" class="switcher-empty">No factors found.</div>
        </div>
      </div>
    </div>

    <div v-if="error" class="error-banner">{{ error }}</div>
    <div v-else-if="loading" class="loading">Loading...</div>

    <template v-else-if="result">
      <!-- ═══ Tab Bar ═══ -->
      <div class="analysis-tabs">
        <button v-for="tab in tabs" :key="tab.id"
                class="analysis-tab" :class="{ active: activeTab === tab.id }"
                @click="switchTab(tab.id)">
          {{ tab.label }}
        </button>
      </div>

      <!-- ═══ Tab 1: IC Overview ═══ -->
      <div v-show="activeTab === 'ic'">
      <!-- ═══ IC Analysis ═══ -->
      <div id="sec-ic" class="section-title section-title-with-action" style="margin-top: 8px">
        <span>IC Analysis</span>
        <button class="btn btn-xs btn-export" @click="exportChart(icChart, 'IC')" :disabled="!icChart" title="Export IC chart as PNG">📷 Export</button>
      </div>

      <div class="summary-bar">
        <div class="summary-factor">
          <span class="summary-name" :title="result.description || result.factor_name">{{ result.factor_name || factorName }}</span>
          <span v-if="result.factor_type" class="type-badge" :class="'type-' + result.factor_type">{{ result.factor_type === 'cross_sectional' ? 'Cross-Sectional' : result.factor_type === 'hybrid' ? 'Hybrid' : 'Time-Series' }}</span>
          <span v-if="result.category" class="summary-badge">{{ result.category }}</span>
          <span v-if="result.stock_pool" class="summary-badge">Stocks: {{ result.stock_pool }}</span>
          <button v-if="result.formula" class="formula-btn" @click="showFormula = !showFormula">
            {{ showFormula ? 'Hide' : 'Show' }} Formula
          </button>
        </div>
        <div class="summary-metrics">
          <div class="summary-item"><span class="summary-label">IC Mean</span><span class="summary-val" :class="icClass(result.ic_stats.ic_mean)">{{ fmtPct(result.ic_stats.ic_mean) }}</span></div>
          <div class="summary-item"><span class="summary-label">IC IR</span><span class="summary-val">{{ result.ic_stats.ic_ir.toFixed(2) }}</span></div>
          <div class="summary-item"><span class="summary-label">Hit Rate</span><span class="summary-val">{{ (result.ic_stats.ic_positive_ratio * 100).toFixed(1) }}%</span></div>
          <div class="summary-item"><span class="summary-label">Monotonicity</span><span class="summary-val" :class="monoClass(result.ic_stats.monotonicity)">{{ (result.ic_stats.monotonicity * 100).toFixed(1) }}%</span></div>
          <div class="summary-item"><span class="summary-label">Score</span><span class="summary-val" :class="scoreClass(result.ic_stats.quality_score)">{{ result.ic_stats.quality_score.toFixed(1) }}</span></div>
        </div>
      </div>

      <div v-show="showFormula && result.formula" class="formula-inline mono">{{ result.formula }}</div>

      <div class="card card-chart" style="margin-top: 12px">
        <div id="ic-chart" style="height: 220px;"></div>
      </div>

      <div class="grid grid-3" style="margin-top: 12px">
        <div class="card">
          <div class="card-title">Statistics</div>
          <table class="af stat-table">
            <tbody>
              <tr><td class="label">IC Mean</td><td :class="icClass(result.ic_stats.ic_mean)">{{ fmtPct(result.ic_stats.ic_mean) }}</td></tr>
              <tr><td class="label">IC Std</td><td>{{ fmtPct(result.ic_stats.ic_std) }}</td></tr>
              <tr><td class="label">|IC| Mean</td><td>{{ fmtPct(result.ic_stats.ic_abs_mean) }}</td></tr>
              <tr><td class="label">IC Range</td><td>{{ fmtPct(result.ic_stats.ic_min) }} ~ {{ fmtPct(result.ic_stats.ic_max) }}</td></tr>
              <tr><td class="label">IC IR</td><td>{{ result.ic_stats.ic_ir.toFixed(2) }}</td></tr>
              <tr><td class="label">t-stat</td><td>{{ result.ic_stats.t_stat.toFixed(2) }}</td></tr>
              <tr><td class="label">Hit Rate</td><td>{{ (result.ic_stats.ic_positive_ratio * 100).toFixed(1) }}%</td></tr>
              <tr><td class="label">Monotonicity</td><td :class="monoClass(result.ic_stats.monotonicity)">{{ (result.ic_stats.monotonicity * 100).toFixed(1) }}%</td></tr>
              <tr><td class="label">Score</td><td :class="scoreClass(result.ic_stats.quality_score)">{{ result.ic_stats.quality_score.toFixed(1) }} / 100</td></tr>
            </tbody>
          </table>
        </div>
        <div class="card">
          <div class="card-title">IC Decay</div>
          <div id="decay-chart" style="height: 150px;"></div>
          <table class="af stat-table" style="margin-top: 4px;">
            <thead><tr><th>Lag</th><th>IC</th></tr></thead>
            <tbody>
              <tr v-for="d in result.decay" :key="d.lag">
                <td>{{ d.lag }}D</td>
                <td :class="icClass(d.ic)">{{ fmtPct(d.ic) }}</td>
              </tr>
            </tbody>
          </table>
          <div class="card-title" style="margin-top: 12px;">Periods</div>
          <table class="af stat-table" v-if="result.period_stats && result.period_stats.length">
            <thead><tr><th>Period</th><th>IC</th><th>IR</th></tr></thead>
            <tbody>
              <tr v-for="p in result.period_stats" :key="p.period">
                <td>{{ p.period }}</td>
                <td :class="icClass(p.ic)">{{ fmtPct(p.ic) }}</td>
                <td>{{ p.ir.toFixed(2) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="card">
          <div class="card-title">IC Distribution</div>
          <div class="histogram" v-if="result.ic_histogram.length">
            <div v-for="b in result.ic_histogram" :key="b.bin" class="hist-bar-row">
              <span class="hist-label">{{ b.bin }}</span>
              <div class="hist-bar-track">
                <div class="hist-bar-fill" :style="{ width: Math.max((b.count / Math.max(...result.ic_histogram.map(x => x.count))) * 100, 3) + '%' }"></div>
              </div>
              <span class="hist-count">{{ b.count }}</span>
            </div>
          </div>
          <div v-else class="placeholder">No data</div>
        </div>
      </div>
      </div> <!-- End IC Overview tab -->

      <!-- ═══ Tab 2: Economic ═══ -->
      <div v-show="activeTab === 'economic' && loadedTabs.has('economic')">
      <!-- ═══ Economic Value ═══ -->
      <div id="sec-economic" class="section-title section-title-with-action">
        <span>Economic Value</span>
        <button class="btn btn-xs btn-export" @click="exportChart(navChart, 'NAV')" :disabled="!navChart" title="Export NAV chart">📷 NAV</button>
        <button class="btn btn-xs btn-export" @click="exportChart(lsChart, 'LS')" :disabled="!lsChart" title="Export LS chart">📷 LS</button>
      </div>
      <div class="section-title">Economic Value</div>

      <div class="summary-bar summary-metric-bar" v-if="result.nav && result.nav.length">
        <div class="summary-factor">
          <span class="summary-badge">{{ result.n_groups }} Groups</span>
          <span class="summary-coverage">{{ result.stats.total_dates }} trading days</span>
        </div>
        <div class="summary-metrics">
          <div class="summary-item"><span class="summary-label">LS Mean</span><span class="summary-val">{{ fmtPct(result.stats.mean_ls_return) }}</span></div>
          <div class="summary-item"><span class="summary-label">LS Ann.</span><span class="summary-val">{{ fmtPct(result.stats.ls_annualized) }}</span></div>
          <div class="summary-item"><span class="summary-label">LS Sharpe</span><span class="summary-val">{{ result.stats.ls_sharpe.toFixed(2) }}</span></div>
          <div class="summary-item"><span class="summary-label">Max DD</span><span class="summary-val neg">{{ (result.stats.max_drawdown * 100).toFixed(2) }}%</span></div>
        </div>
      </div>

      <div class="grid grid-2" v-if="result.nav && result.nav.length" style="margin-top: 12px">
        <div class="card card-chart">
          <div class="card-title">Group NAV</div>
          <div id="nav-chart" style="height: 260px;"></div>
        </div>
        <div class="card card-chart">
          <div class="card-title">Long-Short Cumulative</div>
          <div id="ls-chart" style="height: 260px;"></div>
        </div>
      </div>

      <div class="grid grid-2" v-if="result.nav && result.nav.length" style="margin-top: 12px">
        <div class="card card-table">
          <div class="card-title">Group Performance</div>
          <table class="af stat-table" v-if="result.group_summary && result.group_summary.length">
            <thead><tr><th>Group</th><th>Mean Ret</th><th>Ann.</th><th>Sharpe</th></tr></thead>
            <tbody>
              <tr v-for="g in result.group_summary" :key="g.group">
                <td class="mono">{{ g.group }}</td>
                <td :class="g.mean_return > 0 ? 'positive' : g.mean_return < 0 ? 'negative' : ''">{{ fmtPct(g.mean_return) }}</td>
                <td>{{ (g.annualized * 100).toFixed(2) }}%</td>
                <td>{{ g.sharpe.toFixed(2) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="card card-table">
          <div class="card-title">Signal Stability</div>
          <table class="af stat-table">
            <tbody>
              <tr><td class="label">Avg Rank Corr</td><td>{{ result.signal_stability.avg_rank_corr.toFixed(3) }}</td></tr>
              <tr><td class="label">Avg Turnover</td><td>{{ (result.signal_stability.avg_turnover * 100).toFixed(1) }}%</td></tr>
              <tr><td class="label">Top-10 Turnover</td><td>{{ (result.signal_stability.top10_turnover * 100).toFixed(1) }}%</td></tr>
            </tbody>
          </table>
        </div>
      </div>
      </div> <!-- End Economic tab -->

      <!-- ═══ Tab 3: Stability ═══ -->
      <div v-show="activeTab === 'stability' && loadedTabs.has('stability')">
      <!-- ═══ Robustness ═══ -->
      <div id="sec-robustness" class="section-title section-title-with-action">
        <span>Robustness</span>
        <button class="btn btn-xs btn-export" @click="exportChart(decayTrendChart, 'Decay')" :disabled="!decayTrendChart" title="Export decay chart">📷 Decay</button>
        <button class="btn btn-xs btn-export" @click="exportChart(rollingChart, 'RollingIC')" :disabled="!rollingChart" title="Export Rolling IC">📷 RollingIC</button>
        <button class="btn btn-xs btn-export" @click="exportChart(regimeChart, 'Regime')" :disabled="!regimeChart" title="Export regime chart">📷 Regime</button>
        <button class="btn btn-xs btn-export" @click="exportChart(stressChart, 'Stress')" :disabled="!stressChart" title="Export stress chart">📷 Stress</button>
      </div>

      <!-- IC Decay Trend -->
      <div id="sec-decay" class="card card-chart" style="margin-bottom: 12px;">
        <div class="card-header-row">
          <span class="card-title">IC Decay Trend (Rolling 12M)</span>
          <span v-if="decayTrend" class="trend-badge" :class="'trend-' + decayTrend">{{ decayTrend }}</span>
        </div>
        <div id="decay-trend-chart" style="height: 200px;"></div>
        <div v-if="!decayTrend && !decayLoading" class="empty">No decay trend data available.</div>
        <div v-if="decayLoading" class="empty">Loading decay trend...</div>
      </div>

      </div> <!-- End Stability tab -->

      <!-- ═══ Tab 4: Advanced ═══ -->
      <div v-show="activeTab === 'advanced' && loadedTabs.has('advanced')">
      <!-- Industry-Neutral IC -->
      <div id="sec-industry-ic" class="card card-chart" style="margin-bottom: 12px;">
        <div class="card-header-row">
          <span class="card-title">Industry-Neutral IC</span>
          <span v-if="industryIcLoading" class="btn btn-xs" disabled>Loading...</span>
        </div>
        <div v-if="industryIcLoading" class="empty">Computing industry-neutral IC...</div>
        <template v-else-if="industryIc && industryIc.neutral_ic != null">
          <div class="stat-grid" style="grid-template-columns: repeat(4, 1fr); margin-bottom: 16px;">
            <div class="stat-box">
              <div class="stat-label">Neutral IC</div>
              <div class="stat-value" :class="industryIc.neutral_ic >= 0 ? 'pos' : 'neg'">{{ (industryIc.neutral_ic * 100).toFixed(2) }}%</div>
            </div>
            <div class="stat-box">
              <div class="stat-label">Neutral IC IR</div>
              <div class="stat-value">{{ industryIc.neutral_ic_ir?.toFixed(2) || '—' }}</div>
            </div>
            <div class="stat-box">
              <div class="stat-label">Raw IC</div>
              <div class="stat-value" :class="industryIc.raw_ic >= 0 ? 'pos' : 'neg'">{{ (industryIc.raw_ic * 100).toFixed(2) }}%</div>
            </div>
            <div class="stat-box">
              <div class="stat-label">IC Decay (Industry)</div>
              <div class="stat-value" :class="(industryIc.ic_decay_pct || 0) < 0.3 ? 'pos' : 'warn'">{{ ((industryIc.ic_decay_pct || 0) * 100).toFixed(1) }}%</div>
            </div>
          </div>
          <!-- Industry Breakdown Table -->
          <div v-if="industryBreakdown && industryBreakdown.industries && industryBreakdown.industries.length">
            <table class="stat-table">
              <thead>
                <tr>
                  <th>Industry</th>
                  <th>N Stocks</th>
                  <th>N Dates</th>
                  <th>IC Mean</th>
                  <th>IC IR</th>
                  <th>Positive %</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="ind in industryBreakdown.industries.slice(0, 20)" :key="ind.industry">
                  <td>{{ ind.industry }}</td>
                  <td>{{ ind.n_stocks }}</td>
                  <td>{{ ind.n_dates }}</td>
                  <td :class="ind.ic_mean >= 0 ? 'pos' : 'neg'">{{ (ind.ic_mean * 100).toFixed(2) }}%</td>
                  <td>{{ ind.ic_ir?.toFixed(2) || '—' }}</td>
                  <td>{{ (ind.positive_ratio * 100).toFixed(0) }}%</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
        <div v-else class="empty">No industry data available. Store industry info in fundamental_stock_info.</div>
      </div>

      <!-- Rolling IC -->
      <div id="sec-rolling" class="card card-chart" style="margin-bottom: 12px;">
        <div class="card-header-row">
          <span class="card-title">Rolling IC (60-day window)</span>
          <button class="btn btn-xs" :disabled="rollingLoading || rollingIC" @click="loadRollingIC()">
            {{ rollingLoading ? 'Loading...' : rollingIC ? '✓ Loaded' : 'Load' }}
          </button>
        </div>
        <div id="rolling-ic-chart" style="height: 200px;"></div>
        <div v-if="!rollingIC && !rollingLoading" class="empty">Auto-loading rolling IC...</div>
        <div v-if="rollingLoading" class="empty">Computing rolling IC...</div>
      </div>

      <!-- Market Regime -->
      <div id="sec-regime" class="card card-chart" style="margin-bottom: 12px;">
        <div class="card-header-row">
          <span class="card-title">IC by Market Regime</span>
          <button class="btn btn-xs" :disabled="regimeLoading || regimeData" @click="loadRegime()">
            {{ regimeLoading ? 'Loading...' : regimeData ? '✓ Loaded' : 'Load' }}
          </button>
        </div>
        <div id="regime-chart" style="height: 220px;"></div>
        <div v-if="!regimeData && !regimeLoading" class="empty">Auto-loading regime analysis...</div>
        <div v-if="regimeLoading" class="empty">Loading regime analysis...</div>
      </div>

      <!-- Stress Test -->
      <div id="sec-stress" class="card card-chart" style="margin-bottom: 12px;">
        <div class="card-header-row">
          <span class="card-title">Stress Test</span>
          <button class="btn btn-xs" :disabled="stressLoading || stressData" @click="loadStress()">
            {{ stressLoading ? 'Loading...' : stressData ? '✓ Loaded' : 'Load' }}
          </button>
        </div>
        <div id="stress-chart" style="height: 220px;"></div>
        <div v-if="!stressData && !stressLoading" class="empty">Auto-loading stress test...</div>
        <div v-if="stressLoading" class="empty">Running stress test...</div>
      </div>

      </div> <!-- End Advanced tab -->

      <!-- ═══ Tab 5: More ═══ -->
      <div v-show="activeTab === 'more' && loadedTabs.has('more')">
      <div id="sec-peer" class="card card-table" v-if="result.peer_correlation && result.peer_correlation.length">
        <div class="card-title">Factor Correlation</div>
        <div class="heatmap">
          <div v-for="p in result.peer_correlation" :key="p.factor" class="heatmap-row">
            <span class="heatmap-label mono" :title="p.factor">{{ p.factor }}</span>
            <div class="heatmap-bar-track">
              <div class="heatmap-bar-fill"
                   :style="{ width: (Math.abs(p.correlation) * 100) + '%', background: corrColor(p.correlation) }">
              </div>
            </div>
            <span class="heatmap-value" :class="icClass(p.correlation)">{{ p.correlation.toFixed(3) }}</span>
          </div>
        </div>
      </div>

      <!-- ═══ Factor Type Specific Diagnostics ═══ -->
      <template v-if="result.factor_type === 'cross_sectional'">
        <div id="sec-diagnostics" class="section-title">Cross-Sectional Diagnostics</div>

        <!-- Category badge -->
        <div class="card" style="margin-bottom: 12px;">
          <div class="card-header-row">
            <span class="card-title">Factor Type</span>
            <span class="type-badge type-cross_sectional">Cross-Sectional</span>
          </div>
          <p style="font-size: 12px; color: var(--text2); margin: 0;">
            This factor is computed per date across all stocks. It measures relative differences between stocks
            at each point in time. Cross-sectional factors typically require industry and size neutralization.
          </p>
        </div>

        <!-- Key considerations for CS factors -->
        <div class="card" style="margin-bottom: 12px;">
          <div class="card-title">Cross-Sectional Considerations</div>
          <ul style="font-size: 12px; color: var(--text2); margin: 0; padding-left: 18px; line-height: 1.8;">
            <li><strong>Industry Exposure:</strong> Returns may be driven by industry composition rather than factor predictive power</li>
            <li><strong>Size Bias:</strong> Market cap may confound results — check size-neutral IC</li>
            <li><strong>Winsorization:</strong> Extreme values (e.g., negative P/E) should be clipped</li>
            <li><strong>Turnover:</strong> High portfolio turnover may erode alpha after transaction costs</li>
          </ul>
        </div>
      </template>

      <template v-if="result.factor_type === 'time_series'">
        <div id="sec-diagnostics" class="section-title">Time-Series Diagnostics</div>

        <!-- Category badge -->
        <div class="card" style="margin-bottom: 12px;">
          <div class="card-header-row">
            <span class="card-title">Factor Type</span>
            <span class="type-badge type-time_series">Time-Series</span>
          </div>
          <p style="font-size: 12px; color: var(--text2); margin: 0;">
            This factor is computed from each stock's own historical data. It captures temporal patterns
            such as trends, mean-reversion, and volatility regimes.
          </p>
        </div>

        <!-- Key considerations for TS factors -->
        <div class="card" style="margin-bottom: 12px;">
          <div class="card-title">Time-Series Considerations</div>
          <ul style="font-size: 12px; color: var(--text2); margin: 0; padding-left: 18px; line-height: 1.8;">
            <li><strong>Autocorrelation:</strong> Highly persistent factors may overstate IC due to serial correlation</li>
            <li><strong>Stationarity:</strong> Factor values should be stable over time for reliable backtesting</li>
            <li><strong>Regime Sensitivity:</strong> Performance may vary across market regimes (bull/bear)</li>
            <li><strong>Lookback Window:</strong> Rolling window length affects signal frequency and turnover</li>
          </ul>
        </div>
      </template>

      <!-- ═══ Top Factor Comparison ═══ -->
      <div id="sec-comparison" class="section-title">Top Factors Comparison</div>
      <div v-if="topFactors.length" class="card card-table">
        <div class="card-header-row">
          <span class="card-title">Similar factors ranked by |IC|</span>
          <span class="card-title">{{ result.category || 'All' }} category</span>
        </div>
        <table class="af stat-table comparison-table">
          <thead>
            <tr>
              <th>Rank</th>
              <th>Factor</th>
              <th>|IC| Mean</th>
              <th>IC IR</th>
              <th>Hit Rate</th>
              <th>Score</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(f, i) in topFactors" :key="f.factor_name"
                :class="{ 'current-factor': f.factor_name === factorName }">
              <td class="mono rank-cell">{{ i + 1 }}</td>
              <td class="mono factor-link" @click="selectFactor(f.factor_name)" style="cursor:pointer">{{ f.factor_name }}</td>
              <td class="mono ic-cell" :class="icClass(f.ic_mean || 0)">{{ f.ic_mean != null ? fmtPct(f.ic_mean) : '—' }}</td>
              <td class="mono">{{ f.ic_ir != null ? f.ic_ir.toFixed(2) : '—' }}</td>
              <td class="mono">{{ f.ic_positive_ratio != null ? (f.ic_positive_ratio * 100).toFixed(0) + '%' : '—' }}</td>
              <td class="mono score-cell">{{ f.quality_score != null ? f.quality_score.toFixed(1) : '—' }}</td>
              <td><button class="btn btn-xs" @click="selectFactor(f.factor_name)">Analyze</button></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else class="card"><div class="empty">Loading top factors...</div></div>

      <!-- ═══ Research Notes ═══ -->
      <div id="sec-notes" class="section-title" style="cursor: pointer" @click="showNotes = !showNotes">
        📝 Research Notes <span style="font-weight: normal; text-transform: none; font-size: 11px;">({{ notes.length }}) {{ showNotes ? '▲' : '▼' }}</span>
      </div>
      <template v-if="showNotes">
        <div class="card" style="margin-bottom: 12px;">
          <textarea v-model="newNoteText" class="note-textarea" placeholder="Write research notes for this factor..."></textarea>
          <div style="display: flex; gap: 8px; margin-top: 6px;">
            <input v-model="newNoteTags" class="note-tag-input" placeholder="Tags (comma separated)" />
            <button class="btn btn-xs btn-primary" :disabled="noteSubmitting || !newNoteText.trim()" @click="saveNote">{{ noteSubmitting ? 'Saving...' : 'Save Note' }}</button>
          </div>
        </div>
        <div v-for="note in notes" :key="note.id" class="card note-card">
          <div class="note-header">
            <span class="note-date">{{ note.created_at?.slice(0, 16).replace('T', ' ') || '' }}</span>
            <div style="display: flex; gap: 4px; align-items: center;">
              <span v-if="note.tags?.length" class="note-tags">{{ note.tags.join(', ') }}</span>
              <button class="btn btn-xs btn-danger" @click="deleteNote(note.id)" title="Delete note">×</button>
            </div>
          </div>
          <div class="note-body">{{ note.notes }}</div>
          <div v-if="note.ic_mean != null || note.sharpe" class="note-metrics">
            <span v-if="note.ic_mean != null">IC: {{ (note.ic_mean * 100).toFixed(2) }}%</span>
            <span v-if="note.ic_ir != null">· IR: {{ note.ic_ir.toFixed(2) }}</span>
            <span v-if="note.sharpe">· Sharpe: {{ note.sharpe.toFixed(2) }}</span>
            <span v-if="note.annual_return != null">· Ann: {{ (note.annual_return * 100).toFixed(2) }}%</span>
          </div>
        </div>
        <div v-if="!notes.length" class="card"><div class="empty">No notes yet. Write your first research note above.</div></div>
      </template>
      </div> <!-- End More tab -->
    </template>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; font-family: var(--mono); }
.back-btn { background: none; border: none; color: var(--text2); cursor: pointer; font-size: 12px; padding: 0; }
.back-btn:hover { color: var(--text); }
.switch-hint { font-size: 10px; color: var(--text2); font-weight: normal; font-family: sans-serif; }
.lib-tag { font-size: 11px; color: var(--text2); background: var(--hover); padding: 2px 8px; border-radius: 4px; }
.btn-pool-gen { background: rgba(5,150,105,0.15); color: #059669; border: 1px solid #059669; }
.btn-pool-gen:hover { background: #059669; color: white; }
.btn-analyze { background: rgba(59,130,246,0.15); color: #3b82f6; border: 1px solid #3b82f6; }
.btn-analyze:hover { background: #3b82f6; color: white; }
.btn-analyze:disabled { opacity: 0.5; cursor: not-allowed; }

/* TOC Sidebar */
.toc-sidebar {
  position: fixed; right: 16px; top: 140px; z-index: 50;
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 10px 12px; width: 140px;
  box-shadow: 0 4px 16px rgba(0,0,0,0.3);
  opacity: 0; transform: translateX(20px); transition: all 0.2s;
  pointer-events: none; max-height: calc(100vh - 160px); overflow-y: auto;
}
.toc-sidebar.visible { opacity: 1; transform: translateX(0); pointer-events: all; }
.toc-title { font-size: 9px; text-transform: uppercase; color: var(--text2); font-weight: 700; letter-spacing: 0.05em; margin-bottom: 6px; }
.toc-item {
  font-size: 10px; padding: 3px 6px; border-radius: 3px; cursor: pointer;
  color: var(--text2); transition: all 0.1s; line-height: 1.4;
}
.toc-item:hover { background: var(--hover); color: var(--text); }
.toc-item.active { color: var(--primary); background: rgba(64,158,255,0.08); font-weight: 600; }

/* Settings Panel (collapsible) */
.settings-panel {
  display: flex; flex-direction: column; gap: 6px;
  padding: 10px 14px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
  margin-bottom: 16px;
}
.settings-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.settings-row label { font-size: 11px; color: var(--text2); min-width: auto; }
.settings-row select, .settings-row input { padding: 4px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 11px; }
.settings-row input[type="date"] { padding: 3px 6px; }

.btn-settings { background: transparent; border: 1px solid var(--border); color: var(--text2); }
.btn-settings:hover { border-color: var(--primary); color: var(--primary); }
.btn-settings.active { background: var(--primary); color: white; border-color: var(--primary); }

.neut-btn { padding: 3px 10px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text2); font-size: 11px; cursor: pointer; transition: all 0.15s; }
.neut-btn:hover { border-color: #3b82f6; color: var(--text); }
.neut-btn.active { background: #3b82f6; border-color: #3b82f6; color: white; }

/* Factor Switcher */
.switcher-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.5); display: flex; align-items: flex-start; justify-content: center; z-index: 200; padding-top: 60px; }
.switcher-modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); width: 420px; max-height: 70vh; overflow: hidden; box-shadow: 0 8px 32px rgba(0,0,0,0.4); }
.switcher-input { width: 100%; padding: 10px 14px; border: none; border-bottom: 1px solid var(--border); background: var(--card); color: var(--text); font-size: 14px; box-sizing: border-box; }
.switcher-input:focus { outline: none; }
.switcher-list { max-height: 55vh; overflow-y: auto; }
.switcher-item { display: flex; justify-content: space-between; align-items: center; padding: 6px 14px; cursor: pointer; font-size: 12px; }
.switcher-item:hover { background: var(--hover); }
.switcher-item.active { background: var(--selected-bg); border-left: 3px solid var(--primary); }
.switcher-name { font-weight: 500; font-family: var(--mono); max-width: 280px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.switcher-ic { font-size: 11px; font-family: var(--mono); min-width: 60px; text-align: right; }
.switcher-empty { text-align: center; padding: 20px; color: var(--text2); }

.section-title {
  font-size: 13px; font-weight: 600; color: var(--text2);
  text-transform: uppercase; letter-spacing: 0.04em;
  margin: 20px 0 10px; padding-bottom: 6px;
  border-bottom: 1px solid var(--border);
}
.section-title-with-action {
  display: flex; align-items: center; justify-content: space-between;
  gap: 8px; flex-wrap: wrap;
}
.btn-export { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.btn-export:hover { background: #555; }
.btn-export:disabled { opacity: 0.3; cursor: not-allowed; }

.summary-bar {
  display: flex; align-items: center; justify-content: space-between;
  padding: 10px 16px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
}
.summary-metric-bar { margin-bottom: 12px; }
.summary-factor { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.summary-name { font-size: 14px; font-weight: 600; font-family: var(--mono); }
.summary-badge { font-size: 11px; padding: 1px 6px; border-radius: 4px; background: var(--hover); color: var(--text2); }
.summary-coverage { font-size: 11px; color: var(--text2); }
.summary-metrics { display: flex; align-items: center; gap: 20px; }
.summary-item { display: flex; flex-direction: column; align-items: center; }
.summary-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.summary-val { font-size: 14px; font-weight: 600; }
.summary-val.neg { color: var(--red); }
.formula-btn {
  padding: 2px 8px; font-size: 10px; border: 1px solid var(--border);
  border-radius: 4px; background: var(--bg); color: var(--text2); cursor: pointer;
}
.formula-btn:hover { background: var(--hover); }
.formula-inline {
  font-size: 11px; color: var(--text2); padding: 8px 16px; margin-top: 8px;
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
  white-space: pre-wrap; line-height: 1.6;
}

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-title { font-size: 10px; text-transform: uppercase; color: var(--text2); font-weight: 600; margin-bottom: 10px; }
.card-chart { min-height: 0; margin-bottom: 12px; }
.card-table { padding: 10px; }
.card-header-row { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.trend-badge { font-size: 10px; padding: 2px 8px; border-radius: 10px; font-weight: 600; }
.trend-improving { background: #dcfce7; color: #15803d; }
.trend-decaying { background: #fee2e2; color: #991b1b; }
.trend-stable { background: #fef3c7; color: #92400e; }
.trend-unknown, .trend-insufficient_data { background: var(--hover); color: var(--text2); }

.grid { display: grid; gap: 12px; margin-bottom: 12px; }
.grid-3 { grid-template-columns: repeat(3, 1fr); }
.grid-2 { grid-template-columns: repeat(2, 1fr); }
@media (max-width: 1100px) { .grid-3 { grid-template-columns: repeat(2, 1fr); } }
@media (max-width: 800px) { .grid-3, .grid-2 { grid-template-columns: 1fr; } }

.stat-table td { padding: 4px 8px; }
.stat-table td.label { color: var(--text2); font-size: 11px; width: 120px; }

.histogram { display: flex; flex-direction: column; gap: 2px; }
.hist-bar-row { display: flex; align-items: center; gap: 6px; }
.hist-label { font-size: 10px; color: var(--text2); font-family: var(--mono); min-width: 65px; text-align: right; }
.hist-bar-track { flex: 1; height: 14px; background: var(--bg); border-radius: 2px; overflow: hidden; }
.hist-bar-fill { height: 100%; background: var(--primary); border-radius: 2px; }
.hist-count { font-size: 10px; color: var(--text2); min-width: 20px; }

.heatmap { display: flex; flex-direction: column; gap: 3px; }
.heatmap-row { display: flex; align-items: center; gap: 6px; }
.heatmap-label { font-size: 9px; color: var(--text2); font-family: var(--mono); min-width: 100px; text-align: right; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.heatmap-bar-track { flex: 1; height: 16px; background: var(--bg); border-radius: 2px; overflow: hidden; }
.heatmap-bar-fill { height: 100%; border-radius: 2px; transition: width 0.3s; }
.heatmap-value { font-size: 10px; font-family: var(--mono); min-width: 42px; text-align: right; }

/* Factor type badges */
.type-badge { font-size: 11px; padding: 2px 8px; border-radius: 4px; font-weight: 600; }
.type-time_series { background: rgba(59,130,246,0.2); color: #60a5fa; }
.type-cross_sectional { background: rgba(168,85,247,0.2); color: #c084fc; }
.type-hybrid { background: rgba(245,158,11,0.2); color: #fbbf24; }

.positive { color: var(--green); font-weight: 500; }
.negative { color: var(--red); font-weight: 500; }
.score-good { color: var(--green); }
.score-ok { color: var(--amber); }
.score-weak { color: var(--red); }

.error-banner { background: #fef2f2; color: #dc2626; padding: 10px 14px; border-radius: 8px; margin-bottom: 16px; font-size: 13px; }
.loading { text-align: center; color: var(--text2); padding: 30px; }
.placeholder { text-align: center; color: var(--text2); padding: 20px; font-size: 12px; }

/* Top Factor Comparison */
.comparison-table { width: 100%; border-collapse: collapse; font-size: 11px; }
.comparison-table th { text-align: left; padding: 6px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.comparison-table td { padding: 5px 8px; border-bottom: 1px solid var(--border); }
.comparison-table tr.current-factor { background: var(--selected-bg); }
.comparison-table tr:hover { background: var(--hover); }
.rank-cell { text-align: center; width: 40px; }
.factor-link { color: var(--primary); }
.ic-cell { text-align: right; }
.score-cell { text-align: center; font-weight: 600; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.btn-xs:hover { opacity: 0.85; }

/* Notes */
.note-textarea { width: 100%; min-height: 60px; padding: 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; resize: vertical; box-sizing: border-box; }
.note-tag-input { flex: 1; padding: 4px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 11px; }
.note-card { margin-bottom: 6px; }
.note-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; }
.note-date { font-size: 10px; color: var(--text2); font-family: var(--mono); }
.note-tags { font-size: 9px; color: var(--primary); }
.note-body { font-size: 12px; color: var(--text); line-height: 1.5; white-space: pre-wrap; }
.note-metrics { margin-top: 6px; font-size: 10px; color: var(--text2); font-family: var(--mono); }

/* Tab Bar */
.analysis-tabs { display: flex; gap: 4px; margin-bottom: 16px; border-bottom: 1px solid var(--border); padding-bottom: 0; }
.analysis-tab {
  padding: 8px 16px; border: 1px solid var(--border); border-bottom: none;
  border-radius: 6px 6px 0 0; background: var(--card); color: var(--text2);
  cursor: pointer; font-size: 12px; transition: all 0.15s;
}
.analysis-tab:hover:not(.active) { background: var(--hover); color: var(--text); }
.analysis-tab.active { background: var(--primary); color: white; border-color: var(--primary); font-weight: 600; }
</style>
