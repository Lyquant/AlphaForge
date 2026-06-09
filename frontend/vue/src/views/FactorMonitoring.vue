<script setup lang="ts">
/**
 * Factor Monitoring — health dashboard with IC drift detection.
 */
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { advancedAnalysisApi, factorsApi } from '@/services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const router = useRouter()

const factors = ref<any[]>([])
const loading = ref(false)
const checkAllLoading = ref(false)
const stockPool = ref('')
const pools = ref<any[]>([])

const stats = computed(() => {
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

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch { /* ignored */ }
}

async function loadMonitoring() {
  loading.value = true
  try {
    const resp = await advancedAnalysisApi.listMonitoring(stockPool.value || '', 500) as any
    factors.value = (resp.factors || []).sort((a: any, b: any) => (a.factor_name || '').localeCompare(b.factor_name || ''))
  } catch { /* ignored */ }
  finally { loading.value = false }
}

async function checkAll() {
  checkAllLoading.value = true
  try {
    await advancedAnalysisApi.checkAllMonitoring(stockPool.value || '', 60)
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
  } catch { /* ignored */ }
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }
function fmtNum(v: number | null) { return v != null ? v.toFixed(4) : '—' }

function statusIcon(status: string) {
  if (status === 'healthy') return '✓'
  if (status === 'warning') return '⚠'
  if (status === 'critical') return '✗'
  return '?'
}

onMounted(async () => { await loadPools(); await loadMonitoring() })
// Auto-refresh monitoring data every 30s if there are unhealthy factors
let refreshTimer: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  refreshTimer = setInterval(async () => {
    const hasUnhealthy = factors.value.some(f => f.status === 'warning' || f.status === 'critical')
    if (hasUnhealthy) await loadMonitoring()
  }, 30000)
})
onUnmounted(() => { if (refreshTimer) clearInterval(refreshTimer) })
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Factor Monitoring</h2>
        <span class="stats">Health checks & IC drift detection for all factors</span>
      </div>
      <div style="display: flex; gap: 8px; align-items: center;">
        <select v-model="stockPool" class="pool-select" @change="loadMonitoring">
          <option value="">All Pools</option>
          <option v-for="p in pools" :key="p.name" :value="p.name">{{ p.name }}</option>
        </select>
        <button class="btn btn-primary btn-sm" :disabled="checkAllLoading" @click="checkAll">
          {{ checkAllLoading ? 'Checking...' : 'Check All' }}
        </button>
        <button class="btn btn-sm" @click="loadMonitoring">↻ Refresh</button>
      </div>
    </div>

    <!-- Stats Cards -->
    <div class="stats-row">
      <div class="stat-card"><span class="stat-value" style="color: var(--green)">{{ stats.healthy }}</span><span class="stat-label">Healthy</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--amber)">{{ stats.warning }}</span><span class="stat-label">Warning</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--red)">{{ stats.critical }}</span><span class="stat-label">Critical</span></div>
      <div class="stat-card"><span class="stat-value">{{ stats.notChecked }}</span><span class="stat-label">Not Checked</span></div>
      <div class="stat-card"><span class="stat-value">{{ stats.total }}</span><span class="stat-label">Total</span></div>
    </div>

    <!-- Table -->
    <div v-if="loading" class="loading">Loading...</div>
    <div v-else-if="factors.length === 0" class="empty-state">
      <p>No factors with IC data yet. Run factor analysis to populate monitoring data.</p>
    </div>
    <div v-else class="card table-card">
      <table class="af">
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
          <tr v-for="f in factors" :key="f.factor_name" class="clickable-row" @click="router.push(`/factor/${encodeURIComponent(f.factor_name)}`)">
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

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }
.pool-select { padding: 4px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 12px; }

.stats-row { display: flex; gap: 8px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; text-align: center; }
.stat-value { font-size: 22px; font-weight: 700; display: block; }
.stat-label { font-size: 11px; color: var(--text2); }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.table-card { overflow-x: auto; padding: 0; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.clickable-row:hover td { background: var(--hover); }

.status-badge { font-size: 10px; padding: 2px 8px; border-radius: 3px; color: white; text-transform: capitalize; }
.status-healthy { background: var(--green); }
.status-warning { background: var(--amber); }
.status-critical { background: var(--red); }
.status-not_checked { background: #555; }
.status-unknown { background: #666; }

.alert-badge { display: inline-block; font-size: 10px; padding: 1px 6px; background: #fef2f2; color: #dc2626; border-radius: 3px; margin-right: 4px; margin-bottom: 2px; }
.text-muted { color: var(--text2); }

.loading { text-align: center; padding: 60px; color: var(--text2); }
.empty-state { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 12px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.btn-xs:hover { opacity: 0.85; }
</style>
