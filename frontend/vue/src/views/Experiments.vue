<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { tasksApi } from '../services/tasks'
import { modelsApi } from '../services/ml'
import type { Task, Model } from '../types'

const router = useRouter()

interface ExperimentView {
  id: string
  name: string
  env: string
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
  progress: number
  created_at: string
  completed_at: string | null
  duration_seconds: number | null
  sharpe: number
  total_return: number
  max_drawdown: number
  algorithm: string
  timesteps: number
  model_id: string | null
}

const experiments = ref<ExperimentView[]>([])
const models = ref<Model[]>([])
const loading = ref(true)
const statusFilter = ref<string>('')
const envFilter = ref<string>('')
const pollTimer = ref<ReturnType<typeof setInterval> | null>(null)

// ── Create experiment form ──
const showCreateForm = ref(false)
const newExp = ref({
  name: '',
  env: 'rl' as string,
  algorithm: 'ppo' as string,
  timesteps: 100000,
  priority: 0,
})

const ENV_OPTIONS = [
  { value: 'rl', label: 'RL (Reinforcement Learning)' },
  { value: 'qlib', label: 'Qlib' },
  { value: 'optuna', label: 'Optuna (HPO)' },
  { value: 'factor', label: 'Factor' },
]

const ALGO_OPTIONS: Record<string, string[]> = {
  rl: ['ppo', 'a2c', 'dqn'],
  qlib: ['lightgbm', 'mlp', 'lstm'],
  optuna: ['tpe', 'random', 'cmaes'],
  factor: ['genetic', ' brute_force'],
}

function onEnvChange() {
  const algos = ALGO_OPTIONS[newExp.value.env] || []
  if (algos.length && !algos.includes(newExp.value.algorithm)) {
    newExp.value.algorithm = algos[0]
  }
}

const stats = computed(() => ({
  total: experiments.value.length,
  completed: experiments.value.filter(e => e.status === 'completed').length,
  running: experiments.value.filter(e => e.status === 'running').length,
  failed: experiments.value.filter(e => e.status === 'failed').length,
  avgSharpe: (() => {
    const done = experiments.value.filter(e => e.status === 'completed' && e.sharpe !== 0)
    if (!done.length) return 0
    return done.reduce((s, e) => s + e.sharpe, 0) / done.length
  })(),
}))

const filteredExperiments = computed(() => {
  let list = experiments.value
  if (statusFilter.value) list = list.filter(e => e.status === statusFilter.value)
  if (envFilter.value) list = list.filter(e => e.env === envFilter.value)
  return list
})

const envs = computed(() => {
  const set = new Set(experiments.value.map(e => e.env).filter(Boolean))
  return Array.from(set)
})

function fmtShort(d: string | null) {
  if (!d) return '—'
  return new Date(d).toLocaleDateString('zh-CN')
}
function fmtFull(d: string | null) {
  if (!d) return '—'
  return new Date(d).toLocaleString('zh-CN')
}
function fmtDur(s: number | null) {
  if (!s) return '—'
  const m = Math.round(s / 60)
  return m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${m % 60}m`
}
function statusBadge(status: string) {
  const map: Record<string, string> = { completed: 'green', running: 'amber', failed: 'red', queued: 'blue', cancelled: 'gray' }
  return map[status] || 'blue'
}

async function loadData() {
  loading.value = true
  try {
    const [taskResp, modelResp] = await Promise.all([
      tasksApi.list(),
      modelsApi.list(),
    ])
    const tasks = Array.isArray(taskResp) ? taskResp : (taskResp as any).tasks || []
    const trainingTasks = tasks.filter((t: Task) => t.type === 'training')
    const rawModels = Array.isArray(modelResp) ? modelResp : (modelResp as any).models || []
    models.value = rawModels

    experiments.value = trainingTasks.map((t: Task) => {
      const modelId = rawModels.find((m: Model) => m.id === `mdl-${t.id}`)?.id || null
      return {
        id: t.id,
        name: t.name,
        env: t.env || 'rl',
        status: t.status,
        progress: t.progress,
        created_at: t.created_at,
        completed_at: t.completed_at,
        duration_seconds: t.duration_seconds,
        sharpe: t.metrics?.sharpe ?? 0,
        total_return: t.metrics?.total_return ?? 0,
        max_drawdown: t.metrics?.max_drawdown ?? 0,
        algorithm: t.params?.algorithm || 'ppo',
        timesteps: t.params?.timesteps || 0,
        model_id: modelId,
      }
    })
  } catch (e) {
    console.error('Failed to load experiments:', e)
  } finally {
    loading.value = false
  }
}

function viewDetail(id: string) {
  router.push(`/training/${id}`)
}
function viewModel(id: string) {
  router.push(`/model/${id}`)
}
async function createTraining() {
  if (!newExp.value.name.trim()) return
  try {
    const task = await tasksApi.create({
      name: newExp.value.name,
      type: 'training',
      env: newExp.value.env,
      params: {
        algorithm: newExp.value.algorithm,
        timesteps: newExp.value.timesteps,
      },
      priority: newExp.value.priority,
    }) as any
    showCreateForm.value = false
    newExp.value = { name: '', env: 'rl', algorithm: 'ppo', timesteps: 100000, priority: 0 }
    await loadData()
    router.push(`/task/${task.id}`)
  } catch(e) { console.error('Failed to create training task:', e) }
}

onMounted(() => {
  loadData()
  pollTimer.value = setInterval(() => {
    const hasRunning = experiments.value.some(e => e.status === 'running' || e.status === 'queued')
    if (hasRunning) loadData()
  }, 5000)
})

onUnmounted(() => { if (pollTimer.value) clearInterval(pollTimer.value) })
</script>

<template>
  <div class="experiments-page">
    <div class="page-header">
      <h2>ML Experiments</h2>
      <button class="btn btn-primary btn-sm" @click="showCreateForm = true">+ New Experiment</button>
    </div>

    <!-- Stats -->
    <div class="stats-row">
      <div class="stat-card stat-blue"><span class="stat-label">Total</span><span class="stat-value">{{ stats.total }}</span></div>
      <div class="stat-card stat-green"><span class="stat-label">Completed</span><span class="stat-value">{{ stats.completed }}</span></div>
      <div class="stat-card stat-amber"><span class="stat-label">Running</span><span class="stat-value">{{ stats.running }}</span></div>
      <div class="stat-card stat-red"><span class="stat-label">Failed</span><span class="stat-value">{{ stats.failed }}</span></div>
      <div class="stat-card stat-purple"><span class="stat-label">Avg Sharpe</span><span class="stat-value">{{ stats.avgSharpe.toFixed(2) }}</span></div>
    </div>

    <!-- Filters -->
    <div class="toolbar">
      <select v-model="statusFilter" class="filter-select">
        <option value="">All Status</option>
        <option value="completed">Completed</option>
        <option value="running">Running</option>
        <option value="failed">Failed</option>
        <option value="queued">Queued</option>
      </select>
      <select v-model="envFilter" class="filter-select">
        <option value="">All Envs</option>
        <option v-for="env in envs" :key="env" :value="env">{{ env }}</option>
      </select>
    </div>

    <!-- Table -->
    <div v-if="loading" class="loading">Loading experiments...</div>
    <div v-else class="card table-card">
      <table class="af">
        <thead>
          <tr>
            <th>ID</th>
            <th>Name</th>
            <th>Env</th>
            <th>Status</th>
            <th>Progress</th>
            <th>Algorithm</th>
            <th>Sharpe</th>
            <th>Return</th>
            <th>MaxDD</th>
            <th>Timesteps</th>
            <th>Duration</th>
            <th>Created</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="e in filteredExperiments" :key="e.id">
            <td class="mono">{{ e.id }}</td>
            <td class="name-cell">{{ e.name }}</td>
            <td><span class="badge blue">{{ e.env }}</span></td>
            <td><span class="badge" :class="statusBadge(e.status)">{{ e.status }}</span></td>
            <td>
              <div class="progress-bar">
                <div class="progress-fill" :style="{ width: e.progress + '%' }"></div>
              </div>
              <span class="progress-label">{{ e.progress.toFixed(0) }}%</span>
            </td>
            <td class="mono">{{ e.algorithm }}</td>
            <td :class="e.sharpe >= 0 ? 'positive' : 'negative'">{{ e.sharpe.toFixed(2) }}</td>
            <td :class="e.total_return >= 0 ? 'positive' : 'negative'">{{ (e.total_return * 100).toFixed(1) }}%</td>
            <td class="negative">{{ (e.max_drawdown * 100).toFixed(1) }}%</td>
            <td class="mono">{{ e.timesteps.toLocaleString() }}</td>
            <td>{{ fmtDur(e.duration_seconds) }}</td>
            <td>{{ fmtShort(e.created_at) }}</td>
            <td class="actions-cell">
              <button class="btn btn-xs" @click="viewDetail(e.id)">Detail</button>
              <button v-if="e.model_id" class="btn btn-xs" @click="viewModel(e.model_id)">Model</button>
            </td>
          </tr>
          <tr v-if="!filteredExperiments.length"><td class="empty" colspan="13">No experiments</td></tr>
        </tbody>
      </table>
    </div>

    <!-- Create Experiment Modal -->
    <div v-if="showCreateForm" class="modal-overlay" @click.self="showCreateForm = false">
      <div class="modal">
        <div class="modal-header">
          <h3>Create Experiment</h3>
          <button class="modal-close" @click="showCreateForm = false">×</button>
        </div>
        <div class="modal-body">
          <div class="form-group">
            <label>Name</label>
            <input v-model="newExp.name" class="form-input" placeholder="e.g. PPO Selection v1" autofocus />
          </div>
          <div class="form-row">
            <div class="form-group">
              <label>Environment</label>
              <select v-model="newExp.env" class="form-select" @change="onEnvChange">
                <option v-for="opt in ENV_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
              </select>
            </div>
            <div class="form-group">
              <label>Algorithm</label>
              <select v-model="newExp.algorithm" class="form-select">
                <option v-for="algo in ALGO_OPTIONS[newExp.env]" :key="algo" :value="algo">{{ algo.toUpperCase() }}</option>
              </select>
            </div>
          </div>
          <div class="form-group">
            <label>Timesteps</label>
            <input v-model.number="newExp.timesteps" type="number" class="form-input" min="1000" step="10000" />
            <span class="hint">Training steps. More = better quality but longer runtime.</span>
          </div>
        </div>
        <div class="modal-footer">
          <button class="btn" @click="showCreateForm = false">Cancel</button>
          <button class="btn btn-primary" :disabled="!newExp.name.trim()" @click="createTraining">Create & Run</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.experiments-page { padding: 16px; }
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-header h2 { font-size: 20px; font-weight: 600; margin: 0; }

.stats-row { display: flex; gap: 12px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 18px; display: flex; flex-direction: column; gap: 4px; }
.stat-label { font-size: 11px; color: var(--text2); }
.stat-value { font-size: 22px; font-weight: 700; }
.stat-blue .stat-value { color: var(--primary); }
.stat-green .stat-value { color: var(--green); }
.stat-amber .stat-value { color: var(--amber); }
.stat-red .stat-value { color: var(--red); }
.stat-purple .stat-value { color: var(--purple); }

.toolbar { display: flex; gap: 8px; margin-bottom: 12px; }
.filter-select {
  padding: 6px 10px; font-size: 12px; border: 1px solid var(--border);
  border-radius: 6px; background: var(--card); color: var(--text);
}
.filter-select:focus { outline: none; border-color: var(--primary); }

.loading { text-align: center; padding: 40px; color: var(--text2); }

.table-card { overflow-x: auto; }
table.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
table.af th {
  text-align: left; padding: 7px 6px; color: var(--text2); font-weight: 600;
  border-bottom: 1px solid var(--border); font-size: 9px; text-transform: uppercase;
}
table.af td { padding: 6px 6px; border-bottom: 1px solid var(--border); }
table.af tr:hover td { background: var(--hover); }

.mono { font-family: var(--mono); }
.name-cell { font-weight: 500; }
.actions-cell { display: flex; gap: 4px; }

.progress-bar { display: inline-block; width: 40px; height: 4px; background: var(--border); border-radius: 2px; vertical-align: middle; margin-right: 4px; overflow: hidden; }
.progress-fill { height: 100%; background: var(--primary); border-radius: 2px; transition: width 0.3s; }
.progress-label { font-size: 10px; color: var(--text2); }

.positive { color: var(--green); }
.negative { color: var(--red); }

/* Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); width: 480px; max-width: 90vw; }
.modal-header { display: flex; justify-content: space-between; align-items: center; padding: 14px 16px; border-bottom: 1px solid var(--border); }
.modal-header h3 { margin: 0; font-size: 14px; font-weight: 600; }
.modal-close { background: none; border: none; font-size: 18px; cursor: pointer; color: var(--text2); padding: 0 4px; }
.modal-body { padding: 16px; display: flex; flex-direction: column; gap: 14px; }
.modal-footer { display: flex; justify-content: flex-end; gap: 8px; padding: 12px 16px; border-top: 1px solid var(--border); }
.form-group { display: flex; flex-direction: column; gap: 4px; }
.form-group label { font-size: 11px; color: var(--text2); font-weight: 600; }
.form-input { padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); }
.form-input:focus, .form-select:focus { outline: none; border-color: var(--primary); }
.form-select { padding: 6px 10px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); }
.form-row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.hint { font-size: 10px; color: var(--text3); }
.btn { padding: 5px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); cursor: pointer; }
.btn:disabled { opacity: 0.4; cursor: default; }
.btn-primary { background: var(--primary); color: white; border-color: var(--primary); }
.btn-primary:disabled { opacity: 0.4; cursor: default; }
.btn-sm { padding: 4px 10px; font-size: 11px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
</style>
