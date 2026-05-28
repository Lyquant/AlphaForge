<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { miningApi } from '@/services/factors'

interface MiningJob {
  id: string
  name: string
  template: string
  status: 'running' | 'completed' | 'failed' | 'cancelled'
  progress: number
  created_at: string
  completed_at: string | null
  results: Array<{ factor_count?: number }>
}

interface Template {
  id: string
  name: string
  description: string
  factor_count: number
}

const jobs = ref<MiningJob[]>([])
const templates = ref<Template[]>([])
const loading = ref(false)
const pollTimer = ref<ReturnType<typeof setInterval> | null>(null)

async function loadData() {
  loading.value = true
  try {
    const [jobsRes, tplRes] = await Promise.all([
      miningApi.listJobs(),
      miningApi.templates(),
    ])
    jobs.value = ((jobsRes as any).jobs || []).map((j: any) => ({
      id: j.id,
      name: j.name,
      template: j.template,
      status: j.status,
      progress: j.progress ?? 0,
      created_at: j.created_at?.slice(0, 16).replace('T', ' ') || '',
      results: j.results || [],
    }))
    templates.value = (tplRes as any).templates || []
  } catch {
    jobs.value = []
    templates.value = []
  } finally {
    loading.value = false
  }
}

const showCreate = ref(false)
const newJob = ref({ name: '', template: '' })

async function startMining() {
  if (!newJob.value.name || !newJob.value.template) return
  try {
    await miningApi.createJob({
      name: newJob.value.name,
      template: newJob.value.template.toLowerCase().replace(/\s+/g, '_'),
    })
    showCreate.value = false
    newJob.value = { name: '', template: '' }
    loadData()
  } catch (e: any) {
    console.error('Mining job creation failed:', e)
  }
}

function getStatusBadge(status: string) {
  const map: Record<string, string> = { completed: 'green', running: 'amber', failed: 'red', cancelled: 'blue' }
  return map[status] || 'blue'
}

function startPolling() {
  pollTimer.value = setInterval(() => {
    const hasRunning = jobs.value.some(j => j.status === 'running')
    if (hasRunning) loadData()
  }, 5000)
}

onMounted(() => {
  loadData()
  startPolling()
})

onUnmounted(() => {
  if (pollTimer.value) clearInterval(pollTimer.value)
})
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Factor Mining</h2>
      <button class="btn btn-primary btn-sm" @click="showCreate = true">+ New Mining Job</button>
    </div>

    <div class="section-title">Mining Templates</div>
    <div class="grid grid-3" style="margin-bottom: 20px;">
      <div v-for="t in templates" :key="t.id" class="template-card" @click="newJob.template = t.name; showCreate = true">
        <div class="template-info">
          <div class="template-name">{{ t.name }}</div>
          <div class="template-desc">{{ t.description }} ({{ t.factor_count }} factors)</div>
        </div>
      </div>
    </div>

    <div class="section-title">Mining History</div>
    <div v-if="loading" class="loading-state">Loading...</div>
    <div v-else-if="jobs.length" class="card">
      <table class="af">
        <thead>
          <tr>
            <th>Job</th>
            <th>Status</th>
            <th>Template</th>
            <th>Progress</th>
            <th>Created</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="job in jobs" :key="job.id">
            <td class="name-cell">{{ job.name }}</td>
            <td><span class="badge" :class="getStatusBadge(job.status)">{{ job.status }}</span></td>
            <td><span class="badge blue">{{ job.template }}</span></td>
            <td>
              <div class="progress-cell" v-if="job.status === 'running'">
                <div class="mini-bar"><div class="mini-fill" :style="{ width: job.progress + '%' }"></div></div>
                <span>{{ job.progress }}%</span>
              </div>
              <span v-else>-</span>
            </td>
            <td class="date-cell">{{ job.created_at }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else class="empty-state">No mining jobs yet</div>

    <div class="info-section">
      <div class="info-content">
        <div class="info-title">How Factor Mining Works</div>
        <div class="info-text">
          Factor mining automatically generates candidate factors by combining technical indicators,
          price patterns, and fundamental metrics. The system evaluates each candidate using IC, IR,
          and statistical significance to identify promising factors.
        </div>
      </div>
    </div>

    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate = false">
      <div class="modal-content">
        <h3>New Mining Job</h3>
        <div class="form-row">
          <label>Job Name</label>
          <input v-model="newJob.name" class="input" placeholder="e.g. Momentum Factors Mining" />
        </div>
        <div class="form-row">
          <label>Template</label>
          <select v-model="newJob.template" class="input">
            <option value="">Select template...</option>
            <option v-for="t in templates" :key="t.id" :value="t.name">{{ t.name }}</option>
          </select>
        </div>
        <div class="dialog-actions">
          <button class="btn btn-sm" @click="showCreate = false">Cancel</button>
          <button class="btn btn-primary btn-sm" @click="startMining">Start Mining</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.section-title { font-size: 14px; font-weight: 600; color: var(--text); margin-bottom: 12px; }

.template-card {
  display: flex; align-items: center; gap: 12px;
  background: var(--card); border: 1px solid var(--border);
  border-radius: var(--radius); padding: 14px; cursor: pointer;
  transition: all 0.12s;
}
.template-card:hover { border-color: var(--primary); box-shadow: 0 2px 8px rgba(59,130,246,0.15); }
.template-name { font-size: 13px; font-weight: 600; }
.template-desc { font-size: 11px; color: var(--text2); }

.name-cell { font-weight: 500; }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }
.badge.green { background: #d1fae5; color: #065f46; }
.badge.amber { background: #fef3c7; color: #92400e; }
.badge.red { background: #fee2e2; color: #991b1b; }
.badge.blue { background: #dbeafe; color: #1e40af; }

.date-cell { font-size: 11px; color: var(--text2); }

.info-section { display: flex; gap: 12px; margin-top: 20px; padding: 16px; background: var(--bg); border-radius: var(--radius); }
.info-title { font-size: 13px; font-weight: 600; margin-bottom: 4px; }
.info-text { font-size: 12px; color: var(--text2); line-height: 1.5; }

.dialog-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
.form-row { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }
.form-row label { font-size: 13px; color: var(--text2); min-width: 100px; }
.input { flex: 1; padding: 6px 10px; font-size: 13px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); }

.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal-content { background: var(--card); border-radius: var(--radius); padding: 24px; width: 420px; box-shadow: var(--shadow); }
.modal-content h3 { margin: 0 0 16px; font-size: 16px; }

.progress-cell { display: flex; align-items: center; gap: 8px; }
.mini-bar { flex: 1; height: 6px; background: var(--border); border-radius: 3px; overflow: hidden; min-width: 60px; }
.mini-fill { height: 100%; background: linear-gradient(90deg, #3b82f6, #059669); border-radius: 3px; }

.loading-state, .empty-state { text-align: center; padding: 32px; color: var(--text2); }
</style>
