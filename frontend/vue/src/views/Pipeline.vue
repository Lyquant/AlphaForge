<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { tasksApi } from '../services/tasks'
import type { Task } from '../types'

const route = useRoute()
const router = useRouter()

interface PipelineStage {
  name: string
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled' | 'queued' | 'assigned'
  progress?: number
  sharpe?: number
  taskId?: string
}

interface Pipeline {
  strategyId: string
  strategyName: string
  stages: PipelineStage[]
}

const pipelines = ref<Pipeline[]>([])
const loading = ref(true)

const selectedStrategyId = ref<string>((route.query.strategy as string) || '')

watch(() => route.query.strategy, (newId) => {
  if (newId) selectedStrategyId.value = newId as string
})

const selectedPipeline = computed(() => {
  if (!selectedStrategyId.value) return pipelines.value[0] || null
  return pipelines.value.find(p => p.strategyId === selectedStrategyId.value) || null
})

const stats = computed(() => {
  const live = pipelines.value.filter(p => p.stages[3]?.status === 'completed').length
  const testing = pipelines.value.filter(p => p.stages[2]?.status === 'completed' && p.stages[3]?.status !== 'completed').length
  const training = pipelines.value.filter(p => p.stages.some(s => s.status === 'running')).length
  const failed = pipelines.value.filter(p => p.stages.some(s => s.status === 'failed')).length
  return { total: pipelines.value.length, live, testing, training, failed }
})

function statusBadge(status: string) {
  const map: Record<string, string> = {
    pending: 'blue', running: 'amber', completed: 'green', failed: 'red',
  }
  return map[status] || 'blue'
}

function viewTask(taskId: string) {
  router.push(`/task/${taskId}`)
}

function viewStrategy(id: string) {
  router.push(`/strategy/${id}`)
}

async function loadData() {
  loading.value = true
  try {
    const taskResp = await tasksApi.list()
    const tasks = (taskResp as any).tasks || []
    const trainingTasks = tasks.filter((t: Task) => t.type === 'training')

    // Group tasks by strategy_id if available, otherwise by env
    const groups: Record<string, { name: string; tasks: Task[] }> = {}
    for (const t of trainingTasks) {
      const key = t.params?.strategy_id || t.params?.strategy || t.env || 'default'
      if (!groups[key]) groups[key] = { name: t.name.split(' ')[0] || key, tasks: [] }
      groups[key].tasks.push(t)
    }

    const stageNames = ['Feature Engineering', 'Training', 'Backtest', 'Deployment']

    pipelines.value = Object.entries(groups).map(([key, group]) => {
      const stages: PipelineStage[] = stageNames.map(name => {
        // Training stage maps to actual training tasks
        if (name === 'Training') {
          const latest = group.tasks[group.tasks.length - 1]
          return {
            name,
            status: latest.status === 'completed' ? 'completed' : latest.status === 'failed' ? 'failed' : latest.status === 'running' ? 'running' : 'pending',
            progress: latest.progress,
            sharpe: latest.metrics?.sharpe,
            taskId: latest.id,
          }
        }
        // Backtest: check for backtest-type tasks
        if (name === 'Backtest') {
          const btTasks = tasks.filter((t: Task) => t.type === 'backtest' && (t.params?.strategy_id === key || t.params?.strategy === key))
          if (btTasks.length) {
            const latest = btTasks[btTasks.length - 1]
            return { name, status: latest.status, progress: latest.progress, sharpe: latest.metrics?.sharpe, taskId: latest.id }
          }
          // Auto-complete backtest if training is completed
          if (group.tasks.some(t => t.status === 'completed')) {
            return { name, status: 'completed' as const, taskId: group.tasks[group.tasks.length - 1].id }
          }
        }
        return { name, status: 'pending' as const }
      })

      return {
        strategyId: key,
        strategyName: group.name,
        stages,
      }
    })
  } catch (e) {
    console.error('Failed to load pipeline data:', e)
    pipelines.value = []
  } finally {
    loading.value = false
  }
}

onMounted(loadData)
</script>

<template>
  <div class="pipeline-page">
    <div class="page-header">
      <h2>Pipeline</h2>
    </div>

    <!-- Stats -->
    <div class="stats-row">
      <div class="stat-card stat-blue"><span class="stat-label">Total</span><span class="stat-value">{{ stats.total }}</span></div>
      <div class="stat-card stat-green"><span class="stat-label">Live</span><span class="stat-value">{{ stats.live }}</span></div>
      <div class="stat-card stat-amber"><span class="stat-label">Testing</span><span class="stat-value">{{ stats.testing }}</span></div>
      <div class="stat-card stat-purple"><span class="stat-label">Training</span><span class="stat-value">{{ stats.training }}</span></div>
      <div class="stat-card stat-red"><span class="stat-label">Failed</span><span class="stat-value">{{ stats.failed }}</span></div>
    </div>

    <div v-if="loading" class="loading">Loading pipeline...</div>
    <div v-else-if="!pipelines.length" class="empty-state">
      <p>No training pipelines yet.</p>
      <button class="btn btn-primary btn-sm" @click="$router.push('/schedule')">+ Create Training Task</button>
    </div>

    <!-- Pipeline Table -->
    <div v-else class="card table-card">
      <table class="af pipeline-table">
        <thead>
          <tr>
            <th>Strategy</th>
            <th>Feature Eng.</th>
            <th>Training</th>
            <th>Backtest</th>
            <th>Deployment</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="p in pipelines" :key="p.strategyId" class="table-row" @click="viewStrategy(p.strategyId)">
            <td class="name-cell">{{ p.strategyName }}</td>
            <td v-for="stage in p.stages" :key="stage.name" class="stage-cell">
              <span class="badge" :class="statusBadge(stage.status)">{{ stage.status }}</span>
              <span v-if="stage.status === 'running'" class="progress-inline">
                <span class="mini-fill" :style="{ width: (stage.progress || 0) + '%' }"></span>
              </span>
              <span v-if="stage.sharpe" class="cell-metric">{{ stage.sharpe.toFixed(2) }}</span>
              <span v-if="stage.taskId" class="cell-task" @click.stop>
                <button class="btn btn-xs" @click="viewTask(stage.taskId)">View</button>
              </span>
            </td>
            <td @click.stop>
              <button class="btn btn-xs" @click="viewStrategy(p.strategyId)">View</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.pipeline-page { padding: 16px; }
.page-header { margin-bottom: 16px; }
.page-header h2 { font-size: 20px; font-weight: 600; margin: 0; }

.stats-row { display: flex; gap: 12px; margin-bottom: 20px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 18px; display: flex; flex-direction: column; gap: 4px; }
.stat-label { font-size: 11px; color: var(--text2); }
.stat-value { font-size: 22px; font-weight: 700; }
.stat-blue .stat-value { color: var(--primary); }
.stat-green .stat-value { color: var(--green); }
.stat-amber .stat-value { color: var(--amber); }
.stat-purple .stat-value { color: var(--purple); }
.stat-red .stat-value { color: var(--red); }

.loading { text-align: center; padding: 40px; color: var(--text2); }
.empty-state { text-align: center; padding: 60px 20px; color: var(--text2); }
.empty-state p { margin-bottom: 12px; }

.table-card { overflow-x: auto; }
.pipeline-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.pipeline-table th {
  text-align: left; padding: 7px 6px; color: var(--text2); font-weight: 600;
  border-bottom: 1px solid var(--border); font-size: 9px; text-transform: uppercase;
}
.pipeline-table td { padding: 6px 6px; border-bottom: 1px solid var(--border); vertical-align: middle; }
.pipeline-table tr:hover td { background: var(--hover); }

.table-row { cursor: pointer; }
.name-cell { font-weight: 500; }

.stage-cell { text-align: center; }
.stage-cell .badge { min-width: 60px; }

.progress-inline { display: inline-block; width: 40px; height: 4px; background: var(--border); border-radius: 2px; vertical-align: middle; margin-left: 4px; overflow: hidden; }
.mini-fill { display: inline-block; height: 100%; background: var(--amber); border-radius: 2px; transition: width 0.3s; }

.cell-metric { margin-left: 6px; font-size: 12px; font-weight: 600; font-family: var(--mono); color: var(--green); }

.cell-task { display: inline-block; margin-left: 4px; vertical-align: middle; }
</style>
