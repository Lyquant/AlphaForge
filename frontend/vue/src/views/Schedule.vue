<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { tasksApi } from '@/services/tasks'
import type { Task as SharedTask } from '../types'

const router = useRouter()

interface TaskView {
  id: string
  type: 'training' | 'backtest' | 'hpo' | 'factor_mining' | 'factor_testing' | 'data_update'
  strategyId?: string
  strategyName?: string
  targetName?: string
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled' | 'assigned'
  priority: 'high' | 'medium' | 'low'
  scheduledTime?: string
  startTime?: string | null
  endTime?: string | null
  progress: number
  env?: string
  result?: { score?: number; sharpe?: number; ic_mean?: number; ic_ir?: number; records?: number } | null
  logs?: string[]
}

const tasks = ref<TaskView[]>([])
const activeFilter = ref<'all' | 'training' | 'backtest' | 'hpo' | 'factor_mining' | 'factor_testing' | 'data_update'>('all')
const statusFilter = ref<'all' | 'queued' | 'running' | 'completed' | 'failed'>('all')

// New training form
const showNewTraining = ref(false)
const newTask = ref({
  name: '',
  algorithm: 'ppo',
  env_type: 'selection',
  timesteps: 50000,
  priority: 0,
})
const creating = ref(false)
const createError = ref('')

async function loadTasks() {
  try {
    const res = await tasksApi.list()
    const list = Array.isArray(res) ? res : (res.tasks || [])
    tasks.value = list.map((t: SharedTask) => ({
      id: t.id,
      type: t.type as TaskView['type'],
      strategyName: t.name || '',
      status: t.status as TaskView['status'],
      priority: (t.priority >= 5 ? 'high' : t.priority <= -5 ? 'low' : 'medium') as TaskView['priority'],
      scheduledTime: t.created_at,
      startTime: t.started_at,
      endTime: t.completed_at,
      progress: t.progress ?? 0,
      env: t.env || '',
      result: t.metrics,
      logs: [],
    }))
  } catch(_e) {
    tasks.value = []
  }
}

const filteredTasks = computed(() => {
  let result = tasks.value
  if (activeFilter.value !== 'all') result = result.filter(t => t.type === activeFilter.value)
  if (statusFilter.value !== 'all') result = result.filter(t => t.status === statusFilter.value)
  return result
})

const stats = computed(() => ({
  total: tasks.value.length,
  running: tasks.value.filter(t => t.status === 'running').length,
  completed: tasks.value.filter(t => t.status === 'completed').length,
  failed: tasks.value.filter(t => t.status === 'failed').length,
  queued: tasks.value.filter(t => t.status === 'queued').length,
}))

function statusBadge(status: string) {
  const map: Record<string, string> = { completed: 'green', running: 'amber', failed: 'red', queued: 'blue' }
  return map[status] || 'blue'
}

function typeBadge(type: string) {
  const map: Record<string, string> = {
    training: 'purple', backtest: 'cyan', hpo: 'orange',
    factor_mining: 'green', factor_testing: 'blue', data_update: 'amber'
  }
  return map[type] || 'blue'
}

function typeLabel(type: string) {
  const map: Record<string, string> = {
    training: 'Training', backtest: 'Backtest', hpo: 'HPO',
    factor_mining: 'Factor Mining', factor_testing: 'Factor Test', data_update: 'Data Update'
  }
  return map[type] || type
}

function priorityBadge(p: string) {
  const map: Record<string, string> = { high: 'red', medium: 'amber', low: 'blue' }
  return map[p] || 'blue'
}

function fmtShort(d: string) { return d ? new Date(d).toLocaleDateString('zh-CN') : '—' }

async function cancelTask(id: string) {
  try {
    await tasksApi.cancel(id)
    loadTasks()
  } catch (e) {
    console.error('Cancel failed:', e)
  }
}

async function retryTask(id: string) {
  try {
    await tasksApi.retry(id)
    loadTasks()
  } catch (e) {
    console.error('Retry failed:', e)
  }
}

async function createTask() {
  if (!newTask.value.name) {
    createError.value = 'Name is required'
    return
  }
  creating.value = true
  createError.value = ''
  try {
    await tasksApi.create({
      type: 'training',
      name: newTask.value.name,
      env: 'rl',
      params: {
        algorithm: newTask.value.algorithm,
        env_type: newTask.value.env_type,
        timesteps: newTask.value.timesteps,
      },
      priority: newTask.value.priority,
    })
    showNewTraining.value = false
    newTask.value = { name: '', algorithm: 'ppo', env_type: 'selection', timesteps: 50000, priority: 0 }
    loadTasks()
  } catch (e: any) {
    createError.value = e?.response?.data?.detail || String(e)
  } finally {
    creating.value = false
  }
}

onMounted(loadTasks)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Schedule</h2>
      <button class="btn btn-primary" @click="showNewTraining = true">+ New Training</button>
    </div>

    <div class="stats-row">
      <div class="stat-card stat-blue"><span class="stat-label">Total</span><span class="stat-value">{{ stats.total }}</span></div>
      <div class="stat-card stat-green"><span class="stat-label">Completed</span><span class="stat-value">{{ stats.completed }}</span></div>
      <div class="stat-card stat-orange"><span class="stat-label">Running</span><span class="stat-value">{{ stats.running }}</span></div>
      <div class="stat-card stat-red"><span class="stat-label">Failed</span><span class="stat-value">{{ stats.failed }}</span></div>
      <div class="stat-card stat-cyan"><span class="stat-label">Queued</span><span class="stat-value">{{ stats.queued }}</span></div>
    </div>

    <div class="filters">
      <div class="filter-group">
        <span class="filter-label">Type:</span>
        <button class="filter-btn" :class="{ active: activeFilter === 'all' }" @click="activeFilter = 'all'">All</button>
        <button class="filter-btn" :class="{ active: activeFilter === 'training' }" @click="activeFilter = 'training'">Training</button>
        <button class="filter-btn" :class="{ active: activeFilter === 'backtest' }" @click="activeFilter = 'backtest'">Backtest</button>
        <button class="filter-btn" :class="{ active: activeFilter === 'hpo' }" @click="activeFilter = 'hpo'">HPO</button>
        <button class="filter-btn" :class="{ active: activeFilter === 'factor_mining' }" @click="activeFilter = 'factor_mining'">Factor Mining</button>
        <button class="filter-btn" :class="{ active: activeFilter === 'factor_testing' }" @click="activeFilter = 'factor_testing'">Factor Test</button>
        <button class="filter-btn" :class="{ active: activeFilter === 'data_update' }" @click="activeFilter = 'data_update'">Data Update</button>
      </div>
      <div class="filter-group">
        <span class="filter-label">Status:</span>
        <button class="filter-btn" :class="{ active: statusFilter === 'all' }" @click="statusFilter = 'all'">All</button>
        <button class="filter-btn" :class="{ active: statusFilter === 'queued' }" @click="statusFilter = 'queued'">Queued</button>
        <button class="filter-btn" :class="{ active: statusFilter === 'running' }" @click="statusFilter = 'running'">Running</button>
        <button class="filter-btn" :class="{ active: statusFilter === 'completed' }" @click="statusFilter = 'completed'">Completed</button>
        <button class="filter-btn" :class="{ active: statusFilter === 'failed' }" @click="statusFilter = 'failed'">Failed</button>
      </div>
    </div>

    <div class="card table-card">
      <table class="af tasks-table">
        <thead>
          <tr>
            <th style="width:60px">ID</th>
            <th style="width:70px">Type</th>
            <th>Target</th>
            <th style="width:50px">Priority</th>
            <th style="width:60px">Status</th>
            <th style="width:80px">Scheduled</th>
            <th style="width:80px">Start</th>
            <th style="width:80px">End</th>
            <th style="width:70px">Progress</th>
            <th style="width:50px">Env</th>
            <th style="width:60px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="t in filteredTasks" :key="t.id" class="task-row">
            <td style="font-family:monospace">{{ t.id }}</td>
            <td><span class="badge badge-xs" :class="typeBadge(t.type)">{{ typeLabel(t.type) }}</span></td>
            <td class="strategy-cell">{{ t.strategyName || t.targetName }}</td>
            <td><span class="badge badge-xs" :class="priorityBadge(t.priority)">{{ t.priority }}</span></td>
            <td><span class="badge" :class="statusBadge(t.status)">{{ t.status }}</span></td>
            <td>{{ t.scheduledTime ? fmtShort(t.scheduledTime) : '—' }}</td>
            <td>{{ t.startTime ? fmtShort(t.startTime) : '—' }}</td>
            <td>{{ t.endTime ? fmtShort(t.endTime) : '—' }}</td>
            <td>
              <div class="progress-bar">
                <div class="progress-fill" :style="{ width: t.progress + '%' }" :class="t.status === 'failed' ? 'progress-failed' : ''"></div>
                <span class="progress-text">{{ t.progress }}%</span>
              </div>
            </td>
            <td class="env-cell">{{ t.env || '—' }}</td>
            <td class="actions-cell">
              <button class="btn btn-xs" @click="router.push('/task/' + t.id)">View</button>
              <button v-if="t.status === 'queued'" class="btn btn-xs btn-danger" @click="cancelTask(t.id)">Cancel</button>
              <button v-if="t.status === 'failed'" class="btn btn-xs btn-primary" @click="retryTask(t.id)">Retry</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- New Training Modal -->
    <div v-if="showNewTraining" class="modal-overlay" @click.self="showNewTraining = false">
      <div class="modal">
        <div class="modal-header">
          <h3>New Training Task</h3>
          <button class="modal-close" @click="showNewTraining = false">&times;</button>
        </div>
        <div class="modal-body">
          <div class="form-group">
            <label class="form-label">Name</label>
            <input v-model="newTask.name" class="form-input" placeholder="my_strategy" />
          </div>
          <div class="form-group">
            <label class="form-label">Algorithm</label>
            <select v-model="newTask.algorithm" class="form-select">
              <option value="ppo">PPO</option>
              <option value="a2c">A2C</option>
            </select>
          </div>
          <div class="form-group">
            <label class="form-label">Env Type</label>
            <select v-model="newTask.env_type" class="form-select">
              <option value="selection">Stock Selection</option>
              <option value="timing">Timing</option>
            </select>
          </div>
          <div class="form-group">
            <label class="form-label">Timesteps</label>
            <input v-model.number="newTask.timesteps" type="number" class="form-input" min="1000" step="1000" />
          </div>
          <div class="form-group">
            <label class="form-label">Priority</label>
            <input v-model.number="newTask.priority" type="number" class="form-input" min="-10" max="10" />
          </div>
          <div v-if="createError" class="form-error">{{ createError }}</div>
        </div>
        <div class="modal-footer">
          <button class="btn" @click="showNewTraining = false">Cancel</button>
          <button class="btn btn-primary" :disabled="creating" @click="createTask">
            {{ creating ? 'Creating...' : 'Create' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stats-row { display: flex; gap: 12px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 18px; display: flex; flex-direction: column; gap: 4px; }
.stat-label { font-size: 11px; color: var(--text2); }
.stat-value { font-size: 22px; font-weight: 700; }
.stat-blue .stat-value { color: var(--primary); }
.stat-green .stat-value { color: var(--green); }
.stat-orange .stat-value { color: var(--amber); }
.stat-red .stat-value { color: var(--red); }
.stat-cyan .stat-value { color: var(--cyan); }

.filters { display: flex; gap: 16px; margin-bottom: 12px; align-items: center; }
.filter-group { display: flex; gap: 4px; align-items: center; }
.filter-label { font-size: 11px; color: var(--text2); font-weight: 500; }
.filter-btn { padding: 4px 10px; font-size: 10px; border: 1px solid var(--border); border-radius: 4px; background: var(--card); color: var(--text2); cursor: pointer; transition: all 0.15s; }
.filter-btn:hover { border-color: var(--primary); color: var(--text); }
.filter-btn.active { background: var(--primary); color: #fff; border-color: var(--primary); }

.table-card { overflow-x: auto; }
.tasks-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.tasks-table th { text-align: left; padding: 7px 6px; color: var(--text2); font-weight: 600; font-size: 9px; text-transform: uppercase; border-bottom: 1px solid var(--border); position: sticky; top: 0; background: var(--card); z-index: 1; }

.task-row { cursor: default; }
.task-row:hover td { background: var(--hover); }

.strategy-cell { font-weight: 500; }

.progress-bar { position: relative; height: 18px; background: var(--bg); border-radius: 3px; overflow: hidden; }
.progress-fill { height: 100%; background: #059669; border-radius: 3px; transition: width 0.3s; }
.progress-fill.progress-failed { background: #dc2626; }
.progress-text { position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); font-size: 9px; font-weight: 600; color: var(--text); }

.gpu-cell { font-family: monospace; font-size: 10px; }
.actions-cell { white-space: nowrap; }

.badge-xs { padding: 1px 4px; font-size: 9px; }

.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.5); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); width: 420px; max-width: 90vw; }
.modal-header { display: flex; justify-content: space-between; align-items: center; padding: 12px 16px; border-bottom: 1px solid var(--border); }
.modal-header h3 { font-size: 14px; font-weight: 600; }
.modal-close { background: none; border: none; color: var(--text2); font-size: 20px; cursor: pointer; padding: 0 4px; }
.modal-body { padding: 16px; display: flex; flex-direction: column; gap: 12px; }
.modal-footer { display: flex; justify-content: flex-end; gap: 8px; padding: 12px 16px; border-top: 1px solid var(--border); }

.form-group { display: flex; flex-direction: column; gap: 4px; }
.form-label { font-size: 11px; color: var(--text2); font-weight: 500; }
.form-input, .form-select { padding: 6px 10px; font-size: 12px; background: var(--bg); border: 1px solid var(--border); border-radius: 4px; color: var(--text); outline: none; }
.form-input:focus, .form-select:focus { border-color: var(--primary); }
.form-error { font-size: 11px; color: var(--red); }

.btn { padding: 6px 14px; font-size: 12px; border: 1px solid var(--border); border-radius: 4px; background: var(--card); color: var(--text); cursor: pointer; }
.btn-primary { background: var(--primary); color: #fff; border-color: var(--primary); }
.btn-primary:disabled { opacity: 0.5; cursor: not-allowed; }
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
</style>