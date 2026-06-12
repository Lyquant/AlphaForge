<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { runningTasksApi, queuedTasksApi, systemApi } from '@/services/system'
import api from '../services/client'
import { usePolling, useStatusColor } from '../composables'
import type { Task } from '../types'

const router = useRouter()

interface RunningTask {
  id: string
  type: string
  targetName: string
  progress: number
  status: string
  startTime: string
  eta?: string
  gpu?: string
  gpuMem?: number
  gpuUtil?: number
  cpuUsage?: number
  memUsage?: number
}

interface GPUResource {
  id: number
  name: string
  used: number
  total: number
  utilization: number
  temp: number
  tasks: string[]
}

interface QueuedTaskView {
  id: string
  name: string
  type: string
  env: string | null
  status: string
  progress: number
  priority: 'high' | 'medium' | 'low'
  params: Record<string, any>
  metrics: Record<string, any> | null
  error: string | null
  created_at: string
  started_at: string | null
  completed_at: string | null
  duration_seconds: number | null
  targetName: string
  scheduledTime: string
}

const runningTasks = ref<RunningTask[]>([])
const queuedTasks = ref<QueuedTaskView[]>([])
const gpus = ref<GPUResource[]>([])
const systemResources = ref({
  cpu: { usage: 0, cores: 0 },
  memory: { used: 0, total: 0 },
  disk: { used: 0, total: 0, read: '—', write: '—' },
  network: { rx: '—', tx: '—' },
})

async function loadMonitor() {
  try {
    const [tasksRes, queuedRes, resRes] = await Promise.all([
      runningTasksApi.list(),
      queuedTasksApi.list(),
      systemApi.resources(),
    ])
    runningTasks.value = ((tasksRes as any).tasks || []).map((t: Task) => ({
      ...t,
      targetName: t.type || t.name || '',
      startTime: t.started_at ? t.started_at.slice(11, 16) : '—',
      eta: '—',
    }))
    queuedTasks.value = ((queuedRes as any).tasks || []).map((t: Task): QueuedTaskView => ({
      id: t.id,
      name: t.name,
      type: t.type,
      env: t.env,
      status: t.status,
      progress: t.progress,
      priority: t.priority >= 5 ? 'high' : t.priority <= -5 ? 'low' : 'medium',
      params: t.params,
      metrics: t.metrics,
      error: t.error,
      created_at: t.created_at,
      started_at: t.started_at,
      completed_at: t.completed_at,
      duration_seconds: t.duration_seconds,
      targetName: t.name || '',
      scheduledTime: t.created_at || '',
    }))
    const r = resRes as any
    systemResources.value = {
      cpu: { usage: r.cpu_percent || 0, cores: 0 },
      memory: { used: r.memory_used_gb || 0, total: r.memory_total_gb || 0 },
      disk: { used: r.disk_used_gb || 0, total: r.disk_total_gb || 0, read: '—', write: '—' },
      network: { rx: '—', tx: '—' },
    }
  } catch(_e) {
    runningTasks.value = []
    queuedTasks.value = []
  }

  // GPU data comes from a separate endpoint
  try {
    const gpuRes = await systemApi.gpus()
    gpus.value = ((gpuRes as any) || []).map((g: any) => ({
      id: g.id,
      name: g.name || 'GPU',
      used: g.memory_used_gb || 0,
      total: g.memory_total_gb || 40,
      utilization: g.utilization || 0,
      temp: g.temperature_c || 35,
      tasks: g.task_id ? [g.task_id] : [],
    }))
  } catch(_e) {
    gpus.value = []
  }
}

function typeBadge(type: string) {
  const map: Record<string, string> = { training: 'purple', backtest: 'cyan', hpo: 'orange', factor_mining: 'green', factor_testing: 'blue', factor_compute: 'blue' }
  return map[type] || 'blue'
}

function typeLabel(type: string) {
  const map: Record<string, string> = { training: 'Training', backtest: 'Backtest', hpo: 'HPO', factor_mining: 'Factor Mining', factor_testing: 'Factor Test', factor_compute: 'Factor Compute' }
  return map[type] || type
}

function priorityBadge(p: string) {
  const map: Record<string, string> = { high: 'red', medium: 'amber', low: 'blue' }
  return map[p] || 'blue'
}

function viewTask(id: string) {
  router.push('/task/' + id)
}

function getGPUTempColor(temp: number) {
  if (temp > 80) return 'temp-high'
  if (temp > 60) return 'temp-warn'
  return 'temp-normal'
}

// Compute health — task queue + worker env availability
const computeHealth = ref<any>(null)
async function loadComputeHealth() {
  try {
    const resp: any = await api.get('/tasks/health')
    computeHealth.value = resp
  } catch(_e) { computeHealth.value = null }
}

const { statusColor } = useStatusColor()
const { start: startHealthPoll, stop: stopHealthPoll } = usePolling(loadComputeHealth, 15000)

onMounted(() => { loadMonitor(); loadComputeHealth(); startHealthPoll() })
onUnmounted(stopHealthPoll)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Monitor</h2>
    </div>

    <div class="stats-row">
      <div class="stat-card stat-orange">
        <span class="stat-icon">⏳</span>
        <div class="stat-content">
          <span class="stat-value">{{ runningTasks.length }}</span>
          <span class="stat-label">Running</span>
        </div>
      </div>
      <div class="stat-card stat-cyan">
        <span class="stat-icon">📋</span>
        <div class="stat-content">
          <span class="stat-value">{{ queuedTasks.length }}</span>
          <span class="stat-label">Queued</span>
        </div>
      </div>
      <div class="stat-card stat-blue">
        <span class="stat-icon">🎮</span>
        <div class="stat-content">
          <span class="stat-value">{{ gpus.filter(g => g.utilization > 0).length }}/{{ gpus.length }}</span>
          <span class="stat-label">GPU Active</span>
        </div>
      </div>
      <div class="stat-card stat-green">
        <span class="stat-icon">⚡</span>
        <div class="stat-content">
          <span class="stat-value">{{ gpus.filter(g => g.utilization > 0).length ? Math.round(gpus.filter(g => g.utilization > 0).reduce((s, g) => s + g.utilization, 0) / gpus.filter(g => g.utilization > 0).length) : 0 }}%</span>
          <span class="stat-label">Avg GPU Util</span>
        </div>
      </div>
    </div>

    <div class="monitor-grid">
      <div class="main-section">
        <div class="section-card">
          <div class="section-header">
            <h3>Running Tasks</h3>
            <span class="section-count">{{ runningTasks.length }} tasks</span>
          </div>
          <div v-if="runningTasks.length" class="running-tasks">
            <div v-for="t in runningTasks" :key="t.id" class="task-item" @click="viewTask(t.id)">
              <div class="task-main">
                <div class="task-header">
                  <span class="task-id">{{ t.id }}</span>
                  <span class="badge" :class="typeBadge(t.type)">{{ typeLabel(t.type) }}</span>
                </div>
                <div class="task-name">{{ t.targetName }}</div>
              </div>
              <div class="task-progress-section">
                <div class="progress-wrapper">
                  <div class="progress-bar">
                    <div class="progress-fill" :style="{ width: t.progress + '%' }"></div>
                  </div>
                  <span class="progress-label">{{ t.progress }}%</span>
                </div>
                <div class="task-meta">
                  <span>Started {{ t.startTime }}</span>
                  <span>ETA {{ t.eta || '—' }}</span>
                </div>
              </div>
              <div class="task-resources">
                <div class="res-item" :class="{ active: t.gpuUtil && t.gpuUtil > 50 }">
                  <span class="res-label">GPU</span>
                  <span class="res-value">{{ t.gpu || '—' }}</span>
                </div>
                <div class="res-item">
                  <span class="res-label">Mem</span>
                  <span class="res-value">{{ t.gpuMem || 0 }}GB</span>
                </div>
                <div class="res-item">
                  <span class="res-label">CPU</span>
                  <span class="res-value">{{ t.cpuUsage || 0 }}%</span>
                </div>
              </div>
            </div>
          </div>
          <div v-else class="empty-state">
            <span class="empty-icon">✨</span>
            <span>No running tasks</span>
          </div>
        </div>

        <div class="section-card" style="margin-top: 16px;">
          <div class="section-header">
            <h3>Queued Tasks</h3>
            <span class="section-count">{{ queuedTasks.length }} tasks</span>
          </div>
          <div v-if="queuedTasks.length" class="queued-list">
            <div v-for="t in queuedTasks" :key="t.id" class="queued-item" @click="viewTask(t.id)">
              <span class="queued-id">{{ t.id }}</span>
              <span class="badge badge-sm" :class="typeBadge(t.type)">{{ typeLabel(t.type) }}</span>
              <span class="queued-name">{{ t.targetName }}</span>
              <span class="badge badge-sm" :class="priorityBadge(t.priority)">{{ t.priority }}</span>
              <span class="queued-time">{{ t.scheduledTime }}</span>
            </div>
          </div>
          <div v-else class="empty-state">
            <span>No queued tasks</span>
          </div>
        </div>
      </div>

      <div class="side-section">
        <div class="section-card">
          <div class="section-header">
            <h3>GPU Resources</h3>
          </div>
          <div class="gpu-grid">
            <div v-for="gpu in gpus" :key="gpu.id" class="gpu-item" :class="{ active: gpu.utilization > 0 }">
              <div class="gpu-header">
                <span class="gpu-name">GPU {{ gpu.id }}</span>
                <span class="gpu-temp" :class="getGPUTempColor(gpu.temp)">{{ gpu.temp }}°C</span>
              </div>
              <div class="gpu-metrics">
                <div class="gpu-metric">
                  <span class="metric-label">VRAM</span>
                  <div class="metric-bar">
                    <div class="metric-fill" :style="{ width: (gpu.used / gpu.total * 100) + '%' }"></div>
                  </div>
                  <span class="metric-value">{{ gpu.used }}/{{ gpu.total }}G</span>
                </div>
                <div class="gpu-metric">
                  <span class="metric-label">Util</span>
                  <div class="metric-bar util">
                    <div class="metric-fill" :style="{ width: gpu.utilization + '%' }"></div>
                  </div>
                  <span class="metric-value">{{ gpu.utilization }}%</span>
                </div>
              </div>
              <div v-if="gpu.tasks.length" class="gpu-tasks">
                <span v-for="tid in gpu.tasks" :key="tid" class="task-tag" @click.stop="viewTask(tid)">{{ tid }}</span>
              </div>
            </div>
          </div>
        </div>

        <!-- Compute Health -->
        <div v-if="computeHealth" class="section-card" style="margin-top: 16px;">
          <div class="section-header"><h3>Compute Health</h3><span class="section-count">{{ computeHealth.online_nodes }}/{{ computeHealth.node_count }} online</span></div>
          <div v-for="(info, env) in computeHealth.env_coverage" :key="env" class="env-row">
            <div class="env-header">
              <span class="env-name">{{ env }}</span>
              <span class="status-dot-sm" :class="info.can_execute ? 'on' : 'off'"></span>
              <span class="env-types">{{ info.compatible_types.join(', ') }}</span>
            </div>
            <div class="env-stats">
              <span>Workers: {{ info.online_workers }}</span>
              <span v-if="info.queue_backlog > 0" class="backlog-warn">Queue: {{ info.queue_backlog }}</span>
            </div>
          </div>
          <!-- Worker nodes -->
          <div v-for="node in (computeHealth.nodes || [])" :key="node.id" class="node-row">
            <span class="node-name">{{ node.name }}</span>
            <span class="badge badge-sm" :class="node.status === 'online' ? 'green' : node.status === 'busy' ? 'amber' : 'red'">{{ node.status }}</span>
            <span class="node-envs">{{ (node.envs || []).join(', ') }}</span>
          </div>
        </div>

        <div class="section-card" style="margin-top: 16px;">
          <div class="section-header">
            <h3>System</h3>
          </div>
          <div class="system-grid">
            <div class="sys-item">
              <div class="sys-header">
                <span class="sys-icon">🖥️</span>
                <span class="sys-name">CPU</span>
              </div>
              <div class="sys-bar"><div class="sys-fill" :style="{ width: systemResources.cpu.usage + '%' }"></div></div>
              <div class="sys-footer">
                <span class="sys-usage">{{ systemResources.cpu.usage }}%</span>
                <span class="sys-detail">{{ systemResources.cpu.cores }} cores</span>
              </div>
            </div>
            <div class="sys-item">
              <div class="sys-header">
                <span class="sys-icon">💾</span>
                <span class="sys-name">Memory</span>
              </div>
              <div class="sys-bar"><div class="sys-fill purple" :style="{ width: (systemResources.memory.used / systemResources.memory.total * 100) + '%' }"></div></div>
              <div class="sys-footer">
                <span class="sys-usage">{{ (systemResources.memory.used / systemResources.memory.total * 100).toFixed(0) }}%</span>
                <span class="sys-detail">{{ systemResources.memory.used }}/{{ systemResources.memory.total }}G</span>
              </div>
            </div>
            <div class="sys-item">
              <div class="sys-header">
                <span class="sys-icon">💿</span>
                <span class="sys-name">Disk</span>
              </div>
              <div class="sys-bar"><div class="sys-fill cyan" :style="{ width: (systemResources.disk.used / systemResources.disk.total * 100) + '%' }"></div></div>
              <div class="sys-footer">
                <span class="sys-usage">{{ (systemResources.disk.used / systemResources.disk.total * 100).toFixed(0) }}%</span>
                <span class="sys-detail">{{ systemResources.disk.used }}/{{ systemResources.disk.total }}T</span>
              </div>
            </div>
            <div class="sys-item">
              <div class="sys-header">
                <span class="sys-icon">🌐</span>
                <span class="sys-name">Network</span>
              </div>
              <div class="sys-bar net"><div class="sys-fill green" style="width: 30%"></div></div>
              <div class="sys-footer">
                <span class="sys-usage">—</span>
                <span class="sys-detail">↓{{ systemResources.network.rx }}MB/s ↑{{ systemResources.network.tx }}MB/s</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stats-row { display: flex; gap: 12px; margin-bottom: 20px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px; display: flex; align-items: center; gap: 12px; }
.stat-icon { font-size: 24px; }
.stat-content { display: flex; flex-direction: column; }
.stat-value { font-size: 24px; font-weight: 700; }
.stat-label { font-size: 12px; color: var(--text2); }
.stat-orange .stat-value { color: var(--amber); }
.stat-cyan .stat-value { color: var(--cyan); }
.stat-blue .stat-value { color: var(--primary); }
.stat-green .stat-value { color: var(--green); }

.monitor-grid { display: grid; grid-template-columns: 1fr 360px; gap: 16px; }

.section-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px; }
.section-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.section-header h3 { margin: 0; font-size: 14px; font-weight: 600; }
.section-count { font-size: 12px; color: var(--text2); }

.running-tasks { display: flex; flex-direction: column; gap: 12px; }
.task-item { display: grid; grid-template-columns: 1fr 180px 140px; gap: 16px; padding: 12px; background: var(--bg); border-radius: var(--radius); cursor: pointer; transition: all 0.15s; }
.task-item:hover { background: var(--hover); }

.task-header { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.task-id { font-family: monospace; font-size: 12px; font-weight: 600; }
.task-name { font-size: 13px; font-weight: 500; color: var(--text); }

.task-progress-section { display: flex; flex-direction: column; justify-content: center; }
.progress-wrapper { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.progress-bar { flex: 1; height: 8px; background: var(--border); border-radius: 4px; overflow: hidden; }
.progress-fill { height: 100%; background: linear-gradient(90deg, #059669, #10b981); border-radius: 4px; }
.progress-label { font-size: 12px; font-weight: 600; min-width: 36px; }
.task-meta { display: flex; gap: 12px; font-size: 10px; color: var(--text2); }

.task-resources { display: flex; flex-direction: column; gap: 6px; justify-content: center; }
.res-item { display: flex; justify-content: space-between; font-size: 10px; }
.res-label { color: var(--text2); }
.res-value { font-family: monospace; font-weight: 500; }
.res-item.active .res-value { color: var(--green); }

.empty-state { text-align: center; padding: 32px; color: var(--text2); }
.empty-icon { font-size: 24px; display: block; margin-bottom: 8px; }

.queued-list { display: flex; flex-direction: column; gap: 8px; }
.queued-item { display: grid; grid-template-columns: 70px 80px 1fr 60px 50px; gap: 8px; align-items: center; padding: 8px 12px; background: var(--bg); border-radius: var(--radius); font-size: 12px; cursor: pointer; }
.queued-item:hover { background: var(--hover); }
.queued-id { font-family: monospace; font-weight: 500; }
.queued-name { color: var(--text2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.queued-time { color: var(--text2); text-align: right; }
.badge-sm { padding: 2px 6px; font-size: 9px; }

.gpu-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.gpu-item { padding: 10px; background: var(--bg); border-radius: var(--radius); border: 1px solid var(--border); }
.gpu-item.active { background: #f0fdf4; border-color: #bbf7d0; }
.gpu-header { display: flex; justify-content: space-between; margin-bottom: 8px; }
.gpu-name { font-size: 11px; font-weight: 600; }
.gpu-temp { font-size: 10px; font-family: monospace; }
.gpu-temp.temp-normal { color: var(--green); }
.gpu-temp.temp-warn { color: #f59e0b; }
.gpu-temp.temp-high { color: #dc2626; }

.gpu-metrics { display: flex; flex-direction: column; gap: 6px; }
.gpu-metric { display: flex; align-items: center; gap: 6px; }
.metric-label { font-size: 9px; color: var(--text2); min-width: 28px; }
.metric-bar { flex: 1; height: 4px; background: var(--border); border-radius: 2px; overflow: hidden; }
.metric-bar.util .metric-fill { background: var(--green); }
.metric-fill { height: 100%; background: var(--primary); border-radius: 2px; }
.metric-value { font-size: 9px; font-family: monospace; min-width: 36px; text-align: right; }

.gpu-tasks { margin-top: 8px; display: flex; gap: 4px; flex-wrap: wrap; }
.task-tag { font-size: 9px; padding: 2px 6px; background: var(--selected-bg); color: var(--primary); border-radius: 4px; cursor: pointer; }

.system-grid { display: flex; flex-direction: column; gap: 12px; }
.sys-item { padding: 10px; background: var(--bg); border-radius: var(--radius); }
.sys-header { display: flex; align-items: center; gap: 6px; margin-bottom: 8px; }
.sys-icon { font-size: 14px; }
.sys-name { font-size: 11px; font-weight: 500; }
.sys-bar { height: 6px; background: var(--border); border-radius: 3px; overflow: hidden; margin-bottom: 4px; }
.sys-bar.net { background: transparent; height: auto; }
.sys-fill { height: 100%; background: var(--primary); border-radius: 3px; }
.sys-fill.purple { background: #8b5cf6; }
.sys-fill.cyan { background: #0891b2; }
.sys-fill.green { background: var(--green); }
.sys-footer { display: flex; justify-content: space-between; font-size: 10px; }
.sys-usage { font-weight: 600; }
.sys-detail { color: var(--text2); }

.badge { display: inline-block; padding: 2px 6px; border-radius: 4px; font-size: 9px; font-weight: 500; }
.badge.purple { background: #ede9fe; color: #6d28d9; }
.badge.cyan { background: #ecfeff; color: #0e7490; }
.badge.orange { background: #fff7ed; color: #c2410c; }
.badge.green { background: #dcfce7; color: #15803d; }
.badge.blue { background: #dbeafe; color: #2563eb; }
.badge.amber { background: #fef3c7; color: #d97706; }
.badge.red { background: #fef2f2; color: #dc2626; }

.env-row { padding: 8px 0; border-bottom: 1px solid var(--border); }
.env-header { display: flex; align-items: center; gap: 6px; margin-bottom: 2px; }
.env-name { font-size: 13px; font-weight: 600; text-transform: uppercase; }
.status-dot-sm { display: inline-block; width: 6px; height: 6px; border-radius: 50%; }
.status-dot-sm.on { background: var(--green); }
.status-dot-sm.off { background: var(--text2); }
.env-types { font-size: 10px; color: var(--text2); }
.env-stats { display: flex; gap: 12px; font-size: 10px; color: var(--text2); padding-left: 36px; }
.backlog-warn { color: var(--amber); font-weight: 600; }
.node-row { display: flex; align-items: center; gap: 6px; padding: 4px 0; font-size: 10px; border-bottom: 1px solid var(--border); }
.node-name { font-weight: 500; }
.node-envs { color: var(--text2); font-family: monospace; font-size: 9px; margin-left: auto; }
</style>