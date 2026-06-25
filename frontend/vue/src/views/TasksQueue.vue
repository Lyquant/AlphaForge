<script setup lang="ts">
/**
 * Task Queue — pure monitoring and scheduling view.
 * Tasks are created from Factor or ML research pages, not here.
 * This page shows queue status, lets you cancel/retry, and navigate to details.
 */
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { tasksApi } from '../services/tasks'
import { useListData, usePolling, useStatusColor } from '../composables'
import type { Task } from '../types'

const router = useRouter()
const { statusColor } = useStatusColor()

const TASK_LABELS: Record<string, string> = { training: 'Training', factor_compute: 'Factor Compute', factor_mining: 'Factor Mining', backtest: 'Backtest', hpo: 'HPO' }
const TASK_ENVS: Record<string, string> = { training: 'rl', factor_compute: 'factor', factor_mining: 'factor', backtest: 'qlib', hpo: 'optuna' }

const typeFilter = ref('')
const statusFilter = ref('')

const { items: tasks, loading, filtered, load: loadTasks } = useListData<Task>(
  () => tasksApi.list(),
  (resp: any) => resp.tasks || resp,
  { filterBy: (t, q) => t.id.toLowerCase().includes(q) || t.name.toLowerCase().includes(q) },
)

const filteredTasks = computed(() => {
  let result = [...filtered.value]
  if (typeFilter.value) result = result.filter(t => t.type === typeFilter.value)
  if (statusFilter.value) result = result.filter(t => t.status === statusFilter.value)
  return result
})

const stats = computed(() => {
  const all = tasks.value
  return {
    total: all.length,
    running: all.filter(t => t.status === 'running').length,
    queued: all.filter(t => t.status === 'queued').length,
    completed: all.filter(t => t.status === 'completed').length,
    failed: all.filter(t => t.status === 'failed').length,
  }
})

async function cancelTask(task: Task) {
  try { await tasksApi.cancel(task.id); await loadTasks() } catch(e) { /* ignored */ }
}

async function retryTask(task: Task) {
  try { await tasksApi.retry(task.id); await loadTasks() } catch(e) { /* ignored */ }
}

function viewTask(id: string) { router.push(`/task/${id}`) }
function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }
function typeLabel(type: string) { return TASK_LABELS[type] || type }
function typeBadgeClass(type: string): string {
  const map: Record<string, string> = { training: 'purple', factor_compute: 'blue', factor_mining: 'green', backtest: 'cyan', hpo: 'amber' }
  return map[type] || 'blue'
}

const { start, stop } = usePolling(loadTasks, 3000)
onMounted(() => { loadTasks(); start() })
onUnmounted(stop)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Task Queue</h2>
      <span class="hint">Tasks are created from Factor or ML research pages</span>
    </div>

    <div class="stats-row">
      <div class="stat-card"><span class="stat-value">{{ stats.total }}</span><span class="stat-label">Total</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--primary)">{{ stats.running }}</span><span class="stat-label">Running</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--amber)">{{ stats.queued }}</span><span class="stat-label">Queued</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--green)">{{ stats.completed }}</span><span class="stat-label">Completed</span></div>
      <div class="stat-card"><span class="stat-value" style="color: var(--red)">{{ stats.failed }}</span><span class="stat-label">Failed</span></div>
    </div>

    <div class="toolbar">
      <div class="filter-row">
        <span class="filter-label">Type:</span>
        <button v-for="t in Object.keys(TASK_LABELS)" :key="t" class="filter-btn" :class="{ active: typeFilter === t }" @click="typeFilter = typeFilter === t ? '' : t">{{ typeLabel(t) }}</button>
        <button class="filter-btn" :class="{ active: typeFilter === '' }" @click="typeFilter = ''">All</button>
      </div>
      <div class="filter-row">
        <span class="filter-label">Status:</span>
        <button v-for="s in ['queued','running','completed','failed']" :key="s" class="filter-btn" :class="{ active: statusFilter === s }" @click="statusFilter = statusFilter === s ? '' : s">{{ s }}</button>
        <button class="filter-btn" :class="{ active: statusFilter === '' }" @click="statusFilter = ''">All</button>
      </div>
    </div>

    <div class="card table-card">
      <table class="af">
        <thead>
          <tr><th>ID</th><th>Name</th><th>Type</th><th>Env</th><th>Worker</th><th>Status</th><th>Progress</th><th>Priority</th><th>Created</th><th style="width:100px">Actions</th></tr>
        </thead>
        <tbody>
          <tr v-for="t in filteredTasks" :key="t.id" @click="viewTask(t.id)" class="clickable-row">
            <td class="mono task-id">{{ t.id }}</td>
            <td>{{ t.name }}</td>
            <td><span class="badge" :class="typeBadgeClass(t.type)">{{ typeLabel(t.type) }}</span></td>
            <td class="mono">{{ t.env || TASK_ENVS[t.type] || '?' }}</td>
            <td class="mono">{{ t.worker_name || '—' }}</td>
            <td><span class="status-dot" :class="statusColor(t.status)"></span> {{ t.status }}</td>
            <td>
              <div class="progress-cell">
                <div class="progress-bar-bg"><div class="progress-fill" :style="{ width: t.progress + '%' }"></div></div>
                <span>{{ Math.round(t.progress) }}%</span>
              </div>
              <div v-if="t.progress_detail" class="progress-detail-inline">
                <span v-if="t.progress_detail.stage" class="stage-badge">{{ t.progress_detail.stage }}</span>
                <span v-if="t.progress_detail.detail" class="detail-text">{{ t.progress_detail.detail }}</span>
              </div>
            </td>
            <td><span class="badge" :class="t.priority > 0 ? 'red' : 'blue'">{{ t.priority > 0 ? 'High' : 'Normal' }}</span></td>
            <td class="mono">{{ fmtDate(t.created_at) }}</td>
            <td class="actions-cell" @click.stop>
              <button v-if="t.status === 'running' || t.status === 'queued'" class="btn btn-xs btn-danger" @click="cancelTask(t)">Cancel</button>
              <button v-else-if="t.status === 'failed'" class="btn btn-xs" @click="retryTask(t)">Retry</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="filteredTasks.length === 0 && tasks.length > 0" class="empty">No matching tasks.</p>
      <p v-else-if="!tasks.length && !loading" class="empty">No tasks yet. Start a Factor or ML research job to create tasks.</p>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.hint { font-size: 11px; color: var(--text2); }

.stats-row { display: flex; gap: 8px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; text-align: center; }
.stat-value { font-size: 22px; font-weight: 700; display: block; }
.stat-label { font-size: 11px; color: var(--text2); }

.toolbar { display: flex; flex-direction: column; gap: 6px; margin-bottom: 12px; }
.filter-row { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }
.filter-label { font-size: 11px; color: var(--text2); margin-right: 4px; }
.filter-btn { padding: 3px 8px; font-size: 10px; border: 1px solid var(--border); border-radius: 4px; background: var(--card); color: var(--text2); cursor: pointer; }
.filter-btn.active { background: var(--primary); color: white; border-color: var(--primary); }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.table-card { overflow-x: auto; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); position: sticky; top: 0; background: var(--card); z-index: 1; }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.clickable-row { cursor: pointer; }
.clickable-row:hover td { background: var(--hover); }
.mono { font-family: var(--mono); font-size: 10px; }
.task-id { font-weight: 600; }
.actions-cell { white-space: nowrap; }

.badge { font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 500; }
.badge.purple { background: #ede9fe; color: #6d28d9; }
.badge.blue { background: #dbeafe; color: #2563eb; }
.badge.green { background: #dcfce7; color: #15803d; }
.badge.amber { background: #fef3c7; color: #d97706; }
.badge.red { background: #fef2f2; color: #dc2626; }
.badge.cyan { background: #ecfeff; color: #0e7490; }

.status-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 4px; }
.status-dot.green { background: var(--green); }
.status-dot.red { background: var(--red); }
.status-dot.amber { background: var(--amber); }
.status-dot.blue { background: var(--primary); }
.status-dot.purple { background: #8b5cf6; }

.progress-cell { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; }
.progress-bar-bg { width: 80px; height: 4px; background: var(--border); border-radius: 2px; overflow: hidden; }
.progress-fill { height: 100%; background: var(--primary); border-radius: 2px; }
.progress-detail-inline { display: flex; align-items: center; gap: 4px; font-size: 10px; color: var(--text2); }
.stage-badge { padding: 1px 4px; background: var(--primary-light, #dbeafe); color: var(--primary, #2563eb); border-radius: 3px; font-size: 9px; font-weight: 600; }
.detail-text { font-size: 9px; color: var(--text2); }

.empty { color: var(--text2); text-align: center; padding: 30px; font-size: 13px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
.btn-danger { background: var(--red); }
</style>
