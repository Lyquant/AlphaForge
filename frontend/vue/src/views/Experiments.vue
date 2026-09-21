<script setup lang="ts">
/**
 * ML Experiments — real experiment list with pipeline tracking.
 *
 * Each experiment represents a strategy class (e.g. "龙头股Top3日频").
 * Within each experiment, multiple training pipelines (runs) are tracked.
 */
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { experimentsApi, runsApi } from '../services/ml'

const router = useRouter()

interface ExperimentView {
  id: string
  name: string
  description: string
  run_count: number
  created_at: string
  best_sharpe: number | null
  pipeline_count: number
}

const experiments = ref<ExperimentView[]>([])
const loading = ref(false)
const showCreateForm = ref(false)
const newExp = ref({ name: '', description: '' })

async function loadExperiments() {
  loading.value = true
  try {
    const resp: any = await experimentsApi.list()
    const list = Array.isArray(resp) ? resp : (resp.experiments || resp.data || [])
    experiments.value = await Promise.all(list.map(async (e: any) => {
      // Get runs for this experiment to find best sharpe
      const runsResp: any = await runsApi.list({ experiment_id: e.id, status: 'completed' }).catch(() => ({ runs: [] }))
      const runs = runsResp.runs || []
      const bestRun = runs.reduce((best: any, r: any) => {
        const s = r.metrics?.sharpe ?? -999
        return s > (best?.metrics?.sharpe ?? -999) ? r : best
      }, null)
      return {
        id: e.id,
        name: e.name,
        description: e.description || '',
        run_count: e.run_count || runs.length,
        created_at: e.created_at || '',
        best_sharpe: bestRun?.metrics?.sharpe ?? null,
        pipeline_count: e.run_count || runs.length,
      }
    }))
  } catch (e) {
    console.error('Failed to load experiments:', e)
  } finally {
    loading.value = false
  }
}

function openExperiment(id: string) {
  router.push(`/experiments/${id}`)
}

async function createExperiment() {
  if (!newExp.value.name.trim()) return
  try {
    await experimentsApi.create({ name: newExp.value.name, description: newExp.value.description })
    showCreateForm.value = false
    newExp.value = { name: '', description: '' }
    await loadExperiments()
  } catch (e) { console.error('Failed to create experiment:', e) }
}

function fmtShort(d: string | null) {
  if (!d) return '—'
  return new Date(d).toLocaleDateString('zh-CN')
}

function fmtNum(n: number | null | undefined) {
  if (n == null) return '—'
  return n.toFixed(2)
}

onMounted(loadExperiments)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>ML Experiments</h2>
      <button class="btn btn-primary btn-sm" @click="showCreateForm = true">+ New Experiment</button>
    </div>

    <p class="page-desc">Experiments group related training runs (pipelines) under a strategy class. Each experiment can have multiple iterations.</p>

    <div v-if="loading" class="loading">Loading experiments...</div>

    <div v-else-if="experiments.length" class="exp-grid">
      <div v-for="e in experiments" :key="e.id" class="exp-card" @click="openExperiment(e.id)">
        <div class="exp-header">
          <span class="exp-name">{{ e.name }}</span>
          <span class="exp-count">{{ e.pipeline_count }} pipeline{{ e.pipeline_count !== 1 ? 's' : '' }}</span>
        </div>
        <div v-if="e.description" class="exp-desc">{{ e.description }}</div>
        <div class="exp-meta">
          <span>Best Sharpe: <strong :class="(e.best_sharpe ?? 0) >= 0 ? 'positive' : 'negative'">{{ fmtNum(e.best_sharpe) }}</strong></span>
          <span>Created: {{ fmtShort(e.created_at) }}</span>
        </div>
      </div>
    </div>

    <div v-else class="empty-state">
      <h3>No Experiments Yet</h3>
      <p>Create an experiment to start tracking ML training runs.</p>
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
            <input v-model="newExp.name" placeholder="e.g. 龙头股Top3日频" class="form-input" autofocus />
          </div>
          <div class="form-group">
            <label>Description</label>
            <input v-model="newExp.description" placeholder="Strategy class description" class="form-input" />
          </div>
        </div>
        <div class="modal-footer">
          <button class="btn" @click="showCreateForm = false">Cancel</button>
          <button class="btn btn-primary" :disabled="!newExp.name.trim()" @click="createExperiment">Create</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; }
.page-header h2 { font-size: 18px; margin: 0; }
.page-desc { font-size: 12px; color: var(--text2); margin: 0 0 16px; }

.loading { text-align: center; padding: 40px; color: var(--text2); }

.exp-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
.exp-card { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 16px; cursor: pointer; transition: all 0.15s; }
.exp-card:hover { border-color: var(--primary); box-shadow: 0 2px 8px rgba(0,0,0,0.06); }
.exp-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
.exp-name { font-weight: 600; font-size: 15px; }
.exp-count { font-size: 11px; color: var(--primary); background: rgba(59,130,246,0.1); padding: 2px 10px; border-radius: 4px; }
.exp-desc { font-size: 12px; color: var(--text2); margin-bottom: 8px; }
.exp-meta { display: flex; gap: 16px; font-size: 11px; color: var(--text3); }
.positive { color: #059669; }
.negative { color: #dc2626; }

.empty-state { text-align: center; padding: 80px; color: var(--text2); }
.empty-state h3 { color: var(--text); }

/* Create Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); width: 440px; max-width: 90vw; }
.modal-header { display: flex; justify-content: space-between; align-items: center; padding: 14px 16px; border-bottom: 1px solid var(--border); }
.modal-header h3 { margin: 0; font-size: 14px; }
.modal-close { background: none; border: none; font-size: 18px; cursor: pointer; color: var(--text2); }
.modal-body { padding: 16px; display: flex; flex-direction: column; gap: 12px; }
.modal-footer { display: flex; justify-content: flex-end; gap: 8px; padding: 12px 16px; border-top: 1px solid var(--border); }
.form-group { display: flex; flex-direction: column; gap: 4px; }
.form-group label { font-size: 11px; color: var(--text2); font-weight: 600; }
.form-input { padding: 8px 12px; font-size: 13px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); }
.form-input:focus { outline: none; border-color: var(--primary); }
.btn { padding: 6px 14px; border: 1px solid var(--border); border-radius: 6px; cursor: pointer; font-size: 13px; background: var(--card); color: var(--text); }
.btn:disabled { opacity: 0.4; }
.btn-primary { background: var(--primary); color: white; border-color: var(--primary); }
.btn-sm { padding: 4px 10px; font-size: 12px; }
</style>
