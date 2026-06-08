<script setup lang="ts">
/**
 * Factor Monitoring — dashboard for tracking deployed factor health.
 * Shows IC drift, status alerts, and trend analysis.
 */
import { ref, onMounted } from 'vue'
import { advancedAnalysisApi } from '@/services/factors'
import * as echarts from 'echarts'

interface MonitoredFactor {
  factor_name: string
  check_date: string | null
  status: string
  recent_ic_mean: number | null
  historical_ic_mean: number | null
  ic_drift: number | null
  alerts: string[]
}

const factors = ref<MonitoredFactor[]>([])
const loading = ref(false)
const filterStatus = ref('all')
let chart: echarts.ECharts | null = null

const filteredFactors = ref<MonitoredFactor[]>([])

const statusCounts = ref({ healthy: 0, warning: 0, critical: 0, not_checked: 0 })

async function loadMonitoring() {
  loading.value = true
  try {
    const resp = await advancedAnalysisApi.listMonitoring() as any
    factors.value = resp.factors || []

    // Count statuses
    const counts = { healthy: 0, warning: 0, critical: 0, not_checked: 0 }
    for (const f of factors.value) {
      if (f.status in counts) counts[f.status as keyof typeof counts]++
    }
    statusCounts.value = counts

    applyFilter()
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Failed to load')
  } finally {
    loading.value = false
  }
}

function applyFilter() {
  if (filterStatus.value === 'all') {
    filteredFactors.value = factors.value
  } else {
    filteredFactors.value = factors.value.filter(f => f.status === filterStatus.value)
  }
}

function statusIcon(status: string): string {
  switch (status) {
    case 'healthy': return '✅'
    case 'warning': return '⚠️'
    case 'critical': return '🚨'
    case 'not_checked': return '⬜'
    default: return '❌'
  }
}

function statusColor(status: string): string {
  switch (status) {
    case 'healthy': return '#059669'
    case 'warning': return '#f59e0b'
    case 'critical': return '#dc2626'
    default: return '#64748b'
  }
}

async function checkFactorHealth(name: string) {
  try {
    await advancedAnalysisApi.checkMonitoring(name)
    await loadMonitoring()
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Check failed')
  }
}

onMounted(() => { loadMonitoring() })
</script>

<template>
  <div class="monitoring-page">
    <div class="monitoring-header">
      <h2>📡 Factor Monitoring</h2>
      <button class="refresh-btn" @click="loadMonitoring" :disabled="loading">
        {{ loading ? 'Loading...' : '🔄 Refresh' }}
      </button>
    </div>

    <!-- Status summary cards -->
    <div class="status-summary">
      <div class="status-card healthy" @click="filterStatus = 'healthy'" :class="{ active: filterStatus === 'healthy' }">
        <span class="count">{{ statusCounts.healthy }}</span>
        <span class="label">✅ Healthy</span>
      </div>
      <div class="status-card warning" @click="filterStatus = 'warning'" :class="{ active: filterStatus === 'warning' }">
        <span class="count">{{ statusCounts.warning }}</span>
        <span class="label">⚠️ Warning</span>
      </div>
      <div class="status-card critical" @click="filterStatus = 'critical'" :class="{ active: filterStatus === 'critical' }">
        <span class="count">{{ statusCounts.critical }}</span>
        <span class="label">🚨 Critical</span>
      </div>
      <div class="status-card not-checked" @click="filterStatus = 'not_checked'" :class="{ active: filterStatus === 'not_checked' }">
        <span class="count">{{ statusCounts.not_checked }}</span>
        <span class="label">⬜ Not Checked</span>
      </div>
      <div class="status-card all" @click="filterStatus = 'all'" :class="{ active: filterStatus === 'all' }">
        <span class="count">{{ factors.length }}</span>
        <span class="label">All</span>
      </div>
    </div>

    <!-- Factor list -->
    <div class="monitoring-list" v-loading="loading">
      <div v-for="f in filteredFactors" :key="f.factor_name" class="monitoring-item" :style="{ borderLeftColor: statusColor(f.status) }">
        <div class="mi-left">
          <span class="mi-status">{{ statusIcon(f.status) }}</span>
          <span class="mi-name">{{ f.factor_name }}</span>
          <span v-if="f.check_date" class="mi-date">{{ f.check_date.slice(0, 19) }}</span>
        </div>
        <div class="mi-center">
          <div class="mi-metrics">
            <span v-if="f.historical_ic_mean != null" class="mi-ic-hist">Hist IC: {{ f.historical_ic_mean.toFixed(4) }}</span>
            <span v-if="f.recent_ic_mean != null" class="mi-ic-recent">Recent IC: {{ f.recent_ic_mean.toFixed(4) }}</span>
            <span v-if="f.ic_drift != null" class="mi-drift" :class="{ 'drift-bad': Math.abs(f.ic_drift) > 0.01 }">
              Drift: {{ f.ic_drift.toFixed(4) }}
            </span>
          </div>
        </div>
        <div class="mi-right">
          <button class="check-btn" @click="checkFactorHealth(f.factor_name)">Check</button>
        </div>
        <!-- Alerts -->
        <div v-if="f.alerts?.length" class="mi-alerts">
          <div v-for="(alert, i) in f.alerts" :key="i" class="alert-msg">⚠️ {{ alert }}</div>
        </div>
      </div>

      <div v-if="!filteredFactors.length && !loading" class="empty-state">
        <p>No matching factors</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.monitoring-page {
  padding: 20px;
  background: #0f172a;
  min-height: 100vh;
  color: #e2e8f0;
}

.monitoring-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}

.monitoring-header h2 {
  font-size: 20px;
  margin: 0;
}

.refresh-btn {
  background: #3b82f6;
  border: none;
  padding: 8px 16px;
  border-radius: 6px;
  color: white;
  cursor: pointer;
}

.status-summary {
  display: flex;
  gap: 12px;
  margin-bottom: 20px;
}

.status-card {
  padding: 16px 24px;
  border-radius: 8px;
  text-align: center;
  cursor: pointer;
  opacity: 0.6;
  transition: opacity 0.2s;
}

.status-card:hover, .status-card.active { opacity: 1; }

.status-card .count {
  display: block;
  font-size: 28px;
  font-weight: 700;
}

.status-card .label {
  font-size: 12px;
  color: #94a3b8;
}

.status-card.healthy { background: #059669; }
.status-card.warning { background: #f59e0b; }
.status-card.critical { background: #dc2626; }
.status-card.not-checked { background: #475569; }
.status-card.all { background: #3b82f6; }

.monitoring-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.monitoring-item {
  display: flex;
  align-items: center;
  padding: 12px 16px;
  background: #1e293b;
  border-radius: 8px;
  border-left: 4px solid #334155;
  gap: 16px;
}

.mi-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 250px;
}

.mi-status { font-size: 16px; }

.mi-name {
  font-weight: 600;
  font-family: monospace;
}

.mi-date { font-size: 11px; color: #64748b; }

.mi-center { flex: 1; }

.mi-metrics {
  display: flex;
  gap: 16px;
  font-size: 13px;
  font-family: monospace;
}

.mi-drift.drift-bad { color: #dc2626; }

.mi-right {
  display: flex;
  gap: 8px;
}

.check-btn {
  background: #334155;
  border: 1px solid #475569;
  padding: 4px 12px;
  border-radius: 4px;
  color: #e2e8f0;
  font-size: 12px;
  cursor: pointer;
}

.check-btn:hover { background: #3b82f6; }

.mi-alerts {
  width: 100%;
  margin-top: 8px;
}

.alert-msg {
  font-size: 12px;
  color: #f59e0b;
  padding: 2px 8px;
  background: rgba(245, 158, 11, 0.1);
  border-radius: 4px;
  margin-bottom: 2px;
}

.empty-state {
  text-align: center;
  padding: 40px;
  color: #64748b;
}
</style>
