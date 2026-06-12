<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { factorsApi, advancedAnalysisApi, favoritesApi, filterPresetsApi } from '../services/factors'
import { useListData, usePolling } from '../composables'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import Pagination from '../components/Pagination.vue'
import ResearchWorkflowNav from '../components/ResearchWorkflowNav.vue'
import BatchActionBar from '@/components/BatchActionBar.vue'

interface Factor {
  id: string; factor: string; category: string; description: string
  status: string; source: string; factor_type: string; workflow_stage: string; created_at: string | null
  ic_mean: number | null; ic_ir: number | null; ic_positive_ratio: number | null
  symbol_count: number | null; date_count: number | null; coverage: number | null; computed_at: string | null
  quality_score: number
  // Monitoring health
  health_status: string; health_ic_drift: number | null; health_alerts: string[]; health_checked_at: string | null
}

interface ComputeJob {
  id: string; stock_pool: string; status: string; progress: number
  total_factors: number; computed_factors: number
  created_at: string | null; completed_at: string | null; duration_seconds: number
}

const router = useRouter()

const { items: factors, loading, searchQuery, filtered, load: loadFactors } = useListData<Factor>(
  () => factorsApi.listFactorsWithIC(),
  (resp: any) => (resp.factors || []).map((f: any) => {
    const ic = Math.abs(f.ic_mean ?? 0)
    const ir = Math.abs(f.ic_ir ?? 0)
    const hitRate = f.ic_positive_ratio ?? 0
    let score = 0
    score += Math.min(ic / 0.1, 1.0) * 30
    score += Math.min(ir / 2.0, 1.0) * 30
    score += Math.min(hitRate, 1.0) * 15
    return {
      id: f.factor_id || `FAC-${f.factor_name}`,
      factor: f.factor_name,
      category: f.category || 'Other',
      description: f.description || '',
      status: f.status || 'active',
      source: f.source || 'manual',
      factor_type: f.factor_type || 'time_series',
      workflow_stage: f.workflow_stage || 'discovery',
      created_at: f.created_at || null,
      ic_mean: f.ic_mean,
      ic_ir: f.ic_ir,
      ic_positive_ratio: f.ic_positive_ratio,
      symbol_count: f.symbol_count ?? null,
      date_count: f.date_count ?? null,
      coverage: f.coverage ?? null,
      computed_at: f.computed_at ?? null,
      quality_score: ic > 0 ? Math.round(score * 10) / 10 : 0,
      health_status: 'unknown',
      health_ic_drift: null,
      health_alerts: [],
      health_checked_at: null,
    }
  }),
  {
    filterBy: (f, q) =>
      f.factor.toLowerCase().includes(q) ||
      f.category.toLowerCase().includes(q) ||
      f.description.toLowerCase().includes(q),
  },
)

// ── Monitoring ──
const healthChecking = ref(false)
const healthSummary = ref<{ healthy: number; warning: number; critical: number } | null>(null)

async function loadMonitoring() {
  try {
    const resp = await advancedAnalysisApi.listMonitoring() as any
    const monitoringMap = new Map<string, any>()
    for (const f of resp.factors || []) {
      monitoringMap.set(f.factor_name, f)
    }
    for (const f of factors.value) {
      const m = monitoringMap.get(f.factor)
      if (m) {
        f.health_status = m.status || 'unknown'
        f.health_ic_drift = m.ic_drift != null ? Math.abs(m.ic_drift) : null
        f.health_alerts = m.alerts || []
        f.health_checked_at = m.check_date || null
      }
    }
  } catch(_e) { /* monitoring not critical */ }
}

async function checkAllHealth() {
  healthChecking.value = true
  try {
    const resp = await advancedAnalysisApi.checkAllMonitoring() as any
    const resultMap = new Map<string, any>()
    for (const r of resp.results || []) {
      resultMap.set(r.factor_name, r)
    }
    for (const f of factors.value) {
      const m = resultMap.get(f.factor)
      if (m) {
        f.health_status = m.status || 'unknown'
        f.health_ic_drift = m.ic_drift != null ? Math.abs(m.ic_drift) : null
        f.health_alerts = m.alerts || []
        f.health_checked_at = new Date().toISOString()
      }
    }
    healthSummary.value = resp.summary || null
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Batch health check failed')
  } finally {
    healthChecking.value = false
  }
}

function healthIcon(status: string) {
  switch (status) {
    case 'healthy': return '🟢'
    case 'warning': return '🟡'
    case 'critical': return '🔴'
    default: return '⬜'
  }
}

function healthColor(status: string) {
  switch (status) {
    case 'healthy': return '#059669'
    case 'warning': return '#f59e0b'
    case 'critical': return '#dc2626'
    default: return '#475569'
  }
}

const isComputing = ref(false)
const computeProgress = ref(0)
const taskRef = ref<string | null>(null)

async function checkComputeStatus() {
  try {
    const p = await factorsApi.computeProgress() as any
    const running = p.status === 'running'
    if (running) {
      isComputing.value = true
      computeProgress.value = p.progress || 0
      taskRef.value = p.task_id || null
    } else {
      isComputing.value = false
      taskRef.value = null
    }
  } catch(_e) { /* no running compute */ }
}

const { start: startPolling, stop: stopPolling } = usePolling(async () => {
  try {
    const p = await factorsApi.computeProgress() as any
    computeProgress.value = p.progress || 0
    if (p.status === 'completed' || p.status === 'failed') {
      stopPolling()
      isComputing.value = false
      if (p.status === 'completed') await loadFactors()
    }
  } catch(_e) { /* ignore */ }
}, 2000)

async function startComputeAll() {
  try {
    const resp = await factorsApi.computeAll() as any
    if (resp.status === 'started' || resp.status === 'already_running') {
      isComputing.value = true
      taskRef.value = resp.task_id || null
      startPolling()
    }
  } catch (e: any) {
    alert('Failed to start compute: ' + (e?.response?.data?.detail || e.message))
  }
}

function copyToClipboard(name: string) { navigator.clipboard.writeText(name) }

function sourceLabel(s: string) {
  const map: Record<string, string> = { pipeline: 'Pipeline', mining: 'Mining', manual: 'Manual' }
  return map[s] || s || '—'
}

function fmtDate(d: string | null) {
  if (!d) return '—'
  return d.slice(5, 16).replace('T', ' ')
}

function icClass(v: number | null) {
  if (v == null) return ''
  return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : ''
}

function scoreClass(v: number) {
  if (v >= 70) return 'score-good'
  if (v >= 40) return 'score-ok'
  return 'score-weak'
}

function scoreRowClass(v: number) {
  if (v >= 70) return 'row-good'
  if (v < 30 && v > 0) return 'row-weak'
  return ''
}

function isStale(d: string | null) {
  if (!d) return true
  const age = Date.now() - new Date(d).getTime()
  return age > 30 * 24 * 60 * 60 * 1000
}

function fmtComputed(d: string | null) {
  if (!d) return 'never'
  const age = Date.now() - new Date(d).getTime()
  const days = Math.floor(age / (24 * 60 * 60 * 1000))
  if (days === 0) return 'today'
  if (days === 1) return '1d ago'
  if (days < 7) return days + 'd ago'
  if (days < 30) return Math.floor(days / 7) + 'w ago'
  return d.slice(5, 10)
}

function exportCSV() {
  const headers = ['Factor', 'Category', 'Type', 'IC Mean', 'IC IR', 'Hit Rate', 'Score', 'Symbols', 'Dates', 'Coverage', 'Stage', 'Status', 'Updated']
  const rows = filtered.value.map(f => [
    f.factor, f.category, f.factor_type,
    f.ic_mean != null ? (f.ic_mean * 100).toFixed(2) + '%' : '',
    f.ic_ir != null ? f.ic_ir.toFixed(2) : '',
    f.ic_positive_ratio != null ? (f.ic_positive_ratio * 100).toFixed(0) + '%' : '',
    f.ic_mean != null ? f.quality_score.toFixed(0) : '',
    f.symbol_count != null ? f.symbol_count : '',
    f.date_count != null ? f.date_count : '',
    f.coverage != null ? (f.coverage * 100).toFixed(0) + '%' : '',
    f.workflow_stage, f.status,
    f.computed_at ? new Date(f.computed_at).toLocaleDateString() : '',
  ])
  const csv = [headers.join(','), ...rows.map(r => r.map(v => `"${v}"`).join(','))].join('\n')
  const blob = new Blob([csv], { type: 'text/csv' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = `factors_${new Date().toISOString().slice(0, 10)}.csv`; a.click()
  URL.revokeObjectURL(url)
}

async function toggleStatus(factor: string) {
  const f = factors.value.find(x => x.factor === factor)
  if (!f) return
  const next = f.status === 'active' ? 'inactive' : 'active'
  try {
    const api = (await import('../services/client')).default
    await api.patch(`/factor/status/${factor}`, { status: next })
    f.status = next
  } catch (e) { console.error('toggle status failed:', e) }
}

const STAGES = [
  { value: 'discovery', label: 'Discovery', icon: '🔍' },
  { value: 'evaluation', label: 'Evaluation', icon: '📊' },
  { value: 'backtest', label: 'Backtest', icon: '🧪' },
  { value: 'deployed', label: 'Deployed', icon: '🚀' },
  { value: 'monitoring', label: 'Monitoring', icon: '🛡️' },
]

function stageInfo(stage: string) { return STAGES.find(s => s.value === stage) || STAGES[0] }

function nextStage(current: string): string {
  const idx = STAGES.findIndex(s => s.value === current)
  return idx < STAGES.length - 1 ? STAGES[idx + 1].value : current
}

async function advanceStage(f: Factor) {
  const ns = nextStage(f.workflow_stage)
  if (ns === f.workflow_stage) return
  try {
    await factorsApi.updateWorkflowStage(f.factor, ns)
    f.workflow_stage = ns
  } catch (e: any) { console.error('advance stage failed:', e) }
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

async function deleteFactor(factor: Factor) {
  showConfirm('Delete Factor', `Delete factor "${factor.factor}"?\nThis will remove all factor values, IC metrics, and cache data.`, async () => {
    try {
      await factorsApi.delete(factor.factor)
      factors.value = factors.value.filter(f => f.factor !== factor.factor)
    } catch (e: any) {
      alert('Delete failed: ' + (e?.response?.data?.detail || 'Unknown error'))
    }
  }, { confirmText: 'Delete', danger: true })
}

async function cancelCompute() {
  showConfirm('Cancel Compute', 'Cancel the running compute job?', async () => {
    try {
      await factorsApi.cancelCompute()
      stopPolling()
      isComputing.value = false
      taskRef.value = null
    } catch (e: any) {
      alert('Cancel failed: ' + (e?.response?.data?.detail || 'Unknown error'))
    }
  }, { confirmText: 'Cancel', danger: true })
}

async function deleteJob(job: ComputeJob) {
  showConfirm('Delete Job', `Delete compute job ${job.id}?`, async () => {
    try {
      await factorsApi.deleteComputeJob(job.id)
      computeJobs.value = computeJobs.value.filter(j => j.id !== job.id)
    } catch (e: any) { alert('Delete failed: ' + (e?.response?.data?.detail || e.message)) }
  }, { confirmText: 'Delete', danger: true })
}

onMounted(async () => { await loadFactors(); await checkComputeStatus(); if (isComputing.value) startPolling(); await loadMonitoring(); await loadFavorites(); await loadPresets() })
onUnmounted(() => stopPolling())

async function toggleHistory() {
  showHistory.value = !showHistory.value
  if (showHistory.value && computeJobs.value.length === 0) {
    await loadComputeHistory()
  }
}

const stats = computed(() => {
  const all = factors.value
  if (!all.length) return { total: 0, categories: 0, withIc: 0, good: 0, weak: 0, healthy: 0, unhealthy: 0 }
  return {
    total: all.length,
    categories: new Set(all.map(f => f.category)).size,
    withIc: all.filter(f => f.ic_mean != null).length,
    good: all.filter(f => f.quality_score >= 50).length,
    weak: all.filter(f => f.ic_mean != null && f.quality_score < 30).length,
    healthy: all.filter(f => f.health_status === 'healthy').length,
    unhealthy: all.filter(f => f.health_status === 'warning' || f.health_status === 'critical').length,
  }
})
const computeMsg = computed(() => {
  const p = computeProgress.value
  if (p < 15) return 'Inspecting data...'
  if (p < 35) return 'Computing factors...'
  if (p < 45) return 'Calculating returns...'
  if (p < 85) return 'Evaluating IC metrics...'
  return 'Precomputing analysis...'
})

const healthFilter = ref('')
const familyFilter = ref('')
const stageFilter = ref('')
const sortBy = ref<'factor' | 'ic' | 'ir' | 'favorite'>('factor')
const categoryFilter = ref('')
const quickFilter = ref('')

// ── Favorites ──
const favorites = ref<Set<string>>(new Set())

async function loadFavorites() {
  try {
    const resp = await favoritesApi.list() as any
    favorites.value = new Set((resp.favorites || []).map((f: any) => f.factor_name))
  } catch(_e) { favorites.value = new Set() }
}

async function toggleFavorite(name: string) {
  const favs = new Set(favorites.value)
  if (favs.has(name)) { favs.delete(name); try { await favoritesApi.remove(name) } catch(_e) { /* ignore */ } }
  else { favs.add(name); try { await favoritesApi.add(name) } catch(_e) { /* ignore */ } }
  favorites.value = favs
}

// ── Filter Presets ──
interface Preset { id: string; name: string; filters: Record<string, any> }
const presets = ref<Preset[]>([])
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
      categoryFilter: categoryFilter.value, familyFilter: familyFilter.value,
      healthFilter: healthFilter.value, stageFilter: stageFilter.value,
      quickFilter: quickFilter.value, sortBy: sortBy.value,
    }
    await filterPresetsApi.create({ name: presetName.value.trim(), filters })
    showSavePreset.value = false
    await loadPresets()
  } catch (e: any) {
    presetError.value = e?.response?.data?.detail || 'Failed to save preset'
  } finally { presetSubmitting.value = false }
}

function applyPreset(preset: Preset) {
  const f = preset.filters
  if (f.categoryFilter != null) categoryFilter.value = f.categoryFilter
  if (f.familyFilter != null) familyFilter.value = f.familyFilter
  if (f.healthFilter != null) healthFilter.value = f.healthFilter
  if (f.stageFilter != null) stageFilter.value = f.stageFilter
  if (f.quickFilter != null) quickFilter.value = f.quickFilter
  if (f.sortBy != null) sortBy.value = f.sortBy
}

async function deletePreset(id: string) {
  try { await filterPresetsApi.delete(id); await loadPresets() } catch(_e) { /* ignore */ }
}
// ── Family grouping (same logic as FactorVersions) ──
const familyMap = computed(() => {
  const groups: Record<string, Factor[]> = {}
  for (const f of factors.value) {
    const base = f.factor.replace(/[_\-]?\d+[a-z]*$/i, '').replace(/[_\-]v\d+$/i, '')
    if (!groups[base]) groups[base] = []
    groups[base].push(f)
  }
  const map = new Map<string, { base: string; count: number }>()
  for (const [base, versions] of Object.entries(groups)) {
    for (const v of versions) map.set(v.factor, { base, count: versions.length })
  }
  return { map }
})

function getFamily(factor: string) {
  return familyMap.value.map.get(factor)
}

const currentPage = ref(1)
const pageSize = ref(20)

const paginated = computed(() => {
  const start = (currentPage.value - 1) * pageSize.value
  return sorted.value.slice(start, start + pageSize.value)
})

const categories = computed(() => {
  return [...new Set(factors.value.map(f => f.category))].sort()
})

const familiesList = computed(() => {
  const groups: Record<string, number> = {}
  for (const f of factors.value) {
    const base = f.factor.replace(/[_\-]?\d+[a-z]*$/i, '').replace(/[_\-]v\d+$/i, '')
    groups[base] = (groups[base] || 0) + 1
  }
  return Object.entries(groups)
    .filter(([, count]) => count >= 2)
    .map(([base]) => base)
    .sort()
})

const sorted = computed(() => {
  let items = [...filtered.value]

  if (categoryFilter.value) {
    items = items.filter(f => f.category === categoryFilter.value)
  }

  if (familyFilter.value) {
    items = items.filter(f => {
      const fam = familyMap.value.map.get(f.factor)
      return fam && fam.base === familyFilter.value
    })
  }

  if (quickFilter.value === 'strong') {
    items = items.filter(f => (f.ic_mean != null && Math.abs(f.ic_mean) > 0.02) && (f.ic_ir != null && Math.abs(f.ic_ir) > 0.3))
  }

  if (healthFilter.value && healthFilter.value !== 'all') {
    items = items.filter(f => f.health_status === healthFilter.value)
  }

  if (stageFilter.value) {
    items = items.filter(f => f.workflow_stage === stageFilter.value)
  }

  if (sortBy.value === 'ic') items.sort((a, b) => (b.ic_mean ?? -999) - (a.ic_mean ?? -999))
  else if (sortBy.value === 'ir') items.sort((a, b) => (b.ic_ir ?? -999) - (a.ic_ir ?? -999))
  else if (sortBy.value === 'favorite') items.sort((a, b) => (favorites.value.has(b.factor) ? 1 : 0) - (favorites.value.has(a.factor) ? 1 : 0))
  return items
})

// ── New Factor ──
const selectedFactors = ref<Set<string>>(new Set())
const showNewFactor = ref(false)
const newFactorTab = ref<'register' | 'expression'>('register')
const newFactor = ref({ name: '', category: 'other', description: '', formula: '' })
const newFactorError = ref('')
const newFactorSubmitting = ref(false)

// ── Custom Factor Expression ──
const customExpr = ref({ expression: '', factor_name: '' })
const customExprPreview = ref<any>(null)
const customExprLoading = ref(false)
const customExprSaving = ref(false)
const customExprError = ref('')
const customExprSuccess = ref('')

const expressionExamples = [
  { label: 'Momentum', expr: 'close / rolling_mean(close, 20) - 1' },
  { label: 'Volatility', expr: 'rolling_std(close / lag(close, 1) - 1, 20)' },
  { label: 'Vol-Price Corr', expr: 'rolling_corr(pct_change(volume, 1), pct_change(close, 1), 20)' },
  { label: 'MA Deviation', expr: '(close - rolling_mean(close, 60)) / rolling_std(close, 60)' },
]

async function previewCustomExpression() {
  if (!customExpr.value.expression) return
  customExprLoading.value = true
  customExprError.value = ''
  customExprPreview.value = null
  try {
    const resp = await factorsApi.evaluateCustomFactor({
      expression: customExpr.value.expression,
      factor_name: customExpr.value.factor_name || 'preview',
    }) as any
    customExprPreview.value = resp
    if (!customExpr.value.factor_name) customExpr.value.factor_name = resp.factor_name
  } catch (e: any) {
    customExprError.value = e.response?.data?.detail || 'Expression evaluation failed'
  } finally {
    customExprLoading.value = false
  }
}

async function saveCustomFactor() {
  if (!customExpr.value.expression || !customExpr.value.factor_name) return
  customExprSaving.value = true
  customExprError.value = ''
  customExprSuccess.value = ''
  try {
    const resp = await factorsApi.saveCustomFactor({
      expression: customExpr.value.expression,
      factor_name: customExpr.value.factor_name,
    }) as any
    customExprSuccess.value = `Factor "${resp.factor_name}" saved with ${resp.row_count} values!`
    setTimeout(async () => {
      showNewFactor.value = false
      resetCustomExpr()
      await loadFactors()
    }, 1200)
  } catch (e: any) {
    customExprError.value = e.response?.data?.detail || 'Failed to save factor'
  } finally {
    customExprSaving.value = false
  }
}

function resetCustomExpr() {
  customExpr.value = { expression: '', factor_name: '' }
  customExprPreview.value = null
  customExprError.value = ''
  customExprSuccess.value = ''
}

async function registerFactor() {
  if (!newFactor.value.name) return
  newFactorSubmitting.value = true; newFactorError.value = ''
  try {
    const api = (await import('../services/client')).default
    await api.post('/factor/', null, {
      params: {
        factor_name: newFactor.value.name,
        category: newFactor.value.category,
        description: newFactor.value.description,
        formula: newFactor.value.formula,
        source: 'manual',
      },
    })
    showNewFactor.value = false
    newFactor.value = { name: '', category: 'other', description: '', formula: '' }
    await loadFactors()
  } catch (e: any) {
    newFactorError.value = e?.response?.data?.detail || 'Registration failed'
  } finally { newFactorSubmitting.value = false }
}

function openNewFactorModal() {
  newFactorTab.value = 'register'
  newFactorError.value = ''
  resetCustomExpr()
  showNewFactor.value = true
}

// ── Compute History ──
const computeJobs = ref<ComputeJob[]>([])
const showHistory = ref(false)

async function loadComputeHistory() {
  try {
    const resp = await factorsApi.listComputeJobs('', 20) as any
    computeJobs.value = (resp.jobs || []).map((j: any) => ({
      id: j.id, stock_pool: j.stock_pool || 'All', status: j.status,
      progress: j.progress || 0, total_factors: j.total_factors || 0,
      computed_factors: j.computed_factors || 0,
      created_at: j.created_at, completed_at: j.completed_at,
      duration_seconds: j.duration_seconds || 0,
    }))
  } catch(_e) { computeJobs.value = [] }
}

// ── Log Viewer ──
const showLogModal = ref(false)
const modalLogs = ref<Array<{ ts: string; msg: string }>>([])
const modalJobName = ref('')

async function viewLogs(job: ComputeJob) {
  modalJobName.value = job.id
  modalLogs.value = []
  showLogModal.value = true
  try {
    const resp = await factorsApi.getComputeJob(job.id, 1000) as any
    modalLogs.value = resp.logs || []
  } catch(_e) { modalLogs.value = [] }
}

function logClass(msg: string) {
  if (msg.includes('Error') || msg.includes('error') || msg.includes('Warning')) return 'log-warn'
  if (msg.includes('completed') || msg.includes('done') || msg.includes('OK:')) return 'log-success'
  if (msg.includes('Phase') || msg.includes('[0.') || msg.includes('Compute plan:')) return 'log-phase'
  if (msg.startsWith('  +') || msg.startsWith('  -')) return 'log-info'
  if (msg.startsWith('─')) return 'log-sep'
  if (msg.startsWith('Summary') || msg.startsWith('  Total:')) return 'log-summary'
  return ''
}

// ── Change History ──
const showChangeHistory = ref(false)
const changeHistoryFactor = ref('')
const changeHistory = ref<any[]>([])
const changeHistoryLoading = ref(false)

async function viewChangeHistory(factorName: string) {
  changeHistoryFactor.value = factorName
  changeHistory.value = []
  showChangeHistory.value = true
  changeHistoryLoading.value = true
  try {
    const resp = await factorsApi.changeLog(factorName, 50) as any
    changeHistory.value = resp.changes || []
  } catch(_e) { changeHistory.value = [] }
  finally { changeHistoryLoading.value = false }
}

function changeTypeLabel(type: string) {
  const labels: Record<string, string> = { status: 'Status', workflow_stage: 'Stage' }
  return labels[type] || type
}

function fmtChangeDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }

function toggleFactorSelection(name: string) {
  const s = selectedFactors.value
  if (s.has(name)) s.delete(name); else s.add(name)
  selectedFactors.value = new Set(s)
}
function selectAllFactors() {
  paginated.value.forEach(f => selectedFactors.value.add(f.factor))
  selectedFactors.value = new Set(selectedFactors.value)
}
function clearSelection() {
  selectedFactors.value = new Set()
}
function openInWorkbench() {
  if (selectedFactors.value.size < 2) {
    alert('Select at least 2 factors to compare')
    return
  }
  router.push({ path: '/factor-comparison', query: { factors: Array.from(selectedFactors.value).join(',') } })
}
function batchAnalyzeFromRegistry() {
  if (selectedFactors.value.size === 0) {
    alert('Select factors first')
    return
  }
  if (selectedFactors.value.size === 1) {
    const name = Array.from(selectedFactors.value)[0]
    router.push(`/factor/${encodeURIComponent(name)}`)
  } else {
    // Open in Factor Comparison for multi-factor analysis
    router.push({ path: '/factor-comparison', query: { factors: Array.from(selectedFactors.value).join(',') } })
  }
}

// ── Recycle Bin ──
const showTrash = ref(false)
const deletedFactors = ref<any[]>([])
const trashLoading = ref(false)
const trashSearch = ref('')

const filteredDeletedFactors = computed(() => {
  if (!trashSearch.value.trim()) return deletedFactors.value
  const q = trashSearch.value.toLowerCase()
  return deletedFactors.value.filter(f =>
    f.factor_name.toLowerCase().includes(q) ||
    f.category?.toLowerCase().includes(q) ||
    f.source?.toLowerCase().includes(q)
  )
})

async function loadTrash() {
  trashLoading.value = true
  try {
    const resp = await factorsApi.listDeleted() as any
    deletedFactors.value = (resp.factors || []).filter((f: any) => f.deleted_at || f.status === 'inactive')
  } catch(_e) { /* ignored */ }
  finally { trashLoading.value = false }
}

async function restoreFactor(factorName: string) {
  try {
    await factorsApi.undoDelete(factorName)
    await loadTrash()
    await loadFactors()
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Failed to restore')
  }
}

async function permanentlyDelete(factorName: string) {
  if (!confirm(`Permanently delete "${factorName}"? This cannot be undone.`)) return
  try {
    await factorsApi.delete(factorName, true) // hard delete
    await loadTrash()
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Failed to delete')
  }
}

function fmtDuration(seconds: number) {
  if (seconds < 60) return `${seconds}s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`
}

function compareFamily(f: Factor) {
  const fam = getFamily(f.factor)
  if (!fam || fam.count < 2) return
  const members = factors.value.filter(x => {
    const f2 = getFamily(x.factor)
    return f2 && f2.base === fam.base
  }).map(x => x.factor)
  router.push({ path: '/factor-comparison', query: { factors: members.join(',') } })
}
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Factor Registry</h2>
        <span class="stats">{{ stats.total }} factors · {{ stats.good }} good · {{ stats.weak }} weak · {{ stats.withIc }} with IC · 🟢{{ stats.healthy }} 🟡🔴{{ stats.unhealthy }}</span>
        <span v-if="healthSummary" class="health-summary">
          🟢{{ healthSummary.healthy }} 🟡{{ healthSummary.warning }} 🔴{{ healthSummary.critical }}
        </span>
      </div>
      <div class="header-actions">
        <button class="btn btn-sm" :class="healthChecking ? 'btn-warning' : 'btn-ghost'" @click="checkAllHealth" :disabled="healthChecking" title="Batch health check for all factors">
          {{ healthChecking ? '⏳ Checking...' : '🏥 Check Health' }}
        </button>
        <button class="btn btn-sm" @click="router.push('/fama-macbeth')" title="Fama-MacBeth Regression">🔬 Fama-MacBeth</button>
        <button class="btn btn-sm" @click="openNewFactorModal" title="Register New Factor">+ New Factor</button>
        <button class="btn btn-sm" @click="router.push('/factor-screening')" title="Factor Screening">Screening</button>
        <button class="btn btn-sm" @click="router.push('/factor-correlation')" title="Correlation Matrix">Correlation</button>
        <button class="btn btn-sm" @click="exportCSV" title="Export factor list as CSV">📥 Export</button>
        <button v-if="isComputing" class="btn btn-danger btn-sm" @click="cancelCompute">⏹ Cancel</button>
        <button v-if="!isComputing" class="btn btn-primary btn-sm" @click="startComputeAll">⚡ Compute All</button>
        <div v-else class="compute-badge">
          <span class="spinner"></span>
          {{ computeMsg }} {{ computeProgress }}%
        </div>
      </div>
    </div>

    <div v-if="isComputing" class="progress-bar-compact">
      <div class="progress-fill" :style="{ width: computeProgress + '%' }"></div>
      <span class="progress-pct">{{ computeProgress }}%</span>
    </div>

    <!-- Tab bar: Active / Trash -->
    <div class="registry-tabs">
      <button class="reg-tab" :class="{ active: !showTrash }" @click="showTrash = false">
        📋 Active Factors
      </button>
      <button class="reg-tab" :class="{ active: showTrash }" @click="showTrash = true; loadTrash()">
        🗑 Trash ({{ deletedFactors.length }})
      </button>
    </div>

    <!-- ═══ Trash View ═══ -->
    <template v-if="showTrash">
      <div class="trash-toolbar" v-if="deletedFactors.length > 0">
        <input v-model="trashSearch" type="text" class="search-input" placeholder="Search deleted factors..." />
      </div>
      <div v-if="trashLoading" class="loading">Loading deleted factors...</div>
      <div v-else-if="filteredDeletedFactors.length === 0 && deletedFactors.length === 0" class="empty-state">Trash is empty.</div>
      <div v-else-if="filteredDeletedFactors.length === 0" class="empty-state">No deleted factors match your search.</div>
      <div v-else class="card table-card">
        <table class="af">
          <thead><tr><th>Factor</th><th>Category</th><th>Source</th><th>Deleted</th><th>Actions</th></tr></thead>
          <tbody>
            <tr v-for="f in filteredDeletedFactors" :key="f.factor_name" class="deleted-row">
              <td class="mono">{{ f.factor_name }}</td>
              <td><span class="badge" :class="'cat-' + f.category?.toLowerCase().replace(/\s+/g, '-')">{{ f.category }}</span></td>
              <td>{{ f.source }}</td>
              <td class="mono">{{ f.deleted_at?.slice(0, 16)?.replace('T', ' ') || f.updated_at?.slice(0, 16)?.replace('T', ' ') }}</td>
              <td class="actions-cell">
                <button class="btn btn-xs btn-restore" @click="restoreFactor(f.factor_name)">↩ Restore</button>
                <button class="btn btn-xs btn-danger" @click="permanentlyDelete(f.factor_name)">🗑 Delete</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <!-- ═══ Active View ═══ -->
    <template v-if="!showTrash">

    <div class="toolbar">
      <input v-model="searchQuery" type="text" class="search-input" placeholder="Search factors..." />
      <select v-model="categoryFilter" class="filter-select" title="Filter by category">
        <option value="">All Categories</option>
        <option v-for="cat in categories" :key="cat" :value="cat">{{ cat }}</option>
      </select>
      <select v-model="familyFilter" class="filter-select" title="Filter by family">
        <option value="">All Families</option>
        <option v-for="fam in familiesList" :key="fam" :value="fam">{{ fam }}</option>
      </select>
      <select v-model="healthFilter" class="filter-select" title="Filter by health status">
        <option value="">All Health</option>
        <option value="healthy">🟢 Healthy</option>
        <option value="warning">🟡 Warning</option>
        <option value="critical">🔴 Critical</option>
      </select>
      <select v-model="stageFilter" class="filter-select" title="Filter by workflow stage">
        <option value="">All Stages</option>
        <option v-for="s in STAGES" :key="s.value" :value="s.value">{{ s.icon }} {{ s.label }}</option>
      </select>
      <select class="filter-select" title="Apply preset" @change="applyPreset(presets[+$event.target.value]); $event.target.value = ''">
        <option value="">📋 Presets</option>
        <option v-for="(p, i) in presets" :key="p.id" :value="i">
          {{ p.name }}
          <span class="preset-delete" @click.stop="deletePreset(p.id)">×</span>
        </option>
      </select>
      <button class="btn btn-xs" @click="saveCurrentAsPreset" title="Save current filters as preset">💾 Save Preset</button>
      <div v-if="selectedFactors.size > 0" class="selection-bar">
        <span>{{ selectedFactors.size }} selected</span>
        <button class="btn btn-xs" @click="batchAnalyzeFromRegistry()">Analyze</button>
        <button class="btn btn-xs" @click="openInWorkbench()">Open in Workbench</button>
        <button class="btn btn-xs" @click="clearSelection()">Clear</button>
      </div>
      <div class="quick-filters">
        <button class="btn btn-xs" :class="{ active: quickFilter === 'strong' }" @click="quickFilter = quickFilter === 'strong' ? '' : 'strong'" title="|IC|>0.02, IR>0.3">Strong</button>
      </div>
      <select v-model="sortBy" class="sort-select" title="Sort by">
        <option value="factor">Name</option>
        <option value="ic">|IC| Mean ↓</option>
        <option value="ir">IC IR ↓</option>
        <option value="favorite">★ Favorites</option>
      </select>
      <button class="btn btn-xs" @click="toggleHistory()">{{ showHistory ? 'Hide' : 'Show' }} History</button>
    </div>

    <div v-if="loading" class="loading">Loading...</div>
    <div v-else class="card table-card">
      <table class="af factor-table">
        <thead>
          <tr>
            <th class="col-select"><input type="checkbox" :checked="selectedFactors.size === paginated.length && paginated.length > 0" @change="selectedFactors.size === paginated.length && paginated.length > 0 ? clearSelection() : selectAllFactors()" title="Select all" /></th>
            <th class="col-name">Factor</th>
            <th class="col-cat">Category</th>
            <th class="col-type">Type</th>
            <th class="col-num">|IC| Mean</th>
            <th class="col-num">IR</th>
            <th class="col-num">Hit Rate</th>
            <th class="col-num">Score</th>
            <th class="col-num" title="Factor health: IC drift detection">Health</th>
            <th class="col-num">Symbols</th>
            <th class="col-num">Dates</th>
            <th class="col-num" title="Family: base factor name for grouping variants">Family</th>
            <th class="col-num" title="Factor coverage: fraction of date×stock grid with values">Coverage</th>
            <th class="col-date">Updated</th>
            <th class="col-status">Status</th>
            <th class="col-stage">Stage</th>
            <th class="col-actions">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="f in paginated" :key="f.factor" :class="scoreRowClass(f.quality_score)" @click="router.push(`/factor/${encodeURIComponent(f.factor)}`)" style="cursor: pointer">
            <td class="col-select"><input type="checkbox" :checked="selectedFactors.has(f.factor)" @click.stop="toggleFactorSelection(f.factor)" /></td>
            <td class="col-name">
              <span class="fav-star" :class="{ active: favorites.has(f.factor) }" @click.stop="toggleFavorite(f.factor)" :title="favorites.has(f.factor) ? 'Remove favorite' : 'Add favorite'">★</span>
              <span class="factor-name" @click="router.push(`/factor/${encodeURIComponent(f.factor)}`)">{{ f.factor }}</span>
            </td>
            <td class="col-cat"><span class="badge" :class="'cat-' + f.category.toLowerCase().replace(/\s+/g, '-')">{{ f.category }}</span></td>
            <td class="col-type"><span class="type-badge" :class="'type-' + f.factor_type">{{ f.factor_type === 'cross_sectional' ? 'CS' : f.factor_type === 'hybrid' ? 'Hybrid' : 'TS' }}</span></td>
            <td class="col-num" :class="icClass(f.ic_mean)">{{ f.ic_mean != null ? (f.ic_mean * 100).toFixed(2) + '%' : '—' }}</td>
            <td class="col-num">{{ f.ic_ir != null ? f.ic_ir.toFixed(2) : '—' }}</td>
            <td class="col-num">{{ f.ic_positive_ratio != null ? (f.ic_positive_ratio * 100).toFixed(0) + '%' : '—' }}</td>
            <td class="col-num" :class="scoreClass(f.quality_score)">{{ f.ic_mean != null ? f.quality_score.toFixed(0) : '—' }}</td>
            <td class="col-num" :title="f.health_alerts?.length ? f.health_alerts.join('\n') : f.health_status">
              <span v-if="f.health_checked_at" :title="f.health_alerts?.length ? f.health_alerts.join('\n') : 'Healthy'">
                {{ healthIcon(f.health_status) }}
              </span>
              <span v-else class="health-unknown">—</span>
            </td>
            <td class="col-num">{{ f.symbol_count != null ? f.symbol_count : '—' }}</td>
            <td class="col-num">{{ f.date_count != null ? f.date_count : '—' }}</td>
            <td class="col-num">
              <template v-if="getFamily(f.factor) && getFamily(f.factor)!.count >= 2">
                <span class="family-name-cell">{{ getFamily(f.factor)!.base }}</span>
              </template>
              <span v-else>—</span>
            </td>
            <td class="col-num" :class="{ negative: f.coverage != null && f.coverage < 0.5 }" :title="f.coverage != null ? (f.coverage * 100).toFixed(1) + '% coverage' : 'No coverage data'">{{ f.coverage != null ? (f.coverage * 100).toFixed(0) + '%' : '—' }}</td>
            <td class="col-date" :class="{ stale: isStale(f.computed_at) }">{{ fmtComputed(f.computed_at) }}</td>
            <td class="col-status">
              <span class="status-badge" :class="'status-' + f.status" @click="toggleStatus(f.factor)" style="cursor:pointer" :title="'Click to ' + (f.status === 'active' ? 'deactivate' : 'activate')">{{ f.status }}</span>
            </td>
            <td class="col-stage">
              <span class="stage-badge" :class="'stage-' + f.workflow_stage" @click="advanceStage(f)" :title="'Click to advance to ' + stageInfo(nextStage(f.workflow_stage)).label" style="cursor:pointer">
                {{ stageInfo(f.workflow_stage).icon }} {{ stageInfo(f.workflow_stage).label }}
              </span>
            </td>
            <td class="col-actions" @click.stop>
              <button class="btn btn-xs" @click="router.push(`/factor/${encodeURIComponent(f.factor)}`)" title="View IC Analysis">IC</button>
              <button class="btn btn-xs btn-backtest" @click="router.push(`/factor/${encodeURIComponent(f.factor)}/backtest`)" title="Backtest">BT</button>
              <button v-if="getFamily(f.factor)?.count >= 2" class="btn btn-xs" @click="compareFamily(f)" title="Compare all family variants">Fam</button>
              <button class="btn btn-xs btn-history" @click="viewChangeHistory(f.factor)" title="View change history">📋</button>
              <button class="btn btn-xs btn-danger" @click="deleteFactor(f)" title="Delete">Del</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    </template> <!-- End Active View -->

    <!-- Save Preset Modal -->
    <div v-if="showSavePreset" class="modal-overlay" @click.self="showSavePreset = false">
      <div class="preset-modal">
        <h3>Save Filter Preset</h3>
        <div class="form-group">
          <label>Name</label>
          <input v-model="presetName" class="af-input" placeholder="e.g., Strong IC Factors" />
        </div>
        <div v-if="presetError" class="error-text">{{ presetError }}</div>
        <div class="modal-actions">
          <button class="btn btn-sm" @click="showSavePreset = false">Cancel</button>
          <button class="btn btn-sm btn-primary" :disabled="presetSubmitting" @click="confirmSavePreset">
            {{ presetSubmitting ? 'Saving...' : 'Save' }}
          </button>
        </div>
      </div>
    </div>

    <!-- Pagination -->
    <Pagination v-model:page="currentPage" v-model:pageSize="pageSize" :total="sorted.length" />

    <!-- Compute History -->
    <div v-if="showHistory" class="history-section" style="margin-top: 16px;">
      <div class="card table-card">
        <div class="history-header">
          <span class="card-title">Compute History ({{ computeJobs.length }})</span>
          <button class="btn btn-xs" @click="loadComputeHistory()">↻ Refresh</button>
        </div>
        <table class="af history-table" v-if="computeJobs.length">
          <thead>
            <tr><th>Time</th><th>Stock Pool</th><th>Status</th><th>Progress</th><th>Duration</th><th>Factors</th><th></th></tr>
          </thead>
          <tbody>
            <tr v-for="job in computeJobs" :key="job.id">
              <td class="date-cell">{{ fmtDate(job.created_at) }}</td>
              <td>{{ job.stock_pool }}</td>
              <td><span class="status-badge" :class="'status-' + job.status">{{ job.status }}</span></td>
              <td>
                <div class="mini-bar"><div class="mini-bar-fill" :style="{ width: job.progress + '%', background: job.status === 'completed' ? 'var(--green)' : job.status === 'failed' ? 'var(--red)' : 'var(--primary)' }"></div></div>
                <span class="mini-pct">{{ job.progress }}%</span>
              </td>
              <td>{{ fmtDuration(job.duration_seconds) }}</td>
              <td>{{ job.computed_factors }}/{{ job.total_factors }}</td>
              <td class="actions-cell">
                <button class="btn btn-xs" @click="viewLogs(job)">Logs</button>
                <button class="btn btn-xs btn-danger" @click="deleteJob(job)">Del</button>
              </td>
            </tr>
          </tbody>
        </table>
        <div v-else class="empty">No compute jobs yet.</div>
      </div>
    </div>

    <!-- Log Modal -->
    <div v-if="showLogModal" class="modal-overlay" @click.self="showLogModal = false">
      <div class="modal">
        <div class="modal-header">
          <h3>Logs — {{ modalJobName }}</h3>
          <button class="close-btn" @click="showLogModal = false">✕</button>
        </div>
        <div class="modal-logs">
          <div v-for="(entry, i) in modalLogs" :key="i" :class="logClass(entry.msg)" class="log-entry">
            <span class="log-ts">{{ entry.ts }}</span>
            <span class="log-msg">{{ entry.msg }}</span>
          </div>
          <div v-if="!modalLogs.length" class="empty">No logs available.</div>
        </div>
      </div>
    </div>

    <!-- Change History Modal -->
    <div v-if="showChangeHistory" class="modal-overlay" @click.self="showChangeHistory = false">
      <div class="modal">
        <div class="modal-header">
          <h3>📋 Change History — {{ changeHistoryFactor }}</h3>
          <button class="close-btn" @click="showChangeHistory = false">✕</button>
        </div>
        <div v-if="changeHistoryLoading" class="empty">Loading...</div>
        <div v-else-if="!changeHistory.length" class="empty">No changes recorded yet.</div>
        <table v-else class="af change-log-table">
          <thead><tr><th>Time</th><th>Type</th><th>Old</th><th>New</th></tr></thead>
          <tbody>
            <tr v-for="c in changeHistory" :key="c.id">
              <td class="mono">{{ fmtChangeDate(c.created_at) }}</td>
              <td><span class="change-type">{{ changeTypeLabel(c.change_type) }}</span></td>
              <td class="mono">{{ c.old_value ? JSON.stringify(c.old_value) : '—' }}</td>
              <td class="mono">{{ c.new_value ? JSON.stringify(c.new_value) : '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- New Factor Modal -->
    <div v-if="showNewFactor" class="modal-overlay" @click.self="showNewFactor = false">
      <div class="modal modal-wide">
        <h3>New Factor</h3>

        <!-- Tabs -->
        <div class="new-factor-tabs">
          <button class="nf-tab" :class="{ active: newFactorTab === 'register' }" @click="newFactorTab = 'register'">Register</button>
          <button class="nf-tab" :class="{ active: newFactorTab === 'expression' }" @click="newFactorTab = 'expression'">Expression</button>
        </div>

        <!-- Tab 1: Register (existing) -->
        <template v-if="newFactorTab === 'register'">
          <div class="form-group">
            <label>Factor Name</label>
            <input v-model="newFactor.name" placeholder="e.g., my_custom_momentum" />
          </div>
          <div class="form-group">
            <label>Category</label>
            <select v-model="newFactor.category">
              <option value="momentum">Momentum</option>
              <option value="value">Value</option>
              <option value="quality">Quality</option>
              <option value="volatility">Volatility</option>
              <option value="liquidity">Liquidity</option>
              <option value="technical">Technical</option>
              <option value="fundamental">Fundamental</option>
              <option value="other">Other</option>
            </select>
          </div>
          <div class="form-group">
            <label>Description</label>
            <input v-model="newFactor.description" placeholder="Brief description of the factor" />
          </div>
          <div class="form-group">
            <label>Formula</label>
            <textarea v-model="newFactor.formula" rows="3" placeholder="e.g., close / open - 1" class="formula-textarea"></textarea>
          </div>
          <div v-if="newFactorError" class="error-msg">{{ newFactorError }}</div>
          <div class="modal-actions">
            <button class="btn btn-sm" @click="showNewFactor = false">Cancel</button>
            <button class="btn btn-primary btn-sm" :disabled="newFactorSubmitting || !newFactor.name" @click="registerFactor">
              {{ newFactorSubmitting ? 'Registering...' : 'Register' }}
            </button>
          </div>
        </template>

        <!-- Tab 2: Expression (custom factor) -->
        <template v-if="newFactorTab === 'expression'">
          <div class="form-group">
            <label>Factor Name</label>
            <input v-model="customExpr.factor_name" placeholder="e.g., custom_momentum_20d" />
          </div>
          <div class="form-group">
            <label>Expression</label>
            <textarea v-model="customExpr.expression" rows="3" placeholder="e.g., close / rolling_mean(close, 20) - 1" class="formula-textarea"></textarea>
          </div>

          <!-- Examples -->
          <div class="expr-examples">
            <span class="expr-examples-label">Examples:</span>
            <button v-for="ex in expressionExamples" :key="ex.expr" class="expr-example-btn" @click="customExpr.expression = ex.expr">
              {{ ex.label }}
            </button>
          </div>

          <!-- Preview button -->
          <button class="btn btn-xs" :disabled="customExprLoading || !customExpr.expression" @click="previewCustomExpression">
            {{ customExprLoading ? 'Computing...' : 'Preview' }}
          </button>

          <!-- Preview results -->
          <div v-if="customExprPreview" class="expr-preview">
            <span class="expr-preview-badge">{{ customExprPreview.row_count }} values · {{ customExprPreview.symbol_count }} symbols · {{ customExprPreview.date_count }} dates</span>
            <table v-if="customExprPreview.preview?.length" class="af expr-table">
              <thead><tr><th>Symbol</th><th>Date</th><th>Value</th></tr></thead>
              <tbody>
                <tr v-for="row in customExprPreview.preview.slice(0, 6)" :key="row.date + row.instrument">
                  <td class="mono">{{ row.instrument }}</td>
                  <td class="mono">{{ row.date }}</td>
                  <td class="mono">{{ row.factor_value?.toFixed(4) }}</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div v-if="customExprError" class="error-msg">{{ customExprError }}</div>
          <div v-if="customExprSuccess" class="success-msg">{{ customExprSuccess }}</div>

          <div class="modal-actions">
            <button class="btn btn-sm" @click="showNewFactor = false">Cancel</button>
            <button class="btn btn-primary btn-sm" :disabled="customExprSaving || !customExpr.expression || !customExpr.factor_name" @click="saveCustomFactor">
              {{ customExprSaving ? 'Saving...' : 'Save to Library' }}
            </button>
          </div>
        </template>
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
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }
.header-actions { display: flex; align-items: center; gap: 8px; }
.compute-badge { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--primary); font-weight: 600; }
.spinner { display: inline-block; width: 14px; height: 14px; border: 2px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

.progress-bar-compact { display: flex; align-items: center; gap: 8px; height: 8px; background: var(--hover); border-radius: 4px; overflow: hidden; margin-bottom: 12px; }
.progress-fill { height: 100%; background: var(--primary); border-radius: 4px; transition: width 0.5s ease; }
.progress-pct { font-size: 11px; font-weight: 600; color: var(--primary); min-width: 32px; }

.toolbar { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
.search-input { flex: 1; min-width: 150px; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; }
.filter-select, .sort-select { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); font-size: 12px; }
.quick-filters { display: flex; gap: 4px; }
.btn-xs.active { background: var(--primary); color: white; }
.table-card { overflow-x: auto; }
.factor-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.factor-table th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.factor-table td { padding: 6px 8px; border-bottom: 1px solid var(--border); }

/* Column alignment */
.factor-table .col-select {
  width: 40px;
  text-align: center;
  padding: 4px;
}
.factor-table .col-select input[type="checkbox"] {
  cursor: pointer;
  accent-color: #3b82f6;
}
.selection-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 12px;
  background: #1e3a5f;
  border-radius: 4px;
  margin-bottom: 8px;
  font-size: 12px;
}
.selection-bar .btn {
  background: #3b82f6;
  color: white;
  border: none;
}
.factor-table .col-name { min-width: 180px; max-width: 250px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.factor-table .col-cat   { min-width: 90px; text-align: center; }
.factor-table .col-type  { min-width: 50px; text-align: center; }
.factor-table .col-num   { min-width: 60px; text-align: right; font-family: var(--mono); font-size: 10px; }
.factor-table .col-date  { min-width: 65px; font-size: 10px; color: var(--text2); white-space: nowrap; }
.factor-table .col-status { min-width: 70px; text-align: center; }
.factor-table .col-stage { min-width: 110px; text-align: center; }
.factor-table .col-actions { min-width: 70px; text-align: right; white-space: nowrap; }

.factor-name { color: var(--primary); cursor: pointer; text-decoration: none; font-weight: 500; }
.factor-name:hover { text-decoration: underline; }

.fav-star { font-size: 12px; cursor: pointer; color: #4b5563; margin-right: 4px; transition: all 0.15s; display: inline-block; }
.fav-star:hover { color: #fbbf24; transform: scale(1.2); }
.fav-star.active { color: #fbbf24; }

.preset-delete { color: var(--red); cursor: pointer; font-weight: 700; margin-left: 4px; font-size: 11px; }
.preset-delete:hover { color: #dc2626; }

.preset-modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; width: 360px; }
.preset-modal h3 { margin: 0 0 16px; font-size: 16px; }
.preset-modal .form-group { margin-bottom: 12px; }
.preset-modal .form-group label { display: block; font-size: 12px; color: var(--text2); margin-bottom: 4px; }
.preset-modal .af-input { width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.preset-modal .error-text { color: var(--red); font-size: 12px; margin-bottom: 8px; }
.preset-modal .modal-actions { display: flex; gap: 8px; justify-content: flex-end; }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }
.type-badge { font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 600; font-family: var(--mono); }
.type-time_series { background: rgba(59,130,246,0.2); color: #60a5fa; }
.type-cross_sectional { background: rgba(168,85,247,0.2); color: #c084fc; }
.type-hybrid { background: rgba(245,158,11,0.2); color: #fbbf24; }
.source-tag { font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 500; }
.status-badge { font-size: 9px; padding: 1px 5px; border-radius: 3px; text-transform: capitalize; }
.status-active { background: #dcfce7; color: #15803d; }
.status-inactive { background: #fee2e2; color: #991b1b; }

.stage-badge { font-size: 10px; padding: 2px 8px; border-radius: 4px; font-weight: 500; display: inline-block; transition: all 0.15s; }
.stage-badge:hover { opacity: 0.8; transform: scale(1.05); }
.stage-discovery { background: #dbeafe; color: #1e40af; }
.stage-evaluation { background: #fef3c7; color: #92400e; }
.stage-backtest { background: #f3e8ff; color: #7e22ce; }
.stage-deployed { background: #dcfce7; color: #15803d; }
.stage-monitoring { background: #e0f2fe; color: #075985; }

.src-pipeline { background: #dbeafe; color: #1e40af; }
.src-mining { background: #f3e8ff; color: #7e22ce; }
.src-manual { background: #f3f4f6; color: #4b5563; }

.positive { color: #059669; font-weight: 500; }
.negative { color: #dc2626; font-weight: 500; }
.score-good { color: #059669; font-weight: 600; }
.score-ok { color: #f59e0b; font-weight: 600; }
.score-weak { color: #dc2626; font-weight: 500; }
.row-good { background: rgba(5, 150, 105, 0.03); }
.row-weak { background: rgba(220, 38, 38, 0.03); }
.col-date.stale { color: #dc2626; }
.health-unknown { color: #64748b; }
.health-summary { font-size: 11px; color: var(--text2); margin-left: 8px; }
.btn-warning { background: #f59e0b; color: white; }
.btn-ghost { background: transparent; border: 1px solid var(--border); color: var(--text2); }
.btn-ghost:hover { background: var(--hover); }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); color: white; }
.btn-danger { background: #dc2626; color: white; }
.btn-danger:hover { background: #b91c1c; }
.btn-backtest { background: rgba(168,85,247,0.2); color: #c084fc; }
.btn-backtest:hover { background: #a855f7; color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; }

.loading { text-align: center; color: var(--text2); padding: 30px; }

/* History */
.history-section { }
.history-header { display: flex; align-items: center; justify-content: space-between; padding: 8px 10px; border-bottom: 1px solid var(--border); }
.history-table { width: 100%; border-collapse: collapse; font-size: 11px; }
.history-table th { text-align: left; padding: 6px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.history-table td { padding: 5px 8px; border-bottom: 1px solid var(--border); }
.mini-bar { display: inline-block; width: 60px; height: 4px; background: var(--hover); border-radius: 2px; overflow: hidden; vertical-align: middle; margin-right: 4px; }
.mini-bar-fill { height: 100%; border-radius: 2px; }
.mini-pct { font-size: 10px; font-family: var(--mono); color: var(--text2); }
.status-completed { background: #dcfce7; color: #15803d; }
.status-failed { background: #fee2e2; color: #991b1b; }
.status-cancelled { background: #fef3c7; color: #92400e; }
.status-running { background: #dbeafe; color: #1e40af; }

/* Family column in table */
.family-name-cell { color: var(--text2); font-family: var(--mono); font-size: 10px; }
.source-tag { font-size: 9px; padding: 1px 5px; border-radius: 3px; background: var(--hover); color: var(--text2); }

/* Log Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.6); display: flex; align-items: center; justify-content: center; z-index: 200; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); width: 80%; max-width: 900px; max-height: 80vh; display: flex; flex-direction: column; }
.modal-header { display: flex; justify-content: space-between; align-items: center; padding: 12px 16px; border-bottom: 1px solid var(--border); }
.modal-header h3 { margin: 0; font-size: 14px; }
.close-btn { background: none; border: none; color: var(--text2); cursor: pointer; font-size: 16px; }
.close-btn:hover { color: var(--text); }
.modal-logs { flex: 1; overflow-y: auto; background: #0d1117; font-family: var(--mono); font-size: 10px; padding: 8px; max-height: 60vh; }
.log-entry { display: flex; gap: 8px; line-height: 1.6; }
.log-ts { color: #6b7280; flex-shrink: 0; min-width: 60px; }
.log-msg { color: #d1d5db; }
.log-success .log-msg { color: #34d399; font-weight: 600; }
.log-warn .log-msg { color: #fbbf24; }
.log-phase .log-msg { color: #60a5fa; font-weight: 600; }
.log-info .log-msg { color: #a78bfa; }
.log-sep .log-msg { color: #4b5563; }
.log-summary .log-msg { color: #c084fc; }

/* New Factor Modal */
.modal-wide { width: 480px; max-width: 90vw; padding: 24px; }
.modal-wide h3 { margin: 0 0 16px; font-size: 15px; }
.form-group { margin-bottom: 14px; }
.form-group label { display: block; font-size: 12px; color: var(--text2); margin-bottom: 6px; font-weight: 500; }
.form-group input, .form-group select { width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 13px; box-sizing: border-box; }
.form-group input:focus, .form-group select:focus { outline: none; border-color: var(--primary); }
.modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
.error-msg { font-size: 11px; color: #dc2626; margin-top: 8px; }
.formula-textarea { font-family: var(--mono); font-size: 12px; resize: vertical; min-height: 60px; width: 100%; box-sizing: border-box; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); }
.formula-textarea:focus { outline: none; border-color: var(--primary); }

/* New Factor Modal Tabs */
.new-factor-tabs { display: flex; gap: 4px; margin-bottom: 16px; border-bottom: 1px solid var(--border); }
.nf-tab { padding: 6px 14px; border: none; background: none; color: var(--text2); cursor: pointer; font-size: 12px; border-bottom: 2px solid transparent; }
.nf-tab:hover { color: var(--text); }
.nf-tab.active { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; }

/* Expression Examples */
.expr-examples { display: flex; align-items: center; gap: 4px; margin: 8px 0 12px; flex-wrap: wrap; }
.expr-examples-label { font-size: 11px; color: var(--text2); }
.expr-example-btn { padding: 2px 8px; border: 1px solid var(--border); border-radius: 4px; background: none; color: var(--text2); font-size: 10px; cursor: pointer; }
.expr-example-btn:hover { border-color: var(--primary); color: var(--primary); }

/* Expression Preview */
.expr-preview { margin: 12px 0; }
.expr-preview-badge { font-size: 10px; padding: 2px 8px; background: var(--primary); color: white; border-radius: 10px; font-weight: 600; }
.expr-table { width: 100%; margin-top: 8px; font-size: 11px; border-collapse: collapse; }
.expr-table th { text-align: left; padding: 3px 6px; color: var(--text2); font-weight: 600; font-size: 10px; border-bottom: 1px solid var(--border); }
.expr-table td { padding: 2px 6px; border-bottom: 1px solid var(--border); }
.success-msg { font-size: 11px; color: #059669; margin-top: 8px; }

/* Change History */
.btn-history { background: rgba(245,158,11,0.15); color: #f59e0b; }
.btn-history:hover { background: rgba(245,158,11,0.3); }
.change-log-table { font-size: 11px; width: 100%; }
.change-log-table td { padding: 4px 6px; border-bottom: 1px solid var(--border); }
.change-type { font-size: 10px; padding: 1px 6px; background: rgba(64,158,255,0.15); color: var(--primary); border-radius: 3px; }

/* Registry Tabs */
.registry-tabs { display: flex; gap: 4px; margin-bottom: 12px; }
.reg-tab { padding: 6px 14px; border: 1px solid var(--border); border-radius: 6px 6px 0 0; background: var(--card); color: var(--text2); cursor: pointer; font-size: 12px; }
.reg-tab.active { background: var(--primary); color: white; border-color: var(--primary); }
.reg-tab:hover:not(.active) { background: var(--hover); }

/* Trash View */
.deleted-row { opacity: 0.6; }
.deleted-row:hover { opacity: 1; }
.btn-restore { background: rgba(5,150,105,0.15); color: #059669; }
.btn-restore:hover { background: rgba(5,150,105,0.3); }
.trash-toolbar { display: flex; gap: 8px; margin-bottom: 8px; }
.trash-toolbar .search-input { max-width: 300px; }
</style>
