<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { strategiesApi } from '../services/strategies'
import { tasksApi } from '../services/tasks'
import type { Task } from '../types'

const route = useRoute()
const router = useRouter()

interface StrategyInfo {
  name: string
  filename: string
  description: string
  size: number
  modified: number
  content?: string
}

interface TrainingTaskView {
  id: string
  name: string
  status: 'completed' | 'running' | 'failed' | 'queued'
  started_at: string
  completed_at: string | null
  duration_seconds: number | null
  progress: number
  sharpe: number
  total_return: number
  algorithm: string
}

const strategyId = computed(() => route.params.id as string)
const strategy = ref<StrategyInfo | null>(null)
const strategyTasks = ref<TrainingTaskView[]>([])
const loading = ref(true)
const activeTab = ref<'info' | 'pipeline'>('info')

async function loadData() {
  loading.value = true
  try {
    // Load strategy detail
    try {
      const resp = await strategiesApi.get(strategyId.value)
      strategy.value = (resp as any) || null
    } catch {
      strategy.value = null
    }

    // Load training tasks for this strategy
    try {
      const taskResp = await tasksApi.list()
      const tasks = (taskResp as any).tasks || []
      strategyTasks.value = tasks
        .filter((t: Task) => t.type === 'training')
        .map((t: Task) => ({
          id: t.id,
          name: t.name,
          status: t.status,
          started_at: t.started_at || t.created_at,
          completed_at: t.completed_at,
          duration_seconds: t.duration_seconds,
          progress: t.progress,
          sharpe: t.metrics?.sharpe ?? 0,
          total_return: t.metrics?.total_return ?? 0,
          algorithm: t.params?.algorithm || 'ppo',
        }))
    } catch {
      strategyTasks.value = []
    }
  } catch (e) {
    console.error('Failed to load strategy:', e)
  } finally {
    loading.value = false
  }
}

function statusBadge(status: string) {
  const map: Record<string, string> = { completed: 'green', running: 'amber', failed: 'red', queued: 'blue' }
  return map[status] || 'blue'
}

function fmtFull(d: string | null) { return d ? new Date(d).toLocaleString('zh-CN') : '—' }
function fmtDur(s: number | null) { if (!s) return '—'; const m = Math.round(s / 60); return m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${m % 60}m` }

function goBack() { router.push('/strategies') }
function viewTask(id: string) { router.push(`/task/${id}`) }

onMounted(loadData)
</script>

<template>
  <div v-if="loading" class="loading-page"><p>Loading strategy...</p></div>

  <div v-else-if="strategy" class="strategy-detail">
    <div class="page-header">
      <div class="header-left">
        <button class="btn btn-sm" @click="goBack">← Strategies</button>
        <div>
          <h2>{{ strategy.name }}</h2>
          <p class="header-desc">{{ strategy.description || 'No description' }}</p>
        </div>
      </div>
    </div>

    <div class="metrics-row">
      <div class="metric-card"><span class="metric-label">File</span><span class="metric-value" style="font-size:12px">{{ strategy.filename }}</span></div>
      <div class="metric-card"><span class="metric-label">Size</span><span class="metric-value" style="font-size:12px">{{ (strategy.size / 1024).toFixed(1) }} KB</span></div>
      <div class="metric-card"><span class="metric-label">Modified</span><span class="metric-value" style="font-size:12px">{{ new Date(strategy.modified * 1000).toLocaleDateString('zh-CN') }}</span></div>
      <div class="metric-card"><span class="metric-label">Trainings</span><span class="metric-value">{{ strategyTasks.length }}</span></div>
    </div>

    <div class="tab-card">
      <div class="tab-bar">
        <button class="tab-btn" :class="{ active: activeTab === 'info' }" @click="activeTab = 'info'">
          Info
        </button>
        <button class="tab-btn" :class="{ active: activeTab === 'pipeline' }" @click="activeTab = 'pipeline'">
          Training History ({{ strategyTasks.length }})
        </button>
      </div>

      <!-- Info Tab -->
      <div v-if="activeTab === 'info'" class="tab-panel">
        <div class="info-section">
          <h4>Description</h4>
          <p class="info-text">{{ strategy.description || 'No description provided.' }}</p>
        </div>
        <div v-if="strategy.content" class="info-section">
          <h4>Source Code</h4>
          <div class="code-editor">
            <pre class="code-content">{{ strategy.content }}</pre>
          </div>
        </div>
      </div>

      <!-- Pipeline Tab -->
      <div v-if="activeTab === 'pipeline'" class="tab-panel">
        <table class="af">
          <thead>
            <tr><th>ID</th><th>Name</th><th>Status</th><th>Started</th><th>Duration</th><th>Algorithm</th><th>Sharpe</th><th>Return</th><th>Actions</th></tr>
          </thead>
          <tbody>
            <tr v-for="t in strategyTasks" :key="t.id">
              <td style="font-family:monospace">{{ t.id }}</td>
              <td>{{ t.name }}</td>
              <td><span class="badge" :class="statusBadge(t.status)">{{ t.status }}</span></td>
              <td>{{ fmtFull(t.started_at) }}</td>
              <td>{{ fmtDur(t.duration_seconds) }}</td>
              <td class="mono">{{ t.algorithm }}</td>
              <td :class="t.sharpe >= 0 ? 'positive' : 'negative'">{{ t.sharpe.toFixed(2) }}</td>
              <td :class="t.total_return >= 0 ? 'positive' : 'negative'">{{ (t.total_return * 100).toFixed(1) }}%</td>
              <td><button class="btn btn-xs" @click="viewTask(t.id)">View</button></td>
            </tr>
            <tr v-if="!strategyTasks.length"><td class="empty" colspan="9">No training runs for this strategy</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>

  <div v-else class="empty-page">
    <p>Strategy not found</p>
    <button class="btn btn-sm" @click="goBack">Back to Strategies</button>
  </div>
</template>

<style scoped>
.strategy-detail { max-width: 1200px; }

.header-left { display: flex; align-items: center; gap: 12px; }
.header-left h2 { margin: 0; }
.header-desc { color: var(--text2); margin: 2px 0 0; font-size: 12px; }

.metrics-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 16px; }
.metric-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 10px; text-align: center; }
.metric-label { font-size: 11px; color: var(--text2); display: block; margin-bottom: 3px; text-transform: uppercase; }
.metric-value { font-size: 22px; font-weight: 700; }

.tab-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.tab-bar { display: flex; gap: 0; border-bottom: 1px solid var(--border); background: var(--bg); }
.tab-btn { display: flex; align-items: center; gap: 6px; padding: 10px 16px; font-size: 12px; font-weight: 500; border: none; background: none; cursor: pointer; color: var(--text2); border-bottom: 2px solid transparent; margin-bottom: -1px; }
.tab-btn:hover { color: var(--text); background: rgba(0,0,0,0.02); }
.tab-btn.active { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; background: var(--card); }

.tab-panel { min-height: 300px; }

.info-section { padding: 14px; border-bottom: 1px solid var(--border); }
.info-section:last-child { border-bottom: none; }
.info-section h4 { font-size: 11px; font-weight: 600; color: var(--text2); text-transform: uppercase; margin: 0 0 8px; }
.info-text { font-size: 13px; color: var(--text); line-height: 1.6; margin: 0; }

.code-editor { background: #1e1e2e; border-radius: 6px; padding: 12px; max-height: 400px; overflow: auto; }
.code-content { color: #cdd6f4; font-size: 12px; font-family: 'SF Mono', 'Fira Code', monospace; margin: 0; white-space: pre-wrap; }

.loading-page { display: flex; align-items: center; justify-content: center; height: 200px; color: var(--text2); }
.empty-page { display: flex; flex-direction: column; align-items: center; justify-content: center; height: 300px; color: var(--text2); gap: 12px; }

.positive { color: var(--green); }
.negative { color: var(--red); }
.mono { font-family: var(--mono); }
</style>
