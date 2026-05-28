<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { tasksApi } from '../services/tasks'
import type { Task } from '../types'

const route = useRoute()
const router = useRouter()

const task = ref<Task | null>(null)
const loading = ref(true)

onMounted(async () => {
  loading.value = true
  try {
    task.value = await tasksApi.get(route.params.id as string)
  } catch {
    task.value = null
  } finally {
    loading.value = false
  }
})

async function retryTask() {
  if (!task.value) return
  try {
    const data = await tasksApi.retry(task.value.id)
    router.push(`/task/${data.id}`)
  } catch (e) {
    console.error('Retry failed:', e)
  }
}

async function cancelTask() {
  if (!task.value) return
  try {
    await tasksApi.cancel(task.value.id)
    task.value = await tasksApi.get(task.value.id)
  } catch (e) {
    console.error('Cancel failed:', e)
  }
}

const priorityLabel = computed(() => {
  if (!task.value) return ''
  return task.value.priority >= 5 ? 'high' : task.value.priority <= -5 ? 'low' : 'medium'
})

function typeBadge(type: string) {
  const map: Record<string, string> = { training: 'purple', backtest: 'cyan', hpo: 'orange', factor_mining: 'green', factor_testing: 'blue', data_update: 'amber' }
  return map[type] || 'blue'
}

function typeLabel(type: string) {
  const map: Record<string, string> = { training: 'Training', backtest: 'Backtest', hpo: 'HPO', factor_mining: 'Factor Mining', factor_testing: 'Factor Test', data_update: 'Data Update' }
  return map[type] || type
}

function statusBadge(status: string) {
  const map: Record<string, string> = { completed: 'green', running: 'amber', failed: 'red', queued: 'blue', cancelled: 'blue' }
  return map[status] || 'blue'
}

function priorityBadge(p: string) {
  const map: Record<string, string> = { high: 'red', medium: 'amber', low: 'blue' }
  return map[p] || 'blue'
}

function formatDate(d?: string | null) {
  if (!d) return '—'
  return new Date(d).toLocaleString('zh-CN')
}

function formatDuration(seconds?: number | null) {
  if (seconds == null) return '—'
  const m = Math.floor(seconds / 60)
  const s = Math.floor(seconds % 60)
  return m > 0 ? `${m}m ${s}s` : `${s}s`
}

function goBack() {
  router.push('/schedule')
}
</script>

<template>
  <div v-if="loading" class="loading-page">
    <p>Loading task details...</p>
  </div>

  <div v-else-if="task" class="task-detail-page">
    <div class="page-header">
      <div class="header-left">
        <button class="btn btn-sm" @click="goBack">← Back</button>
        <h2>Task: {{ task.id }}</h2>
        <span class="badge" :class="typeBadge(task.type)">{{ typeLabel(task.type) }}</span>
        <span class="badge" :class="statusBadge(task.status)">{{ task.status }}</span>
      </div>
      <div class="header-actions">
        <button v-if="task.status === 'failed'" class="btn btn-primary btn-sm" @click="retryTask">Retry</button>
        <button v-if="task.status === 'queued'" class="btn btn-danger btn-sm" @click="cancelTask">Cancel</button>
      </div>
    </div>

    <div class="grid grid-2">
      <div class="card">
        <div class="card-title">Basic Information</div>
        <div class="info-grid">
          <div class="info-item"><span class="label">ID</span><span class="value mono">{{ task.id }}</span></div>
          <div class="info-item"><span class="label">Name</span><span class="value">{{ task.name }}</span></div>
          <div class="info-item"><span class="label">Type</span><span class="value">{{ typeLabel(task.type) }}</span></div>
          <div class="info-item"><span class="label">Environment</span><span class="value">{{ task.env || '—' }}</span></div>
          <div class="info-item"><span class="label">Status</span><span class="badge" :class="statusBadge(task.status)">{{ task.status }}</span></div>
          <div class="info-item"><span class="label">Priority</span><span class="badge badge-xs" :class="priorityBadge(priorityLabel)">{{ priorityLabel }}</span></div>
          <div class="info-item"><span class="label">Progress</span><span class="value">{{ task.progress.toFixed(0) }}%</span></div>
          <div class="info-item"><span class="label">Created</span><span class="value">{{ formatDate(task.created_at) }}</span></div>
          <div class="info-item"><span class="label">Started</span><span class="value">{{ formatDate(task.started_at) }}</span></div>
          <div class="info-item"><span class="label">Completed</span><span class="value">{{ formatDate(task.completed_at) }}</span></div>
          <div class="info-item"><span class="label">Duration</span><span class="value">{{ formatDuration(task.duration_seconds) }}</span></div>
          <div v-if="task.error" class="info-item error-item" style="grid-column:1/-1">
            <span class="label">Error</span>
            <span class="value error-text">{{ task.error }}</span>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-title">Results</div>
        <div class="results-grid">
          <template v-if="task.type === 'training' || task.type === 'hpo'">
            <div class="result-item"><span class="result-label">Score</span><span class="result-value primary">{{ task.metrics?.score ?? '—' }}</span></div>
            <div class="result-item"><span class="result-label">Sharpe</span><span class="result-value positive">{{ task.metrics?.sharpe?.toFixed(2) ?? '—' }}</span></div>
            <div class="result-item"><span class="result-label">Max Drawdown</span><span class="result-value negative">{{ task.metrics?.max_drawdown?.toFixed(1) ?? '—' }}%</span></div>
            <div class="result-item"><span class="result-label">Win Rate</span><span class="result-value">{{ task.metrics?.win_rate?.toFixed(1) ?? '—' }}%</span></div>
            <div class="result-item"><span class="result-label">Profit Factor</span><span class="result-value">{{ task.metrics?.profit_factor?.toFixed(2) ?? '—' }}</span></div>
          </template>
          <template v-else-if="task.type === 'backtest'">
            <div class="result-item"><span class="result-label">Sharpe</span><span class="result-value positive">{{ task.metrics?.sharpe?.toFixed(2) ?? '—' }}</span></div>
            <div class="result-item"><span class="result-label">Max Drawdown</span><span class="result-value negative">{{ task.metrics?.max_drawdown?.toFixed(1) ?? '—' }}%</span></div>
            <div class="result-item"><span class="result-label">Win Rate</span><span class="result-value">{{ task.metrics?.win_rate?.toFixed(1) ?? '—' }}%</span></div>
            <div class="result-item"><span class="result-label">Profit Factor</span><span class="result-value">{{ task.metrics?.profit_factor?.toFixed(2) ?? '—' }}</span></div>
          </template>
          <template v-else-if="task.type === 'factor_mining' || task.type === 'factor_testing'">
            <div class="result-item"><span class="result-label">IC Mean</span><span class="result-value positive">{{ task.metrics?.ic_mean ? (task.metrics.ic_mean * 100).toFixed(2) + '%' : '—' }}</span></div>
            <div class="result-item"><span class="result-label">IC IR</span><span class="result-value purple">{{ task.metrics?.ic_ir?.toFixed(2) ?? '—' }}</span></div>
          </template>
          <template v-else-if="task.type === 'data_update'">
            <div class="result-item"><span class="result-label">Records</span><span class="result-value">{{ task.metrics?.records?.toLocaleString() ?? '—' }}</span></div>
          </template>
          <div v-if="!task.metrics" class="no-results">
            {{ task.status === 'running' || task.status === 'queued' ? 'Task in progress...' : 'No results available' }}
          </div>
        </div>
      </div>
    </div>

    <div v-if="task.params && Object.keys(task.params).length" class="card" style="margin-top: 16px;">
      <div class="card-title">Configuration</div>
      <div class="config-grid">
        <div v-for="(value, key) in task.params" :key="key" class="config-item">
          <span class="config-key">{{ key }}</span>
          <span class="config-value">{{ typeof value === 'object' ? JSON.stringify(value) : value }}</span>
        </div>
      </div>
    </div>

    <div class="card" style="margin-top: 16px;">
      <div class="card-title">Status Log</div>
      <div class="logs-container">
        <div v-if="task.status === 'queued'" class="log-line">Task queued, waiting for worker...</div>
        <div v-if="task.status === 'running'" class="log-line">Task running ({{ task.progress.toFixed(0) }}%)...</div>
        <div v-if="task.status === 'completed'" class="log-line">Task completed successfully.</div>
        <div v-if="task.status === 'failed'" class="log-line error-line">Task failed: {{ task.error || 'Unknown error' }}</div>
        <div v-if="task.status === 'cancelled'" class="log-line">Task was cancelled.</div>
      </div>
    </div>
  </div>

  <div v-else class="not-found">
    <h2>Task not found</h2>
    <button class="btn" @click="goBack">Go Back</button>
  </div>
</template>

<style scoped>
.loading-page { display: flex; align-items: center; justify-content: center; height: 200px; color: var(--text2); }

.task-detail-page { padding-bottom: 40px; }

.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.header-left { display: flex; align-items: center; gap: 12px; }
.header-left h2 { margin: 0; font-size: 18px; }
.header-actions { display: flex; gap: 8px; }

.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }

.info-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.info-item { display: flex; flex-direction: column; gap: 2px; }
.info-item .label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.info-item .value { font-size: 13px; font-weight: 500; }
.info-item .value.mono { font-family: var(--mono); }
.info-item.error-item .error-text { color: var(--red); }

.results-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
.result-item { display: flex; flex-direction: column; gap: 4px; padding: 12px; background: var(--bg); border-radius: var(--radius); }
.result-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.result-value { font-size: 20px; font-weight: 700; }
.result-value.positive { color: var(--green); }
.result-value.negative { color: var(--red); }
.result-value.primary { color: var(--primary); }
.result-value.purple { color: var(--purple); }
.no-results { grid-column: 1 / -1; text-align: center; color: var(--text2); padding: 20px; }

.config-grid { display: flex; flex-direction: column; gap: 8px; }
.config-item { display: flex; gap: 12px; padding: 8px; background: var(--bg); border-radius: 4px; font-size: 12px; }
.config-key { font-weight: 600; min-width: 140px; color: var(--text2); }
.config-value { font-family: var(--mono); }

.logs-container { background: var(--bg); border-radius: var(--radius); padding: 16px; max-height: 200px; overflow-y: auto; }
.log-line { font-family: var(--mono); font-size: 12px; color: var(--text); padding: 4px 0; }
.error-line { color: var(--red); }
.no-logs { color: var(--text2); text-align: center; padding: 20px; }

.not-found { text-align: center; padding: 60px; }
.not-found h2 { margin-bottom: 16px; }
</style>
