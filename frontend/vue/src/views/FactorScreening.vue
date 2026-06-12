<script setup lang="ts">
/**
 * Factor Screening — filter, rank, and select factors for downstream research.
 * Provides multi-metric threshold filtering, composite scoring, batch selection,
 * batch backtest, CSV export, and favorite factors.
 */
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { factorsApi, factorBacktestApi, filterPresetsApi, favoritesApi, factorPoolsApi } from '@/services/factors'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'
import Pagination from '@/components/Pagination.vue'
import BatchActionBar from '@/components/BatchActionBar.vue'

// Toast for batch operations
function showToast(msg: string, type: 'success' | 'error' | 'info' = 'success') {
  if (typeof window !== 'undefined' && (window as any).showToast) {
    (window as any).showToast(msg, type)
  }
}

const router = useRouter()
const route = useRoute()

interface ScreeningFactor {
  factor_name: string
  factor_id: string
  category: string
  description: string
  status: string
  source: string
  factor_type: string  // 'time_series' | 'cross_sectional' | 'hybrid'
  ic_mean: number | null
  ic_std: number | null
  ic_ir: number | null
  ic_positive_ratio: number | null
  symbol_count: number | null
  date_count: number | null
  computed_at: string | null
  // Backtest metrics (populated on demand)
  ls_annualized?: number
  ls_sharpe?: number
  bt_score?: number
}

const factors = ref<ScreeningFactor[]>([])
const loading = ref(false)
const searchQuery = ref('')
const selectedFactors = ref<Set<string>>(new Set())

// Filters
const stockPool = ref('')
const pools = ref<any[]>([])
const minAbsIC = ref(0)
const minIR = ref(0)
const minHitRate = ref(0)
const selectedCategories = ref<Set<string>>(new Set())
const statusFilter = ref<'all' | 'active' | 'inactive'>('active')
const sortBy = ref<'score' | 'ic' | 'ir' | 'hitrate'>('score')
const showBacktestCols = ref(false)
const showFavoritesOnly = ref(false)

// Factor type filter
const factorTypeFilter = ref<'all' | 'time_series' | 'cross_sectional'>('all')

// ── Pagination ──
const currentPage = ref(1)
const pageSize = ref(20)
const paginated = computed(() => {
  const start = (currentPage.value - 1) * pageSize.value
  return filtered.value.slice(start, start + pageSize.value)
})

// ── Filter Presets ──
const presets = ref<Array<{ id: string; name: string; filters: Record<string, any> }>>([])
const showSavePreset = ref(false)
const presetName = ref('')
const presetError = ref('')
const presetSubmitting = ref(false)

async function loadPresets() {
  try {
    const resp = await filterPresetsApi.list() as any
    presets.value = (resp.presets || []).map((p: any) => ({ id: p.id, name: p.name, filters: JSON.parse(p.filters || '{}') }))
  } catch(_e) { presets.value = [] }
}

function saveCurrentAsPreset() {
  showSavePreset.value = true
  presetName.value = ''
  presetError.value = ''
}

async function confirmSavePreset() {
  if (!presetName.value.trim()) { presetError.value = 'Name is required'; return }
  presetSubmitting.value = true; presetError.value = ''
  try {
    const filters = {
      stockPool: stockPool.value, minAbsIC: minAbsIC.value, minIR: minIR.value,
      minHitRate: minHitRate.value, sortBy: sortBy.value, statusFilter: statusFilter.value,
      categories: [...selectedCategories.value],
    }
    await filterPresetsApi.create({ name: presetName.value.trim(), filters })
    showSavePreset.value = false
    await loadPresets()
  } catch (e: any) {
    presetError.value = e?.response?.data?.detail || 'Failed to save preset'
  } finally { presetSubmitting.value = false }
}

function applyPreset(preset: typeof presets.value[0]) {
  const f = preset.filters
  if (f.stockPool != null) stockPool.value = f.stockPool
  if (f.minAbsIC != null) minAbsIC.value = f.minAbsIC
  if (f.minIR != null) minIR.value = f.minIR
  if (f.minHitRate != null) minHitRate.value = f.minHitRate
  if (f.sortBy != null) sortBy.value = f.sortBy
  if (f.statusFilter != null) statusFilter.value = f.statusFilter
  if (f.categories) selectedCategories.value = new Set(f.categories)
}

async function deletePreset(id: string) {
  try { await filterPresetsApi.delete(id); await loadPresets() } catch(_e) { /* ignore */ }
}

// ── Confirm Dialog ──
const confirmState = ref({ visible: false, title: '', message: '', confirmText: '', danger: false })
const pendingAction = ref<(() => void) | null>(null)

function showConfirm(title: string, message: string, action: () => void, opts?: { confirmText?: string; danger?: boolean }) {
  confirmState.value = { visible: true, title, message, confirmText: opts?.confirmText || 'Confirm', danger: opts?.danger || false }
  pendingAction.value = action
}
function handleConfirm() { pendingAction.value?.(); pendingAction.value = null }
function handleCancel() { pendingAction.value = null }

// ── Favorites (PostgreSQL-backed with localStorage fallback) ──
const favorites = ref<Set<string>>(new Set())

async function loadFavorites() {
  // Try backend first
  try {
    const resp = await favoritesApi.list() as any
    const favs = resp.favorites || []
    if (favs.length > 0) {
      favorites.value = new Set(favs)
      return
    }
  } catch(_e) { /* backend not ready, fallback */ }
  // Fallback to localStorage
  try {
    const raw = localStorage.getItem('af-factor-favorites')
    if (raw) favorites.value = new Set(JSON.parse(raw))
  } catch(_e) { /* ignore */ }
}

async function saveFavorites() {
  // Keep localStorage as local cache
  try { localStorage.setItem('af-factor-favorites', JSON.stringify([...favorites.value])) } catch(_e) { /* ignore */ }
}

async function toggleFavorite(name: string) {
  const isFav = favorites.value.has(name)
  if (isFav) {
    favorites.value.delete(name)
    try { await favoritesApi.remove(name) } catch(_e) { /* ignore */ }
  } else {
    favorites.value.add(name)
    try { await favoritesApi.add(name) } catch(_e) { /* ignore */ }
  }
  saveFavorites()
}

// ── Batch Backtest ──
const btLoading = ref(false)
const btHasRun = ref(false)
const STORAGE_BT = 'af-screening-backtest'

function loadBtCache() {
  try {
    const raw = localStorage.getItem(STORAGE_BT)
    if (raw) {
      const data = JSON.parse(raw)
      // Expire after 24 hours
      if (Date.now() - data.ts < 24 * 60 * 60 * 1000) {
        factors.value.forEach(f => {
          const cached = data.results?.find((r: any) => r.factor_name === f.factor_name)
          if (cached) {
            f.ls_annualized = cached.ls_annualized
            f.ls_sharpe = cached.ls_sharpe
            f.bt_score = cached.score
          }
        })
        btHasRun.value = true
        showBacktestCols.value = true
      }
    }
  } catch(_e) { /* ignore */ }
}

async function runBatchBacktest() {
  btLoading.value = true
  try {
    const resp = await factorBacktestApi.batch({
      stock_pool: stockPool.value || undefined,
    }) as any
    const results = (resp as any).results || []
    factors.value.forEach(f => {
      const bt = results.find((r: any) => r.factor_name === f.factor_name)
      if (bt) {
        f.ls_annualized = bt.ls_annualized
        f.ls_sharpe = bt.ls_sharpe
        f.bt_score = bt.score
      }
    })
    localStorage.setItem(STORAGE_BT, JSON.stringify({ ts: Date.now(), results }))
    btHasRun.value = true
    showBacktestCols.value = true
  } catch (e: any) {
    alert('Batch backtest failed: ' + (e?.response?.data?.detail || e.message))
  } finally { btLoading.value = false }
}

// ── Categories ──
const allCategories = computed(() => {
  const cats = new Set(factors.value.map(f => f.category))
  return [...cats].sort()
})

function toggleCategory(cat: string) {
  if (selectedCategories.value.has(cat)) selectedCategories.value.delete(cat)
  else selectedCategories.value.add(cat)
}

function toggleAllCategories() {
  if (selectedCategories.value.size === allCategories.value.length) selectedCategories.value.clear()
  else allCategories.value.forEach(c => selectedCategories.value.add(c))
}

// ── Scoring (fixed: removed hardcoded monotonicity, redistributed weights) ──
// icScore(35) + irScore(30) + tScore(20) + posScore(15) = 100
function computeScore(f: ScreeningFactor): number {
  const icAbs = Math.abs(f.ic_mean ?? 0)
  const ir = Math.abs(f.ic_ir ?? 0)
  const tStat = Math.abs((f.ic_mean ?? 0) / ((f.ic_std ?? 0) / Math.sqrt(f.date_count ?? 1) + 1e-8))
  const icPos = f.ic_positive_ratio ?? 0

  const icScore = Math.min(icAbs / 0.05, 1.0) * 35
  const irScore = Math.min(ir / 0.5, 1.0) * 30
  const tScore = Math.min(tStat / 5.0, 1.0) * 20
  const posScore = icPos * 15
  return Math.round((icScore + irScore + tScore + posScore) * 10) / 10
}

// ── Filtering ──
const filtered = computed(() => {
  let items = [...factors.value]

  if (factorTypeFilter.value !== 'all') items = items.filter(f => f.factor_type === factorTypeFilter.value)
  if (showFavoritesOnly.value) items = items.filter(f => favorites.value.has(f.factor_name))
  if (statusFilter.value !== 'all') items = items.filter(f => f.status === statusFilter.value)
  if (selectedCategories.value.size > 0) items = items.filter(f => selectedCategories.value.has(f.category))
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    items = items.filter(f => f.factor_name.toLowerCase().includes(q) || f.category.toLowerCase().includes(q) || f.description.toLowerCase().includes(q))
  }
  items = items.filter(f => {
    if (f.ic_mean == null) return false
    return Math.abs(f.ic_mean) >= minAbsIC.value
  })
  items = items.filter(f => {
    if (f.ic_ir == null) return false
    return Math.abs(f.ic_ir) >= minIR.value
  })
  items = items.filter(f => {
    if (f.ic_positive_ratio == null) return false
    return f.ic_positive_ratio >= minHitRate.value / 100
  })

  // Sort
  items.sort((a, b) => {
    if (sortBy.value === 'ic') return (Math.abs(b.ic_mean ?? 0) - Math.abs(a.ic_mean ?? 0))
    if (sortBy.value === 'ir') return (Math.abs(b.ic_ir ?? 0) - Math.abs(a.ic_ir ?? 0))
    if (sortBy.value === 'hitrate') return ((b.ic_positive_ratio ?? 0) - (a.ic_positive_ratio ?? 0))
    return computeScore(b) - computeScore(a)
  })

  return items
})

// Factors without IC data (for helpful banner)
const noIcFactors = computed(() =>
  factors.value.filter(f => f.ic_mean == null)
)

function toggleFactor(name: string) {
  if (selectedFactors.value.has(name)) selectedFactors.value.delete(name)
  else if (selectedFactors.value.size < 50) selectedFactors.value.add(name)
}

function selectAllFiltered() {
  const remaining = 50 - selectedFactors.value.size
  filtered.value.slice(0, remaining).forEach(f => selectedFactors.value.add(f.factor_name))
}

function clearSelection() { selectedFactors.value.clear() }

function confirmDeleteSelected() {
  if (selectedFactors.value.size === 0) return
  showConfirm('Delete Selected', `Delete ${selectedFactors.value.size} selected factors?\nThis will remove all factor values, IC metrics, and cache data.`, async () => {
    let count = 0
    for (const fname of [...selectedFactors.value]) {
      try { await factorsApi.delete(fname); count++ } catch(_e) { /* continue */ }
    }
    selectedFactors.value.clear()
    await loadFactors()
    showToast(`${count} factors deleted`, 'success')
  }, { confirmText: 'Delete', danger: true })
}

function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function fmtNum(v: number | null, d = 2) { return v != null ? v.toFixed(d) : '—' }
function icClass(v: number | null) { if (v == null) return ''; return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : '' }
function scoreClass(v: number) { if (v >= 70) return 'positive'; if (v >= 40) return ''; return 'negative' }

// ── Export CSV ──
function exportToCSV() {
  const items = filtered.value
  if (!items.length) return
  const headers = ['Factor', 'Category', 'IC Mean', 'IC IR', 'Hit Rate', 'Score', 'Source', 'Status']
  const rows = items.map(f => [
    f.factor_name, f.category,
    f.ic_mean != null ? (f.ic_mean * 100).toFixed(2) + '%' : '',
    f.ic_ir != null ? f.ic_ir.toFixed(2) : '',
    f.ic_positive_ratio != null ? (f.ic_positive_ratio * 100).toFixed(1) + '%' : '',
    computeScore(f).toFixed(1),
    f.source, f.status,
  ])
  // Add backtest columns if available
  if (showBacktestCols.value) {
    headers.push('LS Annual', 'LS Sharpe', 'BT Score')
    rows.forEach((row, i) => {
      row.push(
        items[i].ls_annualized != null ? (items[i].ls_annualized! * 100).toFixed(2) + '%' : '',
        items[i].ls_sharpe != null ? items[i].ls_sharpe!.toFixed(2) : '',
        items[i].bt_score != null ? items[i].bt_score!.toFixed(0) : '',
      )
    })
  }
  const csv = [headers, ...rows].map(r => r.map(c => `"${c}"`).join(',')).join('\n')
  const blob = new Blob([csv], { type: 'text/csv' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = `factor-screening-${new Date().toISOString().slice(0, 10)}.csv`
  a.click(); URL.revokeObjectURL(url)
}

// ── Load ──
async function loadFactors() {
  loading.value = true
  try {
    const typeParam = factorTypeFilter.value === 'all' ? undefined : factorTypeFilter.value
    const resp = await factorsApi.listFactorsWithIC(stockPool.value || undefined) as any
    factors.value = (resp.factors || []).map((f: any) => ({
      ...f,
      factor_type: f.factor_type || 'time_series',
      ic_mean: f.ic_mean, ic_ir: f.ic_ir, ic_positive_ratio: f.ic_positive_ratio,
    }))
    // Restore backtest data if cached
    if (btHasRun.value) loadBtCache()
  } catch (e) { console.error('Failed to load factors:', e) }
  finally { loading.value = false }
}

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch(_e) { pools.value = [] }
}

// ── Factor Sets (unified pools)
const factorSets = ref<any[]>([])

async function loadFactorSets() {
  try {
    const resp = await factorPoolsApi.list() as any
    factorSets.value = (resp.pools || []).slice(0, 20)
  } catch(_e) { factorSets.value = [] }
}

async function loadFactorSet(set: any) {
  try {
    const resp = await factorPoolsApi.get(set.id) as any
    const names = resp.factor_names || []
    if (names.length > 0) {
      selectedFactors.value = new Set(names)
    }
  } catch(_e) { /* ignored */ }
}

async function deleteFactorSet(id: string) {
  if (!confirm('Delete this factor set?')) return
  try {
    await factorPoolsApi.delete(id)
    await loadFactorSets()
  } catch(_e) { /* ignored */ }
}

onMounted(async () => {
  // Restore filters from URL query params
  if (route.query.minAbsIC) minAbsIC.value = Number(route.query.minAbsIC)
  if (route.query.minIR) minIR.value = Number(route.query.minIR)
  if (route.query.minHitRate) minHitRate.value = Number(route.query.minHitRate)
  if (route.query.sortBy) sortBy.value = route.query.sortBy as typeof sortBy.value
  if (route.query.category) selectedCategories.value = new Set((route.query.category as string).split(','))
  if (route.query.factorType) {
    const ft = route.query.factorType as string
    if (ft === 'time_series' || ft === 'cross_sectional') factorTypeFilter.value = ft
  }
  await loadPools()
  await loadFactors()
  await loadPresets()
  loadFavorites()
  loadBtCache()
  loadFactorSets()

  // Close analyze dropdown on outside click
  document.addEventListener('click', (e) => {
    const wrap = document.querySelector('.dropdown-wrap')
    if (wrap && !wrap.contains(e.target as Node)) {
      showAnalyzeMenu.value = false
    }
  })
})

// Sync filter changes to URL (replace, not push, to avoid history bloat)
watch([minAbsIC, minIR, minHitRate, sortBy, selectedCategories, factorTypeFilter], () => {
  const q: Record<string, string> = {}
  if (minAbsIC.value > 0) q.minAbsIC = String(minAbsIC.value)
  if (minIR.value > 0) q.minIR = String(minIR.value)
  if (minHitRate.value > 0) q.minHitRate = String(minHitRate.value)
  if (sortBy.value !== 'score') q.sortBy = sortBy.value
  if (selectedCategories.value.size > 0) q.category = [...selectedCategories.value].join(',')
  if (factorTypeFilter.value !== 'all') q.factorType = factorTypeFilter.value
  router.replace({ query: { ...router.currentRoute.value.query, ...q } })
}, { deep: true })

function goToWorkbench() {
  if (selectedFactors.value.size < 1) {
    showConfirm('Select Factors', 'Select at least 1 factor for deep analysis.', () => {}, { confirmText: 'OK' })
    return
  }
  router.push({ path: '/factor-comparison', query: { factors: [...selectedFactors.value].join(',') } })
}

function goToCorrelation() {
  if (selectedFactors.value.size < 2) {
    showConfirm('Select Factors', 'Select at least 2 factors for correlation analysis.', () => {}, { confirmText: 'OK' })
    return
  }
  router.push({ path: '/factor-correlation', query: { factors: [...selectedFactors.value].join(',') } })
}

// ── Save Selected Factors to Pool ──
const showSavePool = ref(false)
const poolFormName = ref('')
const poolFormDesc = ref('')
const poolSaving = ref(false)
const poolError = ref('')
const poolSuccess = ref(false)

async function saveToPool() {
  if (selectedFactors.value.size === 0) return
  poolFormName.value = `${selectedFactors.value.size}-Factor Pool`
  poolFormDesc.value = ''
  poolError.value = ''
  poolSuccess.value = false
  showSavePool.value = true
}

async function confirmSavePool() {
  if (!poolFormName.value.trim()) { poolError.value = 'Name is required'; return }
  poolSaving.value = true
  poolError.value = ''
  try {
    await factorsApi.savePool({
      name: poolFormName.value.trim(),
      description: poolFormDesc.value || undefined,
    })
    poolSuccess.value = true
    setTimeout(() => { showSavePool.value = false }, 1200)
  } catch (e: any) {
    poolError.value = e?.response?.data?.detail || 'Failed to save pool'
  } finally { poolSaving.value = false }
}

const stats = computed(() => ({
  total: factors.value.length,
  withIC: factors.value.filter(f => f.ic_mean != null).length,
  filtered: filtered.value.length,
  selected: selectedFactors.value.size,
  favorites: favorites.value.size,
}))

// ── Analysis Dropdown — Unified multi-factor analysis entry point ──
const showAnalyzeMenu = ref(false)
const focusedAnalysisIndex = ref(-1)

function goToAnalysis(path: string, minFactors: number) {
  if (selectedFactors.value.size < minFactors) {
    alert(`Select at least ${minFactors} factor${minFactors > 1 ? 's' : ''} for this analysis`)
    return
  }
  router.push({ path, query: { factors: [...selectedFactors.value].join(',') } })
  showAnalyzeMenu.value = false
  focusedAnalysisIndex.value = -1
}

function goToSingleFactorAnalysis(page: string) {
  if (selectedFactors.value.size < 1) {
    alert('Select at least 1 factor')
    return
  }
  const first = [...selectedFactors.value][0]
  router.push({ path: page, query: { factor: first } })
  showAnalyzeMenu.value = false
  focusedAnalysisIndex.value = -1
}

function handleAnalysisKeydown(e: KeyboardEvent) {
  if (!showAnalyzeMenu.value) return
  const items = filteredAnalysisItems.value.flatMap(s => s.items)
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    focusedAnalysisIndex.value = (focusedAnalysisIndex.value + 1) % items.length
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    focusedAnalysisIndex.value = focusedAnalysisIndex.value <= 0 ? items.length - 1 : focusedAnalysisIndex.value - 1
  } else if (e.key === 'Enter' && focusedAnalysisIndex.value >= 0) {
    e.preventDefault()
    const item = items[focusedAnalysisIndex.value]
    if (item.min === 1) goToSingleFactorAnalysis(item.path)
    else goToAnalysis(item.path, item.min)
  } else if (e.key === 'Escape') {
    showAnalyzeMenu.value = false
    focusedAnalysisIndex.value = -1
  }
}

function isItemFlatIndex(sectionItems: any[], idx: number): number {
  let flatIdx = 0
  for (const section of filteredAnalysisItems.value) {
    if (section === (sectionItems as any).__ob__?.value || section.items === sectionItems) {
      return flatIdx + idx
    }
    flatIdx += section.items.length
  }
  return -1
}

function isItemFocused(sectionItems: any[], idx: number): boolean {
  // Simple approach: flatten and compare
  const flatItems = filteredAnalysisItems.value.flatMap(s => s.items)
  const current = sectionItems[idx]
  return flatItems.indexOf(current) === focusedAnalysisIndex.value
}

// Analysis categories with icons, min factors, and description
const analysisSections = [
  {
    label: 'Comparison',
    items: [
      { label: '📈 Factor Comparison', path: '/factor-comparison', min: 2, desc: 'IC/NAV overlay comparison' },
      { label: '🔗 Correlation Matrix', path: '/factor-correlation', min: 2, desc: 'Detect redundant factors' },
    ],
  },
  {
    label: 'Regression',
    items: [
      { label: '🔬 Fama-MacBeth', path: '/fama-macbeth', min: 2, desc: 'Cross-sectional regression' },
      { label: '📊 Factor Attribution', path: '/factor-attribution', min: 2, desc: 'Return decomposition' },
    ],
  },
  {
    label: 'Optimization',
    items: [
      { label: '⚖️ Weight Optimization', path: '/weight-optimization', min: 2, desc: 'Portfolio weight search' },
      { label: '📋 Group Backtest', path: '/factor-group-backtest', min: 1, desc: 'Multi-factor backtest' },
      { label: '🔗 Factor Combination', path: '/factor-combination', min: 1, desc: 'Build composite strategy' },
    ],
  },
  {
    label: 'Stability',
    items: [
      { label: '📉 Rolling IC', path: '/rolling-ic', min: 1, desc: 'IC stability over time' },
      { label: '🌡️ Market Regime', path: '/factor-regime-analysis', min: 1, desc: 'Bull/bear sensitivity' },
      { label: '🧪 Factor Testing', path: '/factor-testing', min: 1, desc: 'Batch IC evaluation' },
    ],
  },
  {
    label: 'Risk & Stats',
    items: [
      { label: '🛡️ Risk Analysis', path: '/factor-risk', min: 1, desc: 'Costs/WF/VaR/metrics' },
      { label: '📊 Statistical Tests', path: '/factor-stats', min: 1, desc: 'P-value / multiple testing' },
    ],
  },
]

// Flatten for quick search
const allAnalysisItems = computed(() =>
  analysisSections.flatMap(s => s.items.map(i => ({ ...i, section: s.label })))
)
const analysisSearch = ref('')
const filteredAnalysisItems = computed(() => {
  if (!analysisSearch.value) return analysisSections
  const q = analysisSearch.value.toLowerCase()
  return analysisSections.map(s => ({
    ...s,
    items: s.items.filter(i => i.label.toLowerCase().includes(q) || i.desc.toLowerCase().includes(q) || s.label.toLowerCase().includes(q)),
  })).filter(s => s.items.length > 0)
})
</script>

<template>
  <div class="screening-page">
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Factor Screening</h2>
        <span class="stats">{{ stats.filtered }} / {{ stats.total }} factors</span>
        <span v-if="btHasRun" class="stats">· Backtest cached</span>
      </div>
      <div class="header-actions">
        <!-- Analyze Dropdown — unified multi-factor analysis entry point -->
        <div class="dropdown-wrap">
          <button class="btn btn-sm btn-primary" :disabled="selectedFactors.size === 0" @click="showAnalyzeMenu = !showAnalyzeMenu">
            📊 Analyze ({{ selectedFactors.size }}) ▾
          </button>
          <div v-if="showAnalyzeMenu" class="analyze-dropdown" @click.stop @keydown="handleAnalysisKeydown" tabindex="0">
            <!-- Search -->
            <div class="dropdown-search">
              <input v-model="analysisSearch" class="dropdown-search-input" placeholder="Search analysis type..." @keydown="handleAnalysisKeydown" />
            </div>

            <div v-for="section in filteredAnalysisItems" :key="section.label" class="dropdown-section">
              <span class="dropdown-section-label">{{ section.label }}</span>
              <button v-for="(item, ii) in section.items" :key="item.path"
                      class="dropdown-item"
                      :class="{ focused: isItemFocused(section.items, ii) }"
                      @click="item.min === 1 ? goToSingleFactorAnalysis(item.path) : goToAnalysis(item.path, item.min)">
                <span class="dropdown-item-label">{{ item.label }}</span>
                <span class="dropdown-item-desc">{{ item.desc }}</span>
              </button>
            </div>

            <div v-if="filteredAnalysisItems.length === 0" class="dropdown-empty">
              No matching analysis types.
            </div>
          </div>
        </div>

        <button class="btn btn-sm" @click="saveToPool" :disabled="selectedFactors.size === 0" title="Save selected factors as a factor set (creates a stock pool)">
          📦 Save Factor Set ({{ selectedFactors.size }})
        </button>
      </div>
    </div>

    <div class="layout">
      <!-- Filters Panel -->
      <div class="filters-panel">
        <div class="filter-group">
          <label>Stock Pool</label>
          <select v-model="stockPool" class="af-select" @change="loadFactors">
            <option value="">All Stocks</option>
            <option v-for="p in pools" :key="p.id" :value="p.name">{{ p.name }}</option>
          </select>
        </div>

        <div class="filter-group">
          <label>Factor Type</label>
          <select v-model="factorTypeFilter" class="af-select" @change="currentPage = 1">
            <option value="all">All Types</option>
            <option value="time_series">Time-Series</option>
            <option value="cross_sectional">Cross-Sectional</option>
          </select>
        </div>

        <div class="filter-group">
          <label>Min |IC| Mean: <strong>{{ (minAbsIC * 100).toFixed(1) }}%</strong></label>
          <input v-model.number="minAbsIC" type="range" min="0" max="0.10" step="0.005" class="slider" />
        </div>

        <div class="filter-group">
          <label>Min |IC| IR: <strong>{{ minIR.toFixed(2) }}</strong></label>
          <input v-model.number="minIR" type="range" min="0" max="1.0" step="0.05" class="slider" />
        </div>

        <div class="filter-group">
          <label>Min Hit Rate: <strong>{{ minHitRate.toFixed(0) }}%</strong></label>
          <input v-model.number="minHitRate" type="range" min="0" max="100" step="5" class="slider" />
        </div>

        <div class="filter-group">
          <label>Categories</label>
          <div class="category-chips">
            <span class="chip all-chip" :class="{ active: selectedCategories.size === allCategories.length }" @click="toggleAllCategories">All</span>
            <span v-for="cat in allCategories" :key="cat" class="chip" :class="{ active: selectedCategories.has(cat) }" @click="toggleCategory(cat)">{{ cat }}</span>
          </div>
        </div>

        <div class="filter-group">
          <label>Status</label>
          <select v-model="statusFilter" class="af-select">
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
            <option value="all">All</option>
          </select>
        </div>

        <div class="filter-group">
          <label>Sort By</label>
          <select v-model="sortBy" class="af-select">
            <option value="score">Quality Score</option>
            <option value="ic">|IC| Mean</option>
            <option value="ir">IC IR</option>
            <option value="hitrate">Hit Rate</option>
          </select>
        </div>

        <div class="filter-group">
          <label>Quick Filters</label>
          <div class="quick-filters">
            <span class="chip" :class="{ active: showFavoritesOnly }" @click="showFavoritesOnly = !showFavoritesOnly">★ Favorites</span>
            <span class="chip" :class="{ active: showBacktestCols }" @click="showBacktestCols = !showBacktestCols">BT Metrics</span>
          </div>
        </div>

        <div class="filter-actions">
          <button class="btn btn-sm btn-outline" @click="selectAllFiltered" :disabled="filtered.length === 0">Select All</button>
          <button class="btn btn-sm btn-outline" @click="clearSelection" :disabled="selectedFactors.size === 0">Clear</button>
        </div>
      </div>

      <!-- Results Table -->
      <div class="results-panel">
        <div class="results-toolbar">
          <input v-model="searchQuery" class="search-input" placeholder="Search factors..." />
          <div class="preset-dropdown">
            <select class="af-select" @change="applyPreset(presets[+$event.target.value]); $event.target.value = ''">
              <option value="">Presets…</option>
              <option v-for="(p, i) in presets" :key="p.id" :value="i">{{ p.name }}</option>
            </select>
            <button class="btn btn-xs" @click="saveCurrentAsPreset" title="Save current filters as preset">💾</button>
          </div>
          <button class="btn btn-xs" :disabled="btLoading" @click="runBatchBacktest">
            {{ btLoading ? 'Running...' : btHasRun ? '↻ Refresh BT' : '▶ Run Backtest' }}
          </button>
          <button class="btn btn-xs" @click="exportToCSV" :disabled="filtered.length === 0">Export CSV</button>
        </div>

        <div v-if="loading" class="loading">Loading...</div>
        <div v-else-if="noIcFactors.length > 0 && filtered.length === 0" class="no-ic-banner">
          <div class="no-ic-icon">⚙️</div>
          <h3>{{ noIcFactors.length }} Factors Found, But No IC Data Yet</h3>
          <p>The factor library has {{ noIcFactors.length }} registered factors, but none have been evaluated against the "{{ stockPool || 'All Stocks' }}" stock pool.</p>
          <div class="no-ic-actions">
            <button class="btn btn-primary" @click="router.push('/factor-registry')">
              → Go to Registry & Run Compute All
            </button>
            <button class="btn" @click="stockPool = ''; loadFactors()">
              Try "All Stocks" Pool
            </button>
          </div>
          <p class="no-ic-hint">This takes 5-30 minutes depending on universe size. Once complete, factors will appear here with IC metrics.</p>
        </div>
        <div v-else-if="filtered.length === 0" class="placeholder">
          <p v-if="showFavoritesOnly">No favorite factors. Click ★ to add favorites.</p>
          <p v-else>No factors match your filters.</p>
        </div>
        <table v-else class="af screening-table">
          <thead>
            <tr>
              <th style="width:36px">★</th>
              <th style="width:36px"></th>
              <th>Factor Name</th>
              <th>Category</th>
              <th style="width:70px">Type</th>
              <th style="text-align:right">|IC| Mean</th>
              <th style="text-align:right">IC IR</th>
              <th style="text-align:right">Hit Rate</th>
              <th style="text-align:right">Score</th>
              <th v-if="showBacktestCols" style="text-align:right">LS Ann.</th>
              <th v-if="showBacktestCols" style="text-align:right">Sharpe</th>
              <th v-if="showBacktestCols" style="text-align:right">BT Score</th>
              <th style="width:120px">Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="f in paginated" :key="f.factor_name" :class="{ selected: selectedFactors.has(f.factor_name) }">
              <td class="fav-cell">
                <span class="fav-star" :class="{ active: favorites.has(f.factor_name) }" @click.stop="toggleFavorite(f.factor_name)" :title="favorites.has(f.factor_name) ? 'Remove favorite' : 'Add favorite'">★</span>
              </td>
              <td>
                <input type="checkbox" :checked="selectedFactors.has(f.factor_name)" @change.stop="toggleFactor(f.factor_name)" :disabled="!selectedFactors.has(f.factor_name) && selectedFactors.size >= 50" />
              </td>
              <td class="name-cell">
                <span class="factor-name" @click="router.push(`/factor/${encodeURIComponent(f.factor_name)}`)">{{ f.factor_name }}</span>
              </td>
              <td><span class="badge" :class="'cat-' + f.category.toLowerCase().replace(/\s+/g, '-')">{{ f.category }}</span></td>
              <td><span class="type-badge" :class="'type-' + f.factor_type">{{ f.factor_type === 'cross_sectional' ? 'CS' : 'TS' }}</span></td>
              <td class="ic-cell" :class="icClass(f.ic_mean)">{{ fmtPct(f.ic_mean) }}</td>
              <td class="mono">{{ fmtNum(f.ic_ir) }}</td>
              <td class="mono">{{ f.ic_positive_ratio != null ? (f.ic_positive_ratio * 100).toFixed(0) + '%' : '—' }}</td>
              <td class="mono score-cell" :class="scoreClass(computeScore(f))">{{ computeScore(f).toFixed(1) }}</td>
              <td v-if="showBacktestCols" class="mono bt-cell" :class="f.ls_annualized != null ? (f.ls_annualized > 0 ? 'positive' : 'negative') : ''">{{ f.ls_annualized != null ? fmtPct(f.ls_annualized) : '—' }}</td>
              <td v-if="showBacktestCols" class="mono bt-cell">{{ f.ls_sharpe != null ? f.ls_sharpe.toFixed(2) : '—' }}</td>
              <td v-if="showBacktestCols" class="mono bt-cell" :class="f.bt_score != null ? scoreClass(f.bt_score) : ''">{{ f.bt_score != null ? f.bt_score.toFixed(0) : '—' }}</td>
              <td class="actions-cell">
                <button class="btn btn-xs" @click="router.push(`/factor/${encodeURIComponent(f.factor_name)}`)">IC</button>
                <button class="btn btn-xs" @click="router.push(`/factor/${encodeURIComponent(f.factor_name)}#sec-industry-ic`)" title="Industry-Neutral IC">Ind</button>
                <button class="btn btn-xs" @click="router.push({ path: '/factor-combination', query: { factors: f.factor_name } })">PF</button>
                <button class="btn btn-xs" @click="toggleFactor(f.factor_name)" :title="selectedFactors.has(f.factor_name) ? 'Remove' : 'Add to selection'">{{ selectedFactors.has(f.factor_name) ? '✓' : '+' }}</button>
              </td>
            </tr>
          </tbody>
        </table>

        <!-- Pagination -->
        <Pagination v-model:page="currentPage" v-model:pageSize="pageSize" :total="filtered.length" />

        <!-- Batch Action Bar -->
        <BatchActionBar
          :selected-count="selectedFactors.size"
          :max-select="50"
          @select-all="selectAllFiltered"
          @clear="clearSelection"
          @add-to-pool="saveToPool"
          @export="exportToCSV"
          @delete="confirmDeleteSelected"
        />

        <!-- My Factor Sets (unified pools) -->
        <div class="card factor-sets-card" style="margin-top: 12px;">
          <div class="card-header">
            <span class="card-title">📦 My Factor Sets</span>
            <button class="btn btn-xs" @click="loadFactorSets">↻ Refresh</button>
          </div>
          <div v-if="factorSets.length === 0" class="empty">No factor sets yet. Select factors and click "Save Factor Set" above.</div>
          <div v-else class="factor-sets-list">
            <div v-for="s in factorSets" :key="s.id" class="factor-set-item">
              <span class="factor-set-name">{{ s.name }}</span>
              <span class="factor-set-count">{{ s.factor_count || s.description || '' }}</span>
              <span class="factor-set-date">{{ s.created_at?.slice(0, 10) }}</span>
              <button class="btn btn-xs btn-load" @click="loadFactorSet(s)">Load</button>
              <button class="btn btn-xs btn-danger" @click="deleteFactorSet(s.id)">×</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <!-- Save Preset Modal -->
  <div v-if="showSavePreset" class="modal-overlay" @click.self="showSavePreset = false">
    <div class="modal">
      <h3>Save Filter Preset</h3>
      <div class="form-group"><label>Preset Name</label><input v-model="presetName" placeholder="e.g., Strong IC Factors" /></div>
      <div v-if="presetError" class="error-msg">{{ presetError }}</div>
      <div class="modal-actions">
        <button class="btn btn-sm" @click="showSavePreset = false">Cancel</button>
        <button class="btn btn-primary btn-sm" :disabled="presetSubmitting" @click="confirmSavePreset">{{ presetSubmitting ? 'Saving...' : 'Save' }}</button>
      </div>
    </div>
  </div>

  <!-- Save to Pool Modal -->
  <div v-if="showSavePool" class="modal-overlay" @click.self="showSavePool = false">
    <div class="modal">
      <h3>📦 Save Selected Factors as Factor Set</h3>
      <p class="modal-desc">Save {{ selectedFactors.size }} selected factors as a named set for quick reuse in backtest, combination, and risk analysis. (Creates a stock pool with factor-covered instruments.)</p>
      <div class="form-group"><label>Pool Name</label><input v-model="poolFormName" placeholder="e.g., Top Momentum Factors" /></div>
      <div class="form-group"><label>Description</label><input v-model="poolFormDesc" placeholder="Optional" /></div>
      <div v-if="poolSuccess" class="msg-success">✓ Pool saved!</div>
      <div v-if="poolError" class="error-msg">{{ poolError }}</div>
      <div class="modal-actions">
        <button class="btn btn-sm" @click="showSavePool = false">Cancel</button>
        <button class="btn btn-primary btn-sm" :disabled="poolSaving || !poolFormName.trim()" @click="confirmSavePool">{{ poolSaving ? 'Saving...' : 'Save Factor Set' }}</button>
      </div>
    </div>
  </div>

  <ConfirmDialog
    :visible="confirmState.visible"
    :title="confirmState.title"
    :message="confirmState.message"
    :confirm-text="confirmState.confirmText"
    :danger="confirmState.danger"
    @confirm="handleConfirm"
    @cancel="handleCancel"
  />
</template>

<style scoped>
.screening-page { }
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }
.header-actions { display: flex; gap: 8px; }

/* Analyze Dropdown */
.dropdown-wrap { position: relative; }
.analyze-dropdown {
  position: absolute; top: 100%; right: 0; z-index: 100;
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
  box-shadow: 0 8px 32px rgba(0,0,0,0.4); padding: 4px 0; min-width: 280px; max-height: 420px; overflow-y: auto;
}
.dropdown-search { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.dropdown-search-input {
  width: 100%; padding: 5px 10px; border: 1px solid var(--border); border-radius: 4px;
  background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box;
}
.dropdown-search-input:focus { outline: none; border-color: var(--primary); }

.dropdown-section { padding: 0 8px; }
.dropdown-section-label { display: block; font-size: 9px; text-transform: uppercase; color: var(--text2); padding: 6px 8px 2px; letter-spacing: 0.05em; }
.dropdown-item {
  display: flex; flex-direction: column; align-items: flex-start; width: 100%; text-align: left; padding: 5px 10px; border: none; background: none;
  color: var(--text); font-size: 12px; cursor: pointer; border-radius: 4px; gap: 1px;
}
.dropdown-item:hover { background: var(--hover); }
.dropdown-item.focused { background: var(--selected-bg); border-left: 2px solid var(--primary); }
.dropdown-item-label { font-weight: 500; }
.dropdown-item-desc { font-size: 10px; color: var(--text2); }

.dropdown-empty { text-align: center; padding: 16px; color: var(--text2); font-size: 12px; }

.layout { display: grid; grid-template-columns: 260px 1fr; gap: 16px; align-items: start; }
.filters-panel { display: flex; flex-direction: column; gap: 12px; position: sticky; top: 16px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; max-height: calc(100vh - 100px); overflow-y: auto; }
.results-panel { display: flex; flex-direction: column; gap: 10px; min-width: 0; }

.filter-group label { display: block; font-size: 11px; color: var(--text2); margin-bottom: 4px; }
.filter-group label strong { color: var(--text); }
.af-select { width: 100%; padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; }
.slider { width: 100%; }

.category-chips { display: flex; flex-wrap: wrap; gap: 3px; }
.quick-filters { display: flex; gap: 3px; }
.chip { font-size: 10px; padding: 2px 7px; border-radius: 4px; border: 1px solid var(--border); cursor: pointer; color: var(--text2); background: var(--bg); }
.chip.active { background: var(--primary); color: white; border-color: var(--primary); }
.all-chip { font-weight: 600; }

.filter-actions { display: flex; gap: 6px; margin-top: 4px; }

.results-toolbar { display: flex; align-items: center; gap: 6px; }
.search-input { flex: 1; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; }

.screening-table { width: 100%; border-collapse: collapse; font-size: 11px; }
.screening-table th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.screening-table td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.screening-table tbody tr { cursor: pointer; }
.screening-table tbody tr:hover { background: var(--hover); }
.screening-table tbody tr.selected { background: var(--selected-bg); }

.fav-cell { text-align: center; }
.fav-star { cursor: pointer; color: #555; font-size: 14px; transition: color 0.15s; }
.fav-star.active { color: #f59e0b; }
.fav-cell input[type="checkbox"] { width: 14px; }

.name-cell { max-width: 200px; }
.factor-name { color: var(--primary); cursor: pointer; font-weight: 500; }
.factor-name:hover { text-decoration: underline; }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }
.type-badge { font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 600; font-family: var(--mono); }
.type-time_series { background: rgba(59,130,246,0.2); color: #60a5fa; }
.type-cross_sectional { background: rgba(168,85,247,0.2); color: #c084fc; }
.type-hybrid { background: rgba(245,158,11,0.2); color: #fbbf24; }
.ic-cell { text-align: right; }
.score-cell { font-weight: 600; text-align: right; }
.bt-cell { text-align: right; }

.positive { color: #059669; }
.negative { color: #dc2626; }

.actions-cell { text-align: center; white-space: nowrap; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; }
.btn-outline { background: transparent; border: 1px solid var(--border); color: var(--text2); }
.btn-outline:hover { border-color: var(--primary); color: var(--primary); }
.btn-outline:disabled { opacity: 0.5; }

.loading { text-align: center; color: var(--text2); padding: 30px; }
.placeholder { text-align: center; color: var(--text2); padding: 40px; font-size: 13px; }

/* No IC Data Banner */
.no-ic-banner { text-align: center; padding: 40px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.no-ic-icon { font-size: 48px; margin-bottom: 12px; }
.no-ic-banner h3 { margin: 0 0 8px; font-size: 16px; color: var(--text); }
.no-ic-banner p { margin: 0 0 16px; color: var(--text2); font-size: 13px; }
.no-ic-actions { display: flex; gap: 8px; justify-content: center; margin-bottom: 8px; }
.no-ic-hint { font-size: 11px !important; color: var(--text2); margin-top: 4px !important; }

/* Preset Dropdown */
.preset-dropdown { display: flex; align-items: center; gap: 4px; }

/* Save Preset Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.6); display: flex; align-items: center; justify-content: center; z-index: 200; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; width: 400px; max-width: 90vw; box-shadow: 0 8px 32px rgba(0,0,0,0.5); }
.modal h3 { margin: 0 0 16px; font-size: 15px; }
.form-group { margin-bottom: 14px; }
.form-group label { display: block; font-size: 12px; color: var(--text2); margin-bottom: 6px; }
.form-group input { width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 13px; box-sizing: border-box; }
.form-group input:focus { outline: none; border-color: var(--primary); }
.modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
.error-msg { font-size: 11px; color: #dc2626; margin-top: 8px; }
.msg-success { font-size: 11px; color: #059669; margin-top: 8px; font-weight: 600; }
.modal-desc { font-size: 12px; color: var(--text2); margin: 0 0 16px; }

/* Factor Sets */
.factor-sets-card { padding: 12px; }
.factor-sets-list { display: flex; flex-direction: column; gap: 4px; margin-top: 8px; }
.factor-set-item { display: flex; align-items: center; gap: 8px; padding: 6px 8px; background: var(--bg); border-radius: 4px; font-size: 11px; }
.factor-set-name { font-weight: 500; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.factor-set-count { color: var(--text2); font-size: 10px; }
.factor-set-date { color: var(--text2); font-size: 9px; font-family: var(--mono); }
.btn-load { background: rgba(64,158,255,0.15); color: var(--primary); }
.btn-load:hover { background: rgba(64,158,255,0.3); }
</style>
