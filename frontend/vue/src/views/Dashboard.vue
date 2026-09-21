<script setup lang="ts">
/**
 * Dashboard — Global landing page with system overview.
 * Shows key metrics, recent activity, and quick links.
 */
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { factorStrategyApi } from '@/services/factors'
import { useFormatting } from '../composables'

const router = useRouter()
const { fmtShort } = useFormatting()

const loading = ref(false)
const stats = ref({
  strategies: 0,
})
const recentActivity = ref<any[]>([])

async function loadDashboard() {
  loading.value = true
  try {
    const sResp = await factorStrategyApi.list().catch(() => ({ strategies: [] }))
    const strategies = (sResp as any)?.strategies || []

    stats.value = {
      strategies: strategies.length,
    }

    // Recent activity
    const activity: any[] = []
    for (const s of strategies.slice(0, 5)) {
      activity.push({ type: 'strategy', label: s.name || 'Strategy', detail: `${(s.factors || s.config?.factors || []).length} factors`, time: s.created_at || '', route: '/factor-strategies' })
    }
    activity.sort((a, b) => (b.time || '').localeCompare(a.time || ''))
    recentActivity.value = activity.slice(0, 8)
  } catch (e) {
    // Silently handle
  } finally {
    loading.value = false
  }
}

function navigate(path: string) {
  router.push(path)
}

onMounted(loadDashboard)
</script>

<template>
  <div class="dashboard">
    <div class="page-header">
      <h2>Dashboard</h2>
      <button class="btn btn-sm btn-ghost" @click="loadDashboard" :disabled="loading">Refresh</button>
    </div>

    <div v-if="loading" class="loading-area"><div class="spinner"></div></div>

    <template v-else>
      <!-- Metric cards -->
      <div class="metric-grid">
        <div class="metric-card" @click="navigate('/factor-strategies')">
          <div class="metric-icon strat-icon">📋</div>
          <div class="metric-body">
            <div class="metric-value">{{ stats.strategies }}</div>
            <div class="metric-label">Strategies</div>
          </div>
          <div class="metric-sub">from factor research</div>
        </div>
        <div class="metric-card" @click="navigate('/factor-registry')">
          <div class="metric-icon">📚</div>
          <div class="metric-body">
            <div class="metric-value">Factors</div>
            <div class="metric-label">Factor Registry</div>
          </div>
          <div class="metric-sub">Browse & screen factors</div>
        </div>
        <div class="metric-card" @click="navigate('/system-health')">
          <div class="metric-icon sys-icon">🔧</div>
          <div class="metric-body">
            <div class="metric-value">System</div>
            <div class="metric-label">Health & Settings</div>
          </div>
          <div class="metric-sub">Server · DB · QMT</div>
        </div>
      </div>

      <div class="dashboard-grid">
        <!-- Quick Links -->
        <div class="card dash-section">
          <h3>Quick Links</h3>
          <div class="quick-links">
            <button class="quick-link" @click="navigate('/factor-screening')">📊 Factor Screening</button>
            <button class="quick-link" @click="navigate('/factor-registry')">📚 Factor Registry</button>
            <button class="quick-link" @click="navigate('/factor-strategies')">📋 Factor Strategies</button>
            <button class="quick-link" @click="navigate('/factor-combination')">🔗 Factor Combination</button>
            <button class="quick-link" @click="navigate('/factor-pools')">🗂️ Factor Pools</button>
            <button class="quick-link" @click="navigate('/system-settings')">⚙️ Settings</button>
          </div>
        </div>

        <!-- Recent Activity -->
        <div class="card dash-section">
          <h3>Recent Activity</h3>
          <div v-if="recentActivity.length" class="activity-list">
            <div v-for="act in recentActivity" :key="act.label" class="activity-item" @click="navigate(act.route)">
              <span class="act-icon">📋</span>
              <div class="act-body">
                <span class="act-label">{{ act.label }}</span>
                <span class="act-detail">{{ act.detail }}</span>
              </div>
              <span class="act-time" v-if="act.time">{{ fmtShort(act.time) }}</span>
            </div>
          </div>
          <div v-else class="dash-empty">
            <p>No recent activity. Start by creating a strategy from factor research.</p>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.dashboard { }
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 20px; }
.loading-area { text-align: center; padding: 80px; }

.metric-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 16px; }
@media (max-width: 900px) { .metric-grid { grid-template-columns: repeat(2, 1fr); } }

.metric-card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 16px; cursor: pointer; transition: all 0.15s; display: flex; flex-direction: column; gap: 6px; }
.metric-card:hover { border-color: var(--primary); box-shadow: 0 2px 8px rgba(0,0,0,0.06); }
.metric-icon { font-size: 24px; }
.metric-body { }
.metric-value { font-size: 24px; font-weight: 700; line-height: 1.2; }
.metric-value.mono { font-family: var(--mono); font-size: 18px; }
.metric-label { font-size: 11px; color: var(--text2); text-transform: uppercase; letter-spacing: 0.04em; }
.metric-sub { font-size: 11px; color: var(--text3); }
.green { color: #059669; }
.red { color: #dc2626; }

.dashboard-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
@media (max-width: 900px) { .dashboard-grid { grid-template-columns: 1fr; } }

.dash-section { padding: 16px; }
.dash-section h3 { margin: 0 0 12px; font-size: 14px; font-weight: 600; }

.quick-links { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.quick-link { padding: 8px 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); cursor: pointer; text-align: left; font-size: 13px; color: var(--text); transition: all 0.12s; }
.quick-link:hover { border-color: var(--primary); color: var(--primary); background: rgba(59,130,246,0.04); }

.activity-list { display: flex; flex-direction: column; gap: 2px; }
.activity-item { display: flex; align-items: center; gap: 10px; padding: 8px; border-radius: 6px; cursor: pointer; transition: background 0.1s; }
.activity-item:hover { background: var(--hover); }
.act-icon { font-size: 16px; flex-shrink: 0; }
.act-body { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.act-label { font-size: 13px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.act-detail { font-size: 11px; color: var(--text2); }
.act-time { font-size: 10px; color: var(--text3); flex-shrink: 0; }

.dash-empty { padding: 24px; text-align: center; color: var(--text2); font-size: 13px; }
.dash-empty p { margin: 0; }

.btn { padding: 5px 12px; border: none; border-radius: 6px; cursor: pointer; font-size: 12px; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-ghost { background: transparent; border: 1px solid var(--border); color: var(--text2); }
.btn-ghost:hover { border-color: var(--text2); color: var(--text); opacity: 1; }

.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
</style>
