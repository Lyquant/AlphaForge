<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { tasksApi } from '../services/tasks'
import { usePolling } from '../composables'
import type { Task } from '../types'

const route = useRoute()
const router = useRouter()

const task = ref<Task | null>(null)
const loading = ref(true)

async function loadTask() {
  try { task.value = await tasksApi.get(route.params.id as string) }
  catch(e) { task.value = null }
  finally { loading.value = false }
}

const { start, stop } = usePolling(loadTask, 2000)
onMounted(() => { loadTask(); start() })
onUnmounted(stop)

function goBack() { router.push('/tasks') }

async function retryTask() {
  if (!task.value) return
  try { const d = await tasksApi.retry(task.value.id); router.push(`/task/${d.id}`) }
  catch(e) { console.error(e) }
}

async function cancelTask() {
  if (!task.value) return
  try { await tasksApi.cancel(task.value.id); task.value = await tasksApi.get(task.value.id) }
  catch(e) { console.error(e) }
}

const isRunning = computed(() => task.value?.status === 'running' || task.value?.status === 'assigned')
const statusBadge = (s: string) => ({ completed:'green', running:'amber', queued:'blue', failed:'red', cancelled:'gray', assigned:'amber' }[s] || 'blue')
const typeLabel = (t: string) => ({ training:'Training', backtest:'Backtest', hpo:'HPO', factor_mining:'Factor Mining', factor_testing:'Factor Test', factor_compute:'Factor Compute' }[t] || t)

function pad(n: number) { return n.toString().padStart(2, '0') }
function fmtTime(d?: string | null) {
  if (!d) return ''
  const dt = new Date(d)
  return `${pad(dt.getHours())}:${pad(dt.getMinutes())}:${pad(dt.getSeconds())}`
}
function fmtDate(d?: string | null) {
  if (!d) return '—'
  return new Date(d).toLocaleString('zh-CN')
}
function fmtDur(sec?: number | null) {
  if (sec == null) return '—'
  const m = Math.floor(sec / 60), s = Math.floor(sec % 60)
  return m > 0 ? `${m}m ${s}s` : `${s}s`
}

/* Build execution log entries from available data */
const logEntries = computed(() => {
  const t = task.value
  if (!t) return []
  const entries: { time: string; text: string; type: string }[] = []

  if (t.created_at) entries.push({ time: fmtTime(t.created_at), text: 'Task queued', type: 'info' })
  if (t.started_at) entries.push({ time: fmtTime(t.started_at), text: 'Task started' + (t.worker_name ? ` on ${t.worker_name}` : ''), type: 'info' })
  if (t.status === 'running' || t.status === 'assigned') {
    const pd = t.progress_detail
    if (pd?.stage) {
      entries.push({ time: '', text: `[${pd.stage}] ${pd.detail || 'in progress...'}`, type: 'active' })
      if (pd.stage_progress) entries.push({ time: '', text: `  Stage progress: ${Math.round(pd.stage_progress)}%`, type: 'dim' })
    }
    entries.push({ time: '', text: `Overall: ${Math.round(t.progress)}% complete`, type: 'dim' })
    if (pd?.worker) entries.push({ time: '', text: `Worker: CPU ${(pd.worker.cpu_pct || 0).toFixed(0)}% · Mem ${(pd.worker.memory_pct || 0).toFixed(0)}%`, type: 'dim' })
  }
  if (t.completed_at) entries.push({ time: fmtTime(t.completed_at), text: t.status === 'completed' ? 'Task completed' : `Task ${t.status}${t.error ? ': ' + t.error : ''}`, type: t.status === 'completed' ? 'ok' : 'err' })
  return entries
})
</script>

<template>
  <div v-if="loading" class="placeholder"><p>Loading...</p></div>

  <div v-else-if="task" class="exec-page">
    <!-- Header -->
    <div class="page-header">
      <div style="display:flex;align-items:center;gap:10px">
        <button class="btn btn-sm" @click="goBack">← Back</button>
        <h2>{{ task.id }}</h2>
        <span class="badge" :class="statusBadge(task.status)">{{ task.status }}</span>
        <span class="badge blue">{{ typeLabel(task.type) }}</span>
      </div>
      <div style="display:flex;gap:6px">
        <button v-if="task.status === 'failed'" class="btn btn-sm btn-primary" @click="retryTask">Retry</button>
        <button v-if="task.status === 'queued' || task.status === 'running'" class="btn btn-sm btn-danger" @click="cancelTask">Cancel</button>
      </div>
    </div>

    <!-- Progress bar -->
    <div class="card" style="margin-bottom:16px;padding:14px 18px">
      <div class="progress-track">
        <div class="progress-fill" :style="{ width: task.progress + '%', background: task.status === 'failed' ? 'var(--red)' : task.status === 'completed' ? 'var(--green)' : 'var(--primary)' }"></div>
      </div>
      <div class="progress-foot">
        <span>{{ Math.round(task.progress) }}%</span>
        <span v-if="task.duration_seconds">{{ fmtDur(task.duration_seconds) }}</span>
        <span v-if="task.progress_detail?.eta_seconds && isRunning">ETA {{ fmtDur(task.progress_detail.eta_seconds) }}</span>
      </div>
    </div>

    <!-- Info + Activity row -->
    <div class="grid-2" style="margin-bottom:16px">
      <div class="card">
        <div class="card-title">Execution Info</div>
        <div class="info-grid">
          <div class="ir"><span class="il">Worker</span><span class="mono">{{ task.worker_name || '—' }}</span></div>
          <div class="ir"><span class="il">Env</span><span class="mono">{{ task.env || '—' }}</span></div>
          <div class="ir"><span class="il">Priority</span><span class="badge" :class="task.priority > 0 ? 'red' : 'blue'" style="font-size:10px">{{ task.priority > 0 ? 'High' : 'Normal' }}</span></div>
          <div class="ir"><span class="il">Created</span><span>{{ fmtDate(task.created_at) }}</span></div>
          <div class="ir"><span class="il">Started</span><span>{{ fmtDate(task.started_at) }}</span></div>
          <div class="ir"><span class="il">Completed</span><span>{{ fmtDate(task.completed_at) }}</span></div>
        </div>
      </div>

      <div style="display:flex;flex-direction:column;gap:12px">
        <!-- Current Activity -->
        <div v-if="task.progress_detail?.detail || task.status === 'queued'" class="card" style="flex:1">
          <div class="card-title">Current Activity</div>
          <p v-if="task.status === 'queued'" style="font-size:12px;color:var(--text2);margin:0">Waiting for available worker...</p>
          <p v-else-if="task.progress_detail?.detail" style="font-size:12px;color:var(--text2);margin:0;line-height:1.5">
            <span class="mono" style="color:var(--primary);font-size:11px">{{ task.progress_detail.stage }}</span><br>
            {{ task.progress_detail.detail }}
          </p>
        </div>

        <!-- Worker Resources -->
        <div v-if="task.progress_detail?.worker" class="card">
          <div class="card-title">Worker Resources</div>
          <div class="res-list">
            <div class="rr"><span class="rl">CPU</span><div class="rt"><div class="rf" :style="{width:(task.progress_detail.worker.cpu_pct||0)+'%'}" :class="(task.progress_detail.worker.cpu_pct||0)>80?'h':(task.progress_detail.worker.cpu_pct||0)>60?'m':'l'"></div></div><span class="rp">{{ (task.progress_detail.worker.cpu_pct||0).toFixed(0) }}%</span></div>
            <div class="rr"><span class="rl">Mem</span><div class="rt"><div class="rf" :style="{width:(task.progress_detail.worker.memory_pct||0)+'%'}" :class="(task.progress_detail.worker.memory_pct||0)>80?'h':(task.progress_detail.worker.memory_pct||0)>60?'m':'l'"></div></div><span class="rp">{{ (task.progress_detail.worker.memory_pct||0).toFixed(0) }}%</span></div>
          </div>
        </div>

        <!-- Error -->
        <div v-if="task.error" class="card" style="border-color:var(--red)">
          <div class="card-title">Error</div>
          <pre style="font-size:11px;color:var(--red);white-space:pre-wrap;word-break:break-all;margin:0;background:var(--bg);padding:8px;border-radius:6px">{{ task.error }}</pre>
        </div>
      </div>
    </div>

    <!-- Execution Log -->
    <div class="card">
      <div class="card-title">Execution Log</div>
      <div class="log-list">
        <div v-for="(e, i) in logEntries" :key="i" class="log-line" :class="e.type">
          <span v-if="e.time" class="log-time">{{ e.time }}</span>
          <span>{{ e.text }}</span>
        </div>
        <div v-if="isRunning && !logEntries.length" class="log-line info">⏳ Task is starting...</div>
        <div v-if="!logEntries.length && !isRunning" class="log-line dim" style="padding:10px 0">No execution logs available.</div>
      </div>
    </div>
  </div>

  <div v-else class="placeholder"><h2>Task not found</h2><button class="btn" @click="goBack">Go Back</button></div>
</template>

<style scoped>
.exec-page { padding-bottom: 40px; }

/* Progress */
.progress-track { height: 6px; background: var(--bg); border-radius: 99px; overflow: hidden; }
.progress-fill { height: 100%; border-radius: 99px; transition: width .4s ease; }
.progress-foot { display: flex; gap: 14px; margin-top: 6px; font-size: 11px; color: var(--text2); }
.progress-foot span:first-child { font-weight: 600; color: var(--text); }

/* Info grid */
.info-grid { display: flex; flex-direction: column; gap: 4px; }
.ir { display: flex; justify-content: space-between; align-items: center; font-size: 12px; }
.il { color: var(--text2); }
.ir .mono { font-family: var(--mono); }

/* Worker resources */
.res-list { display: flex; flex-direction: column; gap: 5px; }
.rr { display: flex; align-items: center; gap: 6px; }
.rl { font-size: 11px; color: var(--text2); width: 30px; }
.rt { flex: 1; height: 4px; background: var(--bg); border-radius: 2px; overflow: hidden; }
.rf { height: 100%; border-radius: 2px; transition: width .4s; }
.rf.l { background: var(--green); }
.rf.m { background: var(--amber); }
.rf.h { background: var(--red); }
.rp { font-size: 10px; font-family: var(--mono); width: 28px; text-align: right; }

/* Log */
.log-list { display: flex; flex-direction: column; }
.log-line { display: flex; align-items: baseline; gap: 12px; padding: 3px 0; font-size: 12px; border-bottom: 1px solid var(--bg); }
.log-line:last-child { border-bottom: none; }
.log-time { font-family: var(--mono); font-size: 10px; color: var(--text2); min-width: 60px; }
.log-line.info { color: var(--text2); }
.log-line.active { color: var(--text); font-weight: 500; }
.log-line.dim { color: var(--text2); font-size: 11px; }
.log-line.ok { color: var(--green); font-weight: 500; }
.log-line.err { color: var(--red); }
</style>
