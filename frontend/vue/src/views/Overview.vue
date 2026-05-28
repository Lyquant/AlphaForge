<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import api from '../services/client'

const router = useRouter()

// State
const healthStatus = ref<any>(null)
const models = ref<any[]>([])
const recentRuns = ref<any[]>([])
const recentTasks = ref<any[]>([])
const paperAccounts = ref<any[]>([])
const factorCount = ref(0)
const loading = ref(true)
const error = ref('')

async function loadData() {
  try {
    const [health, modelsResp, runsResp, tasksResp, paperResp, factorResp] = await Promise.all([
      fetch('/health').then(r => r.json()),
      (api as any).get('/ml/models').catch(() => ({ data: { models: [] } })),
      (api as any).get('/ml/pipeline/runs').catch(() => ({ data: { runs: [] } })),
      (api as any).get('/tasks').catch(() => ({ data: [] })),
      (api as any).get('/paper/accounts').catch(() => ({ data: [] })),
      (api as any).get('/factors').catch(() => ({ data: { factors: [] } })),
    ])

    healthStatus.value = health
    models.value = (modelsResp as any)?.models || []
    recentRuns.value = (runsResp as any)?.runs || []
    const tasksData = (tasksResp as any)?.data
    recentTasks.value = Array.isArray(tasksData) ? tasksData.slice(0, 5) : []
    const paperData = (paperResp as any)?.data
    paperAccounts.value = Array.isArray(paperData) ? paperData : []

    const factorData = (factorResp as any)?.data
    const factors = factorData?.factors || factorData?.data || []
    factorCount.value = factors.length
  } catch (e: any) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

function statusColor(status: string): string {
  const map: Record<string, string> = {
    completed: '#22c55e', running: '#3b82f6', failed: '#ef4444',
    queued: '#f59e0b', assigned: '#f59e0b', ready: '#22c55e',
    online: '#22c55e', offline: '#ef4444', skipped: '#6b7280',
  }
  return map[status] || '#6b7280'
}

function fmtTime(ts: string | null): string {
  if (!ts) return '—'
  const d = new Date(ts)
  return d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

function fmtMetric(val: number | undefined, decimals = 2): string {
  if (val === undefined || val === null) return '—'
  return Number(val).toFixed(decimals)
}

let timer: ReturnType<typeof setInterval> | null = null
onMounted(() => { loadData(); timer = setInterval(loadData, 15000) })
onUnmounted(() => { if (timer) clearInterval(timer) })
</script>

<template>
  <div>
    <div class="page-header">
      <h2>AlphaForge</h2>
      <span class="subtitle">Research Dashboard</span>
      <span v-if="healthStatus" class="badge" :class="healthStatus.status === 'ok' ? 'badge-ok' : 'badge-err'">
        {{ healthStatus.status === 'ok' ? 'System OK' : 'System Error' }}
      </span>
    </div>

    <div v-if="loading" class="loading">Loading...</div>
    <div v-else>
      <!-- Pipeline Summary Cards -->
      <div class="summary-row">
        <div class="stat-card" @click="router.push('/factor-registry')">
          <div class="stat-value">{{ factorCount }}</div>
          <div class="stat-label">Factors Computed</div>
        </div>
        <div class="stat-card" @click="router.push('/experiments')">
          <div class="stat-value">{{ models.length }}</div>
          <div class="stat-label">Models Registered</div>
        </div>
        <div class="stat-card" @click="router.push('/monitor')">
          <div class="stat-value">{{ recentTasks.filter(t => t.status === 'completed').length }}/{{ recentTasks.length }}</div>
          <div class="stat-label">Tasks Completed</div>
        </div>
        <div class="stat-card" @click="router.push('/paper-trading')">
          <div class="stat-value">{{ paperAccounts.length }}</div>
          <div class="stat-label">Paper Accounts</div>
        </div>
      </div>

      <!-- Quick Actions -->
      <div class="section">
        <h3>Quick Actions</h3>
        <div class="actions-row">
          <button class="action-btn" @click="router.push('/pipeline')">New Training Run</button>
          <button class="action-btn" @click="router.push('/factor-mining')">Factor Mining</button>
          <button class="action-btn" @click="router.push('/paper-trading')">Paper Trading</button>
          <button class="action-btn" @click="router.push('/monitor')">Task Monitor</button>
          <button class="action-btn" @click="router.push('/system-health')">System Health</button>
        </div>
      </div>

      <!-- Recent Training Runs -->
      <div class="section">
        <div class="section-header">
          <h3>Recent Training Runs</h3>
          <a class="section-link" @click="router.push('/experiments')">View All →</a>
        </div>
        <table class="data-table">
          <thead>
            <tr><th>Run ID</th><th>Name</th><th>Status</th><th>Progress</th><th>Time</th></tr>
          </thead>
          <tbody>
            <tr v-for="run in recentRuns.slice(0, 5)" :key="run.id" @click="router.push(`/pipeline`)" class="clickable-row">
              <td class="mono">{{ run.id }}</td>
              <td>{{ run.name }}</td>
              <td><span class="dot" :style="{ background: statusColor(run.status) }"></span> {{ run.status }}</td>
              <td>
                <div class="progress-bar">
                  <div class="progress-fill" :style="{ width: `${run.progress || 0}%`, background: statusColor(run.status) }"></div>
                </div>
                <span class="progress-label">{{ run.progress || 0 }}%</span>
              </td>
              <td>{{ fmtTime(run.started_at) }}</td>
            </tr>
            <tr v-if="!recentRuns.length"><td colspan="5" class="empty">No training runs yet</td></tr>
          </tbody>
        </table>
      </div>

      <!-- Recent Tasks -->
      <div class="section">
        <div class="section-header">
          <h3>Recent Tasks</h3>
          <a class="section-link" @click="router.push('/monitor')">View All →</a>
        </div>
        <table class="data-table">
          <thead>
            <tr><th>Task ID</th><th>Type</th><th>Env</th><th>Status</th><th>Progress</th><th>Time</th></tr>
          </thead>
          <tbody>
            <tr v-for="task in recentTasks" :key="task.id" @click="router.push(`/task/${task.id}`)" class="clickable-row">
              <td class="mono">{{ task.id }}</td>
              <td>{{ task.type }}</td>
              <td>{{ task.env }}</td>
              <td><span class="dot" :style="{ background: statusColor(task.status) }"></span> {{ task.status }}</td>
              <td>{{ fmtMetric(task.progress, 0) }}%</td>
              <td>{{ fmtTime(task.created_at || task.started_at) }}</td>
            </tr>
            <tr v-if="!recentTasks.length"><td colspan="6" class="empty">No tasks yet</td></tr>
          </tbody>
        </table>
      </div>

      <!-- Models -->
      <div class="section">
        <div class="section-header">
          <h3>Latest Models</h3>
          <a class="section-link" @click="router.push('/models')">View All →</a>
        </div>
        <table class="data-table">
          <thead>
            <tr><th>Model ID</th><th>Name</th><th>Type</th><th>Sharpe</th><th>Status</th></tr>
          </thead>
          <tbody>
            <tr v-for="m in models.slice(0, 5)" :key="m.id" @click="router.push(`/model/${m.id}`)" class="clickable-row">
              <td class="mono">{{ m.id }}</td>
              <td>{{ m.name }}</td>
              <td>{{ m.model_type }}</td>
              <td :class="m.metrics?.sharpe >= 0 ? 'pos' : 'neg'">{{ fmtMetric(m.metrics?.sharpe) }}</td>
              <td><span class="dot" :style="{ background: statusColor(m.status) }"></span> {{ m.status }}</td>
            </tr>
            <tr v-if="!models.length"><td colspan="5" class="empty">No models yet</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; gap: 12px; margin-bottom: 20px; }
.page-header h2 { margin: 0; }
.subtitle { color: var(--text2); font-size: 14px; }
.badge { font-size: 11px; padding: 2px 8px; border-radius: 10px; font-weight: 600; }
.badge-ok { background: #dcfce7; color: #166534; }
.badge-err { background: #fef2f2; color: #991b1b; }
.loading { text-align: center; padding: 40px; color: var(--text2); }

/* Summary Cards */
.summary-row { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 12px; margin-bottom: 24px; }
.stat-card {
  background: var(--card); border: 1px solid var(--border); border-radius: 10px;
  padding: 20px; cursor: pointer; transition: all 0.2s; text-align: center;
}
.stat-card:hover { border-color: var(--primary); box-shadow: 0 2px 12px rgba(59,130,246,0.15); }
.stat-value { font-size: 28px; font-weight: 700; margin-bottom: 4px; }
.stat-label { font-size: 12px; color: var(--text2); }

/* Quick Actions */
.section { margin-bottom: 24px; }
.section h3 { font-size: 15px; font-weight: 600; margin: 0 0 12px; }
.section-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.section-link { font-size: 13px; color: var(--primary); cursor: pointer; }
.section-link:hover { text-decoration: underline; }

.actions-row { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 20px; }
.action-btn {
  padding: 8px 16px; border-radius: 8px; border: 1px solid var(--border);
  background: var(--card); color: var(--text); cursor: pointer; font-size: 13px;
  transition: all 0.15s;
}
.action-btn:hover { border-color: var(--primary); background: var(--primary); color: white; }

/* Tables */
.data-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.data-table th { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--border); color: var(--text2); font-weight: 500; font-size: 12px; }
.data-table td { padding: 8px 12px; border-bottom: 1px solid var(--border-tbl, rgba(255,255,255,0.06)); }
.data-table tbody tr:hover { background: rgba(59,130,246,0.05); }
.clickable-row { cursor: pointer; }
.mono { font-family: 'SF Mono', 'Fira Code', monospace; font-size: 12px; }
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; vertical-align: middle; }
.pos { color: #22c55e; }
.neg { color: #ef4444; }
.empty { text-align: center; color: var(--text2); padding: 20px !important; }

/* Progress Bar */
.progress-bar { display: inline-block; width: 80px; height: 6px; background: var(--border); border-radius: 3px; vertical-align: middle; overflow: hidden; }
.progress-fill { height: 100%; transition: width 0.3s; }
.progress-label { font-size: 11px; color: var(--text2); margin-left: 6px; }
</style>
