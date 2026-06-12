<script setup lang="ts">
/**
 * Factor Monitoring — health dashboard with IC drift detection.
 * List→Detail pattern: history list → click to view detail with IC drift chart.
 */
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { advancedAnalysisApi, factorsApi, analysisJobsApi } from '@/services/factors'
import { useFormatting } from '@/composables'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const router = useRouter()
const { fmtDuration } = useFormatting()

interface MonitoringJob {
  id: string
  name: string
  status: string
  n_factors: number
  healthy: number
  warning: number
  critical: number
  top_drift_factor: string
  max_drift: number
  duration_seconds: number
  created_at: string
  completed_at: string | null
  error: string | null
}

const jobs = ref<MonitoringJob[]>([])
const jobsLoading = ref(false)
const searchQuery = ref('')
const statusFilter = ref('')
const currentView = ref<'list' | 'detail'>('list')

// ── Job List ──
async function loadJobs() {
  jobsLoading.value = true
  try {
    const resp = await analysisJobsApi.list('monitoring_check') as any
    jobs.value = (resp.jobs || []).map((j: any) => {
      const r = j.result || {}
      const summary = r.summary || {}
      const topDrift = (r.factors || []).sort((a: any, b: any) => Math.abs(b.ic_drift || 0) - Math.abs(a.ic_drift || 0))[0]
      return {
        id: j.id,
        name: j.name,
        status: j.status,
        n_factors: r.factors?.length || 0,
        healthy: summary.healthy || 0,
        warning: summary.warning || 0,
        critical: summary.critical || 0,
        top_drift_factor: topDrift?.factor_name || '—',
        max_drift: topDrift?.ic_drift || 0,
        duration_seconds: j.duration_seconds || 0,
        created_at: j.created_at?.slice(0, 19).replace('T', ' ') || '',
        completed_at: j.completed_at?.slice(0, 19).replace('T', ' ') || null,
        error: j.error,
      }
    })
  } catch(_e) { /* ignored */ }
  finally { jobsLoading.value = false }
}

const filteredJobs = computed(() => {
  let result = [...jobs.value]
  if (statusFilter.value) result = result.filter(j => j.status === statusFilter.value)
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    result = result.filter(j => j.name.toLowerCase().includes(q) || j.id.toLowerCase().includes(q) || j.top_drift_factor.toLowerCase().includes(q))
  }
  return result
})

const stats = computed(() => ({
  total: jobs.value.length,
  completed: jobs.value.filter(j => j.status === 'completed').length,
  failed: jobs.value.filter(j => j.status === 'failed').length,
}))

function viewJob(id: string) {
  currentView.value = 'detail'
  loadJobDetail(id)
}

async function deleteJob(id: string) {
  if (!confirm('Delete this monitoring check?')) return
  try { await analysisJobsApi.delete(id); await loadJobs() } catch(_e) { /* ignored */ }
}

async function loadJobDetail(id: string) {
  try {
    const resp = await analysisJobsApi.get(id) as any
    jobDetail.value = resp.result || null
    jobParams.value = resp.params || {}
    await nextTick()
  } catch(_e) { /* ignored */ }
}

// ── Detail ──
const jobDetail = ref<any>(null)
const jobParams = ref<any>({})

// ── Live Monitoring (current state) ──
const factors = ref<any[]>([])
const loading = ref(false)
const checkAllLoading = ref(false)
const stockPool = ref('')
const pools = ref<any[]>([])

// ── Schedule ──
const schedules = ref<any[]>([])
const showScheduleForm = ref(false)
const scheduleForm = ref({ frequency: 'daily', time_utc: '02:00', alert_threshold: 'warning' })
const scheduleLoading = ref(false)

async function loadSchedules() {
  try {
    const resp = await advancedAnalysisApi.listSchedules() as any
    schedules.value = (resp.schedules || []).filter((s: any) => s.active)
  } catch(_e) { /* ignored */ }
}

async function saveSchedule() {
  scheduleLoading.value = true
  try {
    await advancedAnalysisApi.scheduleMonitoring(scheduleForm.value)
    await loadSchedules()
    showScheduleForm.value = false
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Failed to schedule')
  } finally { scheduleLoading.value = false }
}

async function deleteSchedule(id: string) {
  try {
    await advancedAnalysisApi.deleteSchedule(id)
    await loadSchedules()
  } catch(_e) { /* ignored */ }
}

// ── Alerts ──
const alerts = ref<any[]>([])
const alertsExpanded = ref(false)

async function loadAlerts() {
  try {
    const resp = await advancedAnalysisApi.listAlerts({ status: 'active', limit: 20 }) as any
    alerts.value = resp.alerts || []
  } catch(_e) { /* ignored */ }
}

async function acknowledgeAlert(factorName: string) {
  try {
    await advancedAnalysisApi.acknowledgeAlert(factorName)
    await loadAlerts()
  } catch(_e) { /* ignored */ }
}

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch(_e) { /* ignored */ }
}

async function loadMonitoring() {
  loading.value = true
  try {
    const resp = await advancedAnalysisApi.listMonitoring(stockPool.value || '', 500) as any
    factors.value = (resp.factors || []).sort((a: any, b: any) => (a.factor_name || '').localeCompare(b.factor_name || ''))
  } catch(_e) { /* ignored */ }
  finally { loading.value = false }
}

async function checkAll() {
  checkAllLoading.value = true
  try {
    const resp = await advancedAnalysisApi.checkAllMonitoring(stockPool.value || '', 60) as any

    // Save to analysisJobsApi for history
    const summary = resp.summary || {}
    await analysisJobsApi.create({
      type: 'monitoring_check',
      name: `Health Check: ${stockPool.value || 'All'} (${summary.healthy || 0}✓ ${summary.warning || 0}⚠ ${summary.critical || 0}✗)`,
      params: { stock_pool: stockPool.value, lookback: 60 },
      result: resp,
    })
    await loadJobs()
    await loadMonitoring()
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Batch check failed')
  }
  finally { checkAllLoading.value = false }
}

async function checkOne(factor: any) {
  try {
    await advancedAnalysisApi.checkMonitoring(factor.factor_name, { stock_pool: stockPool.value || '', lookback: 60 })
    await loadMonitoring()
  } catch(_e) { /* ignored */ }
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }
function fmtNum(v: number | null) { return v != null ? v.toFixed(4) : '—' }

function statusIcon(status: string) {
  if (status === 'healthy') return '✓'
  if (status === 'warning') return '⚠'
  if (status === 'critical') return '✗'
  return '?'
}

// ── Current state stats ──
const liveStats = computed(() => {
  const s = { healthy: 0, warning: 0, critical: 0, notChecked: 0, total: factors.value.length }
  for (const f of factors.value) {
    const st = f.status || 'not_checked'
    if (st === 'healthy') s.healthy++
    else if (st === 'warning') s.warning++
    else if (st === 'critical') s.critical++
    else s.notChecked++
  }
  return s
})

// ── Monitoring table filter/search ──
const monitoringSearch = ref('')
const monitoringStatusFilter = ref('')

const filteredFactors = computed(() => {
  let result = [...factors.value]
  if (monitoringStatusFilter.value) result = result.filter(f => f.status === monitoringStatusFilter.value)
  if (monitoringSearch.value) {
    const q = monitoringSearch.value.toLowerCase()
    result = result.filter(f => f.factor_name.toLowerCase().includes(q))
  }
  return result
})

onMounted(async () => {
  await loadPools()
  await loadJobs()
  await loadMonitoring()
  await loadSchedules()
  await loadAlerts()
  window.addEventListener('resize', handleResize)
})

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  if (refreshTimer) clearInterval(refreshTimer)
})

let refreshTimer: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  refreshTimer = setInterval(async () => {
    const hasUnhealthy = factors.value.some(f => f.status === 'warning' || f.status === 'critical')
    if (hasUnhealthy) await loadMonitoring()
  }, 30000)
})

import * as echarts from 'echarts'
let driftChart: echarts.ECharts | null = null
let timelineChart: echarts.ECharts | null = null

// ── IC Drift Timeline ──
const icTimeline = ref<any[]>([])
const icTimelineLoading = ref(false)

async function loadICTimeline() {
  if (icTimelineLoading.value || icTimeline.value.length > 0) return
  icTimelineLoading.value = true
  try {
    // Build timeline from monitoring log
    const resp = await advancedAnalysisApi.listMonitoring(stockPool.value || '', 500) as any
    const factors = (resp.factors || []).filter((f: any) => f.check_date && f.recent_ic_mean != null)
    // Group by date, get avg IC for unhealthy factors
    const byDate: Record<string, { date: string; healthy: number; warning: number; critical: number; avg_ic: number }> = {}
    for (const f of factors) {
      const date = f.check_date?.slice(0, 10)
      if (!date) continue
      if (!byDate[date]) byDate[date] = { date, healthy: 0, warning: 0, critical: 0, avg_ic: 0 }
      if (f.status === 'healthy') byDate[date].healthy++
      else if (f.status === 'warning') byDate[date].warning++
      else if (f.status === 'critical') byDate[date].critical++
    }
    icTimeline.value = Object.values(byDate).sort((a, b) => a.date.localeCompare(b.date)).slice(-30)
    await nextTick()
    renderICTimeline()
  } catch(_e) { /* ignored */ }
  finally { icTimelineLoading.value = false }
}

function renderICTimeline() {
  const el = document.getElementById('ic-timeline-chart')
  if (!el || icTimeline.value.length === 0) return
  timelineChart?.dispose()
  timelineChart = echarts.init(el)

  const dates = icTimeline.value.map(d => d.date.slice(5))
  const healthy = icTimeline.value.map(d => d.healthy)
  const warning = icTimeline.value.map(d => d.warning)
  const critical = icTimeline.value.map(d => d.critical)

  timelineChart.setOption({
    title: { text: 'Health Check Trend (last 30 checks)', textStyle: { fontSize: 11, color: '#6b7280' } },
    tooltip: { trigger: 'axis' },
    legend: { top: 0, textStyle: { fontSize: 10 } },
    grid: { top: 28, right: 12, bottom: 24, left: 36 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 8, rotate: 30 } },
    yAxis: { type: 'value', axisLabel: { fontSize: 9 } },
    series: [
      { name: 'Healthy', type: 'bar', stack: 'total', data: healthy, itemStyle: { color: '#059669' } },
      { name: 'Warning', type: 'bar', stack: 'total', data: warning, itemStyle: { color: '#f59e0b' } },
      { name: 'Critical', type: 'bar', stack: 'total', data: critical, itemStyle: { color: '#dc2626' } },
    ],
  })
}

function handleResize() { driftChart?.resize(); timelineChart?.resize() }

function renderDriftChart() {
  const el = document.getElementById('drift-chart')
  if (!el || !jobDetail.value?.factors) return
  driftChart?.dispose()
  driftChart = echarts.init(el)

  const factors = (jobDetail.value.factors || [])
    .filter((f: any) => f.ic_drift != null)
    .sort((a: any, b: any) => Math.abs(b.ic_drift) - Math.abs(a.ic_drift))
    .slice(0, 30)

  if (!factors.length) return

  const names = factors.map((f: any) => f.factor_name)
  const drifts = factors.map((f: any) => +(f.ic_drift * 100).toFixed(2))

  driftChart.setOption({
    grid: { top: 10, right: 16, bottom: 60, left: 120 },
    xAxis: { type: 'value', axisLabel: { fontSize: 9, formatter: (v: number) => v.toFixed(2) + '%' } },
    yAxis: { type: 'category', data: names, axisLabel: { fontSize: 9, width: 110, overflow: 'truncate' } },
    tooltip: { trigger: 'axis', formatter: (arr: any[]) => `${arr[0]?.name}<br/>Drift: ${arr[0]?.value?.toFixed(2)}%` },
    series: [{
      type: 'bar', data: drifts, barMaxWidth: 14,
      itemStyle: { color: (p: any) => Math.abs(p.value) > 2 ? '#dc2626' : Math.abs(p.value) > 1 ? '#f59e0b' : '#059669' },
    }],
  })
}
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Factor Monitoring</h2>
        <span class="stats">{{ currentView === 'list' ? 'Health check history & IC drift detection' : `Health check: ${jobParams.stock_pool || 'All'}` }}</span>
      </div>
      <div style="display: flex; gap: 8px; align-items: center;">
        <button v-if="currentView !== 'list'" class="btn btn-sm" @click="currentView = 'list'; jobDetail = null">← Back</button>
        <button v-if="currentView === 'list'" class="btn btn-sm" @click="router.push('/factor-registry')">Registry</button>
      </div>
    </div>

    <!-- ═══ List View ═══ -->
    <template v-if="currentView === 'list'">
      <div class="stats-row">
        <div class="stat-card"><span class="stat-value">{{ stats.total }}</span><span class="stat-label">Total Checks</span></div>
        <div class="stat-card"><span class="stat-value" style="color: var(--green)">{{ stats.completed }}</span><span class="stat-label">Completed</span></div>
        <div class="stat-card"><span class="stat-value" style="color: var(--red)">{{ stats.failed }}</span><span class="stat-label">Failed</span></div>
      </div>

      <!-- Live State Summary -->
      <div class="live-stats-row">
        <span class="live-label">Current:</span>
        <span style="color: var(--green)">🟢 {{ liveStats.healthy }}</span>
        <span style="color: var(--amber)">🟡 {{ liveStats.warning }}</span>
        <span style="color: var(--red)">🔴 {{ liveStats.critical }}</span>
        <span style="color: var(--text2)">⬜ {{ liveStats.notChecked }}</span>
        <button class="btn btn-xs btn-outline" @click="showScheduleForm = !showScheduleForm" style="margin-left: 12px;">⏰ Schedule</button>
      </div>

      <!-- IC Drift Timeline -->
      <div class="card" style="margin: 12px 0;">
        <div class="card-header">
          <span class="card-title">Health Check Trend</span>
          <button class="btn btn-xs" :disabled="icTimelineLoading" @click="loadICTimeline()">
            {{ icTimeline.value.length > 0 ? '↻ Refresh' : 'Load Trend' }}
          </button>
        </div>
        <div v-if="icTimeline.value.length === 0 && !icTimelineLoading" class="empty">Click "Load Trend" to see health check history.</div>
        <div id="ic-timeline-chart" style="height: 200px;"></div>
      </div>

      <!-- Alerts -->
      <div v-if="alerts.length > 0" class="alerts-bar" @click="alertsExpanded = !alertsExpanded">
        <span class="alerts-icon">⚠️</span>
        <span class="alerts-text">{{ alerts.length }} active alert{{ alerts.length > 1 ? 's' : '' }} — click to view</span>
      </div>
      <div v-if="alertsExpanded && alerts.length > 0" class="alerts-list">
        <div v-for="a in alerts" :key="a.factor_name" class="alert-item">
          <span class="alert-factor">{{ a.factor_name }}</span>
          <span class="alert-msg">{{ a.message }}</span>
          <button class="btn btn-xs" @click.stop="acknowledgeAlert(a.factor_name)">✓</button>
        </div>
      </div>

      <!-- Schedule Form -->
      <div v-if="showScheduleForm" class="schedule-card">
        <div class="card-header"><span class="card-title">Schedule Auto Monitoring</span></div>
        <div class="schedule-form">
          <div class="form-row">
            <label>Frequency</label>
            <select v-model="scheduleForm.frequency">
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
            </select>
          </div>
          <div class="form-row">
            <label>Time (UTC)</label>
            <input v-model="scheduleForm.time_utc" type="time" />
          </div>
          <div class="form-row">
            <label>Alert Threshold</label>
            <select v-model="scheduleForm.alert_threshold">
              <option value="warning">Warning+</option>
              <option value="critical">Critical only</option>
            </select>
          </div>
        </div>
        <div class="schedule-actions">
          <button class="btn btn-sm btn-primary" :disabled="scheduleLoading" @click="saveSchedule">{{ scheduleLoading ? 'Saving...' : 'Save' }}</button>
          <button class="btn btn-sm" @click="showScheduleForm = false">Cancel</button>
        </div>
        <!-- Active schedules -->
        <div v-if="schedules.length > 0" class="active-schedules">
          <span class="label">Active:</span>
          <span v-for="s in schedules" :key="s.id" class="schedule-tag">
            {{ s.frequency }} {{ s.time_utc }} · {{ s.alert_threshold }}
            <button class="tag-close" @click="deleteSchedule(s.id)">×</button>
          </span>
        </div>
      </div>

      <div class="toolbar">
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search checks..." />
        <div class="filter-row">
          <span class="filter-label">Status:</span>
          <button v-for="s in ['completed','failed']" :key="s" class="filter-btn" :class="{ active: statusFilter === s }"
                  @click="statusFilter = statusFilter === s ? '' : s">{{ s }}</button>
          <button class="filter-btn" :class="{ active: statusFilter === '' }" @click="statusFilter = ''">All</button>
        </div>
        <select v-model="stockPool" class="pool-select" @change="loadMonitoring">
          <option value="">All Pools</option>
          <option v-for="p in pools" :key="p.name" :value="p.name">{{ p.name }}</option>
        </select>
        <button class="btn btn-primary btn-sm" :disabled="checkAllLoading" @click="checkAll">
          {{ checkAllLoading ? 'Checking...' : '🏥 Check All' }}
        </button>
      </div>

      <div v-if="jobsLoading && jobs.length === 0" class="loading">Loading...</div>
      <div v-else-if="filteredJobs.length === 0 && jobs.length === 0" class="empty-state">
        <p>No health checks yet. Click "Check All" to run a health check.</p>
      </div>
      <div v-else-if="filteredJobs.length === 0" class="empty-state">No matching checks.</div>
      <div v-else class="card table-card">
        <table class="af">
          <thead>
            <tr>
              <th style="width:100px">ID</th>
              <th>Name</th>
              <th style="width:80px">Factors</th>
              <th style="width:60px" class="center">🟢</th>
              <th style="width:60px" class="center">🟡</th>
              <th style="width:60px" class="center">🔴</th>
              <th>Top Drift Factor</th>
              <th style="width:80px">Max Drift</th>
              <th>Status</th>
              <th style="width:80px">Duration</th>
              <th style="width:140px">Created</th>
              <th style="width:100px">Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id" @click="viewJob(j.id)" class="clickable-row">
              <td class="mono job-id">{{ j.id }}</td>
              <td class="job-name">{{ j.name }}</td>
              <td class="mono">{{ j.n_factors }}</td>
              <td class="mono center" style="color: var(--green)">{{ j.healthy }}</td>
              <td class="mono center" style="color: var(--amber)">{{ j.warning }}</td>
              <td class="mono center" style="color: var(--red)">{{ j.critical }}</td>
              <td class="mono drift-factor">{{ j.top_drift_factor }}</td>
              <td class="mono" :class="Math.abs(j.max_drift) > 0.02 ? 'negative' : ''">{{ j.max_drift != null ? (j.max_drift * 100).toFixed(2) + '%' : '—' }}</td>
              <td><span class="status-badge" :class="'status-' + j.status">{{ j.status }}</span></td>
              <td class="mono">{{ fmtDuration(j.duration_seconds) }}</td>
              <td class="mono">{{ fmtDate(j.created_at) }}</td>
              <td class="actions-cell" @click.stop>
                <button class="btn btn-xs" @click="viewJob(j.id)">View</button>
                <button class="btn btn-xs btn-danger" @click="deleteJob(j.id)">×</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Live Monitoring Table (below history) -->
      <div class="live-section" style="margin-top: 20px;">
        <div class="section-header">
          <h3>Current Factor Health</h3>
          <span class="section-stats">{{ factors.length }} factors · {{ liveStats.notChecked }} not checked</span>
        </div>

        <div class="monitoring-toolbar">
          <input v-model="monitoringSearch" type="text" class="search-input" placeholder="Search factors..." />
          <select v-model="monitoringStatusFilter" class="filter-select">
            <option value="">All Status</option>
            <option value="healthy">🟢 Healthy</option>
            <option value="warning">🟡 Warning</option>
            <option value="critical">🔴 Critical</option>
            <option value="not_checked">⬜ Not Checked</option>
          </select>
          <button class="btn btn-xs" @click="loadMonitoring">↻ Refresh</button>
        </div>

        <div v-if="loading" class="loading">Loading...</div>
        <div v-else-if="factors.length === 0" class="empty-state">
          <p>No factors with IC data yet. Run factor analysis to populate monitoring data.</p>
        </div>
        <div v-else class="card table-card">
          <table class="af monitoring-table">
            <thead>
              <tr>
                <th>Factor</th>
                <th style="width:80px">Status</th>
                <th style="width:80px">Hist IC</th>
                <th style="width:80px">Recent IC</th>
                <th style="width:80px">Drift</th>
                <th>Alerts</th>
                <th style="width:140px">Last Check</th>
                <th style="width:60px">Action</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="f in filteredFactors" :key="f.factor_name" class="clickable-row" @click="router.push(`/factor/${encodeURIComponent(f.factor_name)}`)">
                <td class="mono">{{ f.factor_name }}</td>
                <td>
                  <span class="status-badge" :class="'status-' + f.status">
                    {{ statusIcon(f.status) }} {{ f.status?.replace('_', ' ') || 'unknown' }}
                  </span>
                </td>
                <td class="mono">{{ fmtNum(f.historical_ic_mean) }}</td>
                <td class="mono" :style="{ color: f.recent_ic_mean != null && f.historical_ic_mean != null && ((f.recent_ic_mean > 0 && f.recent_ic_mean < f.historical_ic_mean) || (f.recent_ic_mean < 0 && f.recent_ic_mean > f.historical_ic_mean)) ? '#dc2626' : undefined }">
                  {{ fmtNum(f.recent_ic_mean) }}
                </td>
                <td class="mono" :style="{ color: f.ic_drift != null && Math.abs(f.ic_drift) > 0.02 ? '#dc2626' : undefined }">
                  {{ fmtNum(f.ic_drift) }}
                </td>
                <td>
                  <span v-for="(alert, i) in (f.alerts || [])" :key="i" class="alert-badge">{{ alert }}</span>
                  <span v-if="!f.alerts?.length" class="text-muted">—</span>
                </td>
                <td class="mono">{{ fmtDate(f.check_date || '') }}</td>
                <td>
                  <button class="btn btn-xs" :title="`Check ${f.factor_name}`" @click="checkOne(f)">↻</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>

    <!-- ═══ Detail View ═══ -->
    <template v-if="currentView === 'detail' && jobDetail">
      <!-- Summary Banner -->
      <div class="detail-banner">
        <span class="detail-title">{{ jobDetail.factors?.length || 0 }} Factors Checked</span>
        <span class="detail-metrics">
          <span style="color: var(--green)">🟢 {{ jobDetail.summary?.healthy || 0 }} Healthy</span>
          <span style="color: var(--amber)">🟡 {{ jobDetail.summary?.warning || 0 }} Warning</span>
          <span style="color: var(--red)">🔴 {{ jobDetail.summary?.critical || 0 }} Critical</span>
        </span>
      </div>

      <!-- IC Drift Chart -->
      <div class="card chart-card" style="margin-bottom: 12px;">
        <div class="card-header">
          <span class="card-title">Top IC Drift Factors</span>
          <span class="badge">Top 30 by |drift|</span>
        </div>
        <div id="drift-chart" style="height: 320px;"></div>
      </div>

      <!-- Warning/Critical Factors -->
      <div class="card" style="margin-bottom: 12px;" v-if="jobDetail.factors?.some((f: any) => f.status === 'warning' || f.status === 'critical')">
        <div class="card-header"><span class="card-title">⚠️ Unhealthy Factors</span></div>
        <table class="af">
          <thead><tr><th>Factor</th><th>Status</th><th>Hist IC</th><th>Recent IC</th><th>Drift</th><th>Alerts</th></tr></thead>
          <tbody>
            <tr v-for="f in jobDetail.factors.filter((x: any) => x.status !== 'healthy')" :key="x.factor_name"
                @click="router.push(`/factor/${encodeURIComponent(x.factor_name)}`)" class="clickable-row">
              <td class="mono">{{ f.factor_name }}</td>
              <td><span class="status-badge" :class="'status-' + f.status">{{ statusIcon(f.status) }} {{ f.status }}</span></td>
              <td class="mono">{{ fmtNum(f.historical_ic_mean) }}</td>
              <td class="mono">{{ fmtNum(f.recent_ic_mean) }}</td>
              <td class="mono" :style="{ color: Math.abs(f.ic_drift) > 0.02 ? '#dc2626' : undefined }">{{ fmtNum(f.ic_drift) }}</td>
              <td>
                <span v-for="(a, i) in (f.alerts || [])" :key="i" class="alert-badge">{{ a }}</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- All factors table -->
      <div class="card">
        <div class="card-header"><span class="card-title">All Factors</span></div>
        <div class="monitoring-table-wrap">
          <table class="af">
            <thead><tr><th>Factor</th><th>Status</th><th>Hist IC</th><th>Recent IC</th><th>Drift</th><th>Alerts</th></tr></thead>
            <tbody>
              <tr v-for="f in jobDetail.factors || []" :key="f.factor_name" class="clickable-row"
                  @click="router.push(`/factor/${encodeURIComponent(f.factor_name)}`)">
                <td class="mono">{{ f.factor_name }}</td>
                <td><span class="status-badge" :class="'status-' + f.status">{{ statusIcon(f.status) }} {{ f.status }}</span></td>
                <td class="mono">{{ fmtNum(f.historical_ic_mean) }}</td>
                <td class="mono">{{ fmtNum(f.recent_ic_mean) }}</td>
                <td class="mono">{{ fmtNum(f.ic_drift) }}</td>
                <td>
                  <span v-for="(a, i) in (f.alerts || [])" :key="i" class="alert-badge">{{ a }}</span>
                  <span v-if="!f.alerts?.length" class="text-muted">—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>

    <template v-if="currentView === 'detail' && !jobDetail">
      <div class="empty-state">
        <p>No monitoring data for this check.</p>
        <button class="btn btn-sm" @click="currentView = 'list'">← Back to List</button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }

.pool-select { padding: 4px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 12px; }

/* Stats Row */
.stats-row { display: flex; gap: 8px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; text-align: center; }
.stat-value { font-size: 22px; font-weight: 700; display: block; }
.stat-label { font-size: 11px; color: var(--text2); }

.live-stats-row { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; font-size: 13px; padding: 6px 12px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.live-label { font-size: 11px; color: var(--text2); }

/* Toolbar */
.toolbar { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
.monitoring-toolbar { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
.filter-row { display: flex; align-items: center; gap: 4px; }
.filter-label { font-size: 11px; color: var(--text2); }
.filter-btn { padding: 3px 8px; font-size: 10px; border: 1px solid var(--border); border-radius: 4px; background: var(--card); color: var(--text2); cursor: pointer; }
.filter-btn.active { background: var(--primary); color: white; border-color: var(--primary); }
.search-input { flex: 1; min-width: 150px; padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); }
.filter-select { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); font-size: 12px; }

/* Live Section */
.live-section { }
.section-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.section-header h3 { margin: 0; font-size: 14px; }
.section-stats { font-size: 11px; color: var(--text2); }

/* Tables */
.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-title { font-size: 13px; font-weight: 600; }
.table-card { overflow-x: auto; padding: 0; }
.monitoring-table-wrap { overflow-x: auto; max-height: 400px; overflow-y: auto; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.clickable-row { cursor: pointer; }
.clickable-row:hover td { background: var(--hover); }

.center { text-align: center; }
.job-id { font-weight: 600; font-size: 10px; font-family: var(--mono); }
.job-name { font-weight: 500; }
.drift-factor { max-width: 150px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.actions-cell { white-space: nowrap; }

.status-badge { font-size: 10px; padding: 2px 8px; border-radius: 3px; color: white; text-transform: capitalize; }
.status-healthy { background: var(--green); }
.status-warning { background: var(--amber); }
.status-critical { background: var(--red); }
.status-not_checked { background: #555; }
.status-unknown { background: #666; }
.status-completed { background: var(--green); }
.status-failed { background: var(--red); }

.alert-badge { display: inline-block; font-size: 10px; padding: 1px 6px; background: #fef2f2; color: #dc2626; border-radius: 3px; margin-right: 4px; margin-bottom: 2px; }
.text-muted { color: var(--text2); }
.negative { color: #dc2626; }
.mono { font-family: var(--mono); }

/* Detail View */
.detail-banner { display: flex; align-items: center; justify-content: space-between; padding: 10px 16px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); margin-bottom: 12px; }
.detail-title { font-size: 14px; font-weight: 600; }
.detail-metrics { display: flex; gap: 12px; font-size: 12px; }
.badge { font-size: 10px; padding: 1px 8px; background: var(--primary); color: white; border-radius: 10px; font-weight: 600; }

.chart-card { padding: 10px; }

.loading { text-align: center; padding: 60px; color: var(--text2); }
.empty-state { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.btn-xs.btn-danger { background: var(--red); color: white; }
.btn-xs:hover { opacity: 0.85; }

/* Schedule & Alerts */
.alerts-bar {
  display: flex; align-items: center; gap: 8px; padding: 8px 12px;
  background: #fef2f2; border: 1px solid #fecaca; border-radius: 6px;
  cursor: pointer; font-size: 12px; color: #991b1b; margin-bottom: 8px;
}
.alerts-bar:hover { background: #fee2e2; }
.alerts-list {
  display: flex; flex-direction: column; gap: 4px; margin-bottom: 8px;
}
.alert-item {
  display: flex; align-items: center; gap: 8px; padding: 6px 10px;
  background: var(--card); border: 1px solid var(--border); border-radius: 4px;
  font-size: 11px;
}
.alert-factor { font-family: var(--mono); font-weight: 600; }
.alert-msg { flex: 1; color: var(--text2); }

.schedule-card {
  padding: 12px; background: var(--card); border: 1px solid var(--border);
  border-radius: var(--radius); margin-bottom: 12px;
}
.schedule-form { display: flex; gap: 16px; margin: 8px 0; flex-wrap: wrap; }
.form-row { display: flex; align-items: center; gap: 6px; }
.form-row label { font-size: 11px; color: var(--text2); }
.form-row select, .form-row input {
  padding: 4px 8px; border: 1px solid var(--border); border-radius: 4px;
  background: var(--bg); color: var(--text); font-size: 11px;
}
.schedule-actions { display: flex; gap: 8px; margin-top: 8px; }
.active-schedules { display: flex; align-items: center; gap: 6px; margin-top: 8px; font-size: 11px; }
.active-schedules .label { color: var(--text2); }
.schedule-tag {
  padding: 2px 6px; background: rgba(64,158,255,0.1); border-radius: 4px;
  font-family: var(--mono); font-size: 10px; color: var(--primary);
  display: flex; align-items: center; gap: 4px;
}
.tag-close { background: none; border: none; color: var(--text2); cursor: pointer; font-size: 12px; padding: 0 2px; }
.tag-close:hover { color: #dc2626; }
</style>
