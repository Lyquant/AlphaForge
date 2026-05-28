<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { factorsApi, factorTestingApi } from '@/services/factors'
import { poolsApi } from '@/services/data'
import type { Pool } from '@/types'

interface TestJob {
  id: string
  factors: string[]
  start_date: string
  end_date: string
  status: 'running' | 'completed' | 'failed'
  progress: number
  created_at: string
  metrics: Array<{ factor: string; ic_mean: number; ic_std: number; ic_ir: number; sharpe: number; turnover: number; returns: number }>
}

const jobs = ref<TestJob[]>([])
const factorList = ref<string[]>([])
const pools = ref<Pool[]>([])
const loading = ref(false)
const pollTimer = ref<ReturnType<typeof setInterval> | null>(null)

const showCreate = ref(false)
const newTest = ref({
  factors: [] as string[],
  stock_pool: '',
  start_date: '',
  end_date: '',
})

async function loadFactors() {
  try {
    const resp = await factorsApi.list(200)
    const raw = (resp as any).factors || []
    factorList.value = raw.map((f: any) => typeof f === 'string' ? f : f.factor)
  } catch {
    factorList.value = []
  }
}

async function loadPools() {
  try {
    const resp = await poolsApi.list()
    pools.value = (resp as any).pools || []
  } catch {
    pools.value = []
  }
}

async function loadJobs() {
  try {
    const resp = await factorTestingApi.list()
    const raw = (resp as any).results || []
    jobs.value = raw.map((j: any) => ({
      id: j.id,
      factors: j.factors || [],
      start_date: j.start_date || '',
      end_date: j.end_date || '',
      status: j.status || 'running',
      progress: j.progress ?? 0,
      created_at: (j.created_at || '').slice(0, 16).replace('T', ' '),
      metrics: j.metrics || [],
    }))
  } catch {
    jobs.value = []
  }
}

async function loadComparison() {
  try {
    const resp = await factorTestingApi.comparison()
    // Store comparison for display — use as computed fallback
    comparisonData.value = (resp as any).comparison || []
  } catch {
    comparisonData.value = []
  }
}

const comparisonData = ref<Array<{ factor: string; ic_mean: number; ic_ir: number; monotonicity: number }>>([])

function toggleFactor(f: string) {
  const idx = newTest.value.factors.indexOf(f)
  if (idx >= 0) newTest.value.factors.splice(idx, 1)
  else newTest.value.factors.push(f)
}

async function runTest() {
  if (newTest.value.factors.length === 0) return
  loading.value = true
  try {
    await factorTestingApi.run({
      factors: newTest.value.factors,
      stock_pool: newTest.value.stock_pool,
      start_date: newTest.value.start_date,
      end_date: newTest.value.end_date,
    })
    showCreate.value = false
    newTest.value = { factors: [], stock_pool: '', start_date: '', end_date: '' }
    loadJobs()
  } catch (e: any) {
    console.error('Test failed:', e)
  } finally {
    loading.value = false
  }
}

function getStatusBadge(status: string) {
  const map: Record<string, string> = { completed: 'green', running: 'amber', failed: 'red' }
  return map[status] || 'blue'
}

function startPolling() {
  pollTimer.value = setInterval(() => {
    const hasRunning = jobs.value.some(j => j.status === 'running')
    if (hasRunning) loadJobs()
  }, 3000)
}

onMounted(() => {
  loadFactors()
  loadPools()
  loadJobs()
  loadComparison()
  startPolling()
})

onUnmounted(() => {
  if (pollTimer.value) clearInterval(pollTimer.value)
})
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Factor Analysis</h2>
      <button class="btn btn-primary btn-sm" @click="showCreate = true">+ New Test</button>
    </div>

    <!-- Comparison table from real data -->
    <div class="card" style="margin-bottom: 16px;" v-if="comparisonData.length">
      <div class="card-title">Factor Comparison (Top by |IC|)</div>
      <table class="af">
        <thead>
          <tr><th>Factor</th><th>IC Mean</th><th>IC IR</th><th>Monotonicity</th></tr>
        </thead>
        <tbody>
          <tr v-for="c in comparisonData" :key="c.factor">
            <td class="mono">{{ c.factor }}</td>
            <td :class="c.ic_mean > 0 ? 'positive' : 'negative'">{{ (c.ic_mean * 100).toFixed(2) }}%</td>
            <td>{{ c.ic_ir.toFixed(2) }}</td>
            <td>{{ c.monotonicity.toFixed(3) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Test History -->
    <div class="section-title">Test History</div>
    <div v-if="jobs.length" class="card">
      <table class="af">
        <thead>
          <tr>
            <th>Factors</th>
            <th>Pool</th>
            <th>Status</th>
            <th>Progress</th>
            <th>IC Mean</th>
            <th>IC IR</th>
            <th>Created</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="j in jobs" :key="j.id">
            <td class="factor-cell mono">{{ j.factors.join(', ') }}</td>
            <td class="mono" style="font-size:10px">{{ j.start_date || '-' }}</td>
            <td><span class="badge" :class="getStatusBadge(j.status)">{{ j.status }}</span></td>
            <td>
              <div class="progress-cell" v-if="j.status === 'running'">
                <div class="mini-bar"><div class="mini-fill" :style="{ width: j.progress + '%' }"></div></div>
                <span>{{ j.progress }}%</span>
              </div>
            </td>
            <td>
              <span v-if="j.status === 'completed'">
                {{ j.metrics?.length ? (j.metrics[0].ic_mean * 100).toFixed(2) + '%' : '-' }}
              </span>
              <span v-else class="loading">...</span>
            </td>
            <td>{{ j.status === 'completed' ? (j.metrics?.[0]?.ic_ir?.toFixed(2) || '-') : '-' }}</td>
            <td class="date-cell">{{ j.created_at }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else class="empty">No test results yet. Click "+ New Test" to start.</div>

    <!-- Create Modal -->
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate = false">
      <div class="modal-content">
        <h3>New Factor Test</h3>
        <div class="form-row" style="flex-direction:column;align-items:stretch;">
          <label>Select Factors</label>
          <div class="factor-select">
            <div
              v-for="f in factorList"
              :key="f"
              class="factor-option"
              :class="{ selected: newTest.factors.includes(f) }"
              @click="toggleFactor(f)"
            >
              {{ newTest.factors.includes(f) ? '✓' : '○' }} {{ f }}
            </div>
          </div>
        </div>
        <div class="form-row">
          <label>Stock Pool</label>
          <select v-model="newTest.stock_pool" class="input">
            <option value="">Full Universe</option>
            <option v-for="p in pools" :key="p.id" :value="p.id">{{ p.name }}</option>
          </select>
        </div>
        <div class="form-row">
          <label>Start Date</label>
          <input v-model="newTest.start_date" type="date" class="input" />
        </div>
        <div class="form-row">
          <label>End Date</label>
          <input v-model="newTest.end_date" type="date" class="input" />
        </div>
        <div class="dialog-actions">
          <button class="btn btn-sm" @click="showCreate = false">Cancel</button>
          <button class="btn btn-primary btn-sm" @click="runTest" :disabled="loading || newTest.factors.length === 0">Run Test</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.section-title { font-size: 14px; font-weight: 600; color: var(--text); margin-bottom: 12px; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; margin-bottom: 12px; }
.card-title { font-size: 10px; text-transform: uppercase; color: var(--text2); font-weight: 600; margin-bottom: 10px; }
.af { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.af tbody tr:hover td { background: var(--hover); }

.factor-cell { max-width: 250px; overflow: hidden; text-overflow: ellipsis; }
.date-cell { font-size: 11px; color: var(--text2); }
.positive { color: var(--green); font-weight: 600; }
.negative { color: var(--red); font-weight: 600; }
.loading { color: var(--text2); }
.mono { font-family: var(--mono); }

.progress-cell { display: flex; align-items: center; gap: 8px; }
.mini-bar { flex: 1; height: 6px; background: var(--border); border-radius: 3px; overflow: hidden; min-width: 60px; }
.mini-fill { height: 100%; background: linear-gradient(90deg, #3b82f6, #059669); border-radius: 3px; }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }
.badge.green { background: #d1fae5; color: #065f46; }
.badge.amber { background: #fef3c7; color: #92400e; }
.badge.red { background: #fee2e2; color: #991b1b; }
.badge.blue { background: #dbeafe; color: #1e40af; }

.dialog-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
.form-row { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }
.form-row label { font-size: 13px; color: var(--text2); min-width: 100px; }
.input { flex: 1; padding: 6px 10px; font-size: 13px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); }

.factor-select { display: flex; flex-direction: column; gap: 4px; background: var(--bg); border-radius: 6px; padding: 8px; max-height: 200px; overflow-y: auto; }
.factor-option { padding: 6px 10px; border-radius: 4px; cursor: pointer; font-size: 12px; font-family: var(--mono); }
.factor-option:hover { background: var(--hover); }
.factor-option.selected { background: var(--selected-bg); color: var(--primary); }

.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal-content { background: var(--card); border-radius: var(--radius); padding: 24px; width: 460px; box-shadow: var(--shadow); }
.modal-content h3 { margin: 0 0 16px; font-size: 16px; }

.empty { text-align: center; padding: 30px; color: var(--text2); font-size: 13px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: #409EFF; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
</style>
