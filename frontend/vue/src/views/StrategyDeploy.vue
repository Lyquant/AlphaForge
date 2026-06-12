<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { modelsApi } from '../services/ml'
import { strategiesApi } from '../services/strategies'
import { poolsApi } from '@/services/data'
import type { Model, StrategyInfo } from '../types'

interface DeployConfig {
  model_id: string
  target_url: string
  execution_mode: 'live' | 'paper'
  stock_pool_id: string
  top_n: number
  volume_per_stock: number
  schedule_type: 'daily' | 'minute' | 'manual'
  schedule_time: string
  schedule_interval: number
}

const models = ref<Model[]>([])
const strategies = ref<StrategyInfo[]>([])
const pools = ref<any[]>([])
const loading = ref(false)
const showForm = ref(false)
const config = ref<DeployConfig>({
  model_id: '',
  target_url: 'http://47.108.150.173:9000',
  execution_mode: 'paper',
  stock_pool_id: '',
  top_n: 10,
  volume_per_stock: 100,
  schedule_type: 'daily',
  schedule_time: '09:25',
  schedule_interval: 5,
})

async function loadModels() {
  try {
    const res = await modelsApi.list()
    models.value = res.models || []
  } catch(_e) {
    models.value = []
  }
}

async function loadStrategies() {
  try {
    const res = await strategiesApi.list('deployed')
    strategies.value = (res as any).strategies || []
  } catch(_e) {
    strategies.value = []
  }
}

async function loadPools() {
  try {
    const res = await poolsApi.list()
    pools.value = (res as any).pools || []
  } catch(_e) {
    pools.value = []
  }
}

async function deploy() {
  if (!config.value.model_id) return
  loading.value = true
  try {
    const scheduleConfig: Record<string, any> = {}
    if (config.value.schedule_type === 'daily') {
      scheduleConfig.type = 'daily'
      scheduleConfig.time = config.value.schedule_time
    } else if (config.value.schedule_type === 'minute') {
      scheduleConfig.type = 'minute'
      scheduleConfig.interval_minutes = config.value.schedule_interval
    } else {
      scheduleConfig.type = 'manual'
    }

    await strategiesApi.deploy({
      model_id: config.value.model_id,
      strategy_type: 'ml',
      config: {
        stock_pool_id: config.value.stock_pool_id,
        top_n: config.value.top_n,
        volume_per_stock: config.value.volume_per_stock,
        schedule: scheduleConfig,
      },
      stock_pool_id: config.value.stock_pool_id,
      execution_mode: config.value.execution_mode,
      target_url: config.value.target_url,
    })
    showForm.value = false
    await loadStrategies()
  } catch (e: any) {
    console.error('Deploy failed:', e)
  } finally {
    loading.value = false
  }
}

async function triggerStrategy(name: string) {
  try {
    await strategiesApi.run(name)
    await loadStrategies()
  } catch (e: any) {
    console.error('Trigger failed:', e)
  }
}

async function toggleMode(s: any) {
  const newMode = s.execution_mode === 'live' ? 'paper' : 'live'
  try {
    await strategiesApi.update(s.name || s.strategy_id, { execution_mode: newMode })
    await loadStrategies()
  } catch (e: any) {
    console.error('Mode switch failed:', e)
  }
}

function fmt(n: number | undefined) {
  if (n == null) return '—'
  return n.toFixed(4)
}

onMounted(() => {
  loadModels()
  loadStrategies()
  loadPools()
})
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Strategy Deployment</h2>
      <button class="btn btn-primary btn-sm" @click="showForm = true">+ Deploy Strategy</button>
    </div>

    <!-- Deployed strategies table -->
    <div class="card table-card">
      <table class="af">
        <thead>
          <tr><th>Name</th><th>Type</th><th>Mode</th><th>Status</th><th>Last Run</th><th>Runs</th><th style="width:120px">Actions</th></tr>
        </thead>
        <tbody>
          <tr v-for="s in strategies" :key="s.strategy_id">
            <td class="name-link">{{ s.name }}</td>
            <td>{{ s.strategy_type }}</td>
            <td>
              <div class="mode-toggle">
                <button
                  class="mode-btn"
                  :class="{ active: s.execution_mode === 'live' }"
                  @click="toggleMode(s)"
                >Live</button>
                <button
                  class="mode-btn"
                  :class="{ active: s.execution_mode === 'paper' }"
                  @click="toggleMode(s)"
                >Paper</button>
              </div>
            </td>
            <td>
              <span class="status-dot" :class="s.enabled ? 'on' : 'off'"></span>
              {{ s.enabled ? 'Running' : 'Stopped' }}
            </td>
            <td class="mono">{{ s.last_run ? s.last_run.slice(0, 19) : 'Never' }}</td>
            <td>{{ s.run_count }}</td>
            <td class="actions-cell">
              <button class="btn btn-primary btn-xs" @click="triggerStrategy(s.strategy_id)">Trigger</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="!strategies.length" class="empty">No deployed strategies. Click "+ Deploy Strategy" to get started.</p>
    </div>

    <!-- Deploy form modal -->
    <div v-if="showForm" class="modal-overlay" @click="showForm = false">
      <div class="modal" @click.stop>
        <h3>Deploy Strategy</h3>

        <div class="form-group">
          <label>Select Model</label>
          <select v-model="config.model_id" class="select">
            <option value="">-- Select --</option>
            <option v-for="m in models" :key="m.id" :value="m.id">
              {{ m.name }} ({{ m.model_type }}) v{{ m.version }}
            </option>
          </select>
          <p v-if="!models.length" class="hint">No models available. Train a model on the server first.</p>
        </div>

        <div class="form-group">
          <label>Trading Terminal URL</label>
          <input v-model="config.target_url" class="input" placeholder="http://47.108.150.173:9000" />
        </div>

        <div class="form-group">
          <label>Execution Mode</label>
          <div class="radio-group">
            <label><input type="radio" v-model="config.execution_mode" value="paper" /> Paper</label>
            <label><input type="radio" v-model="config.execution_mode" value="live" /> Live</label>
          </div>
        </div>

        <div class="form-group">
          <label>Stock Pool</label>
          <select v-model="config.stock_pool_id" class="select">
            <option value="">— Select stock pool —</option>
            <option v-for="p in pools" :key="p.id" :value="p.id">{{ p.name }} ({{ p.symbols?.length || 0 }} stocks)</option>
          </select>
        </div>

        <div class="form-row">
          <div class="form-group">
            <label>Top N Stocks</label>
            <input v-model.number="config.top_n" type="number" class="input" />
          </div>
          <div class="form-group">
            <label>Volume per Stock</label>
            <input v-model.number="config.volume_per_stock" type="number" class="input" />
          </div>
        </div>

        <div class="form-group">
          <label>Schedule</label>
          <div class="radio-group">
            <label><input type="radio" v-model="config.schedule_type" value="daily" /> Daily</label>
            <label><input type="radio" v-model="config.schedule_type" value="minute" /> Every Minute</label>
            <label><input type="radio" v-model="config.schedule_type" value="manual" /> Manual</label>
          </div>
        </div>

        <div v-if="config.schedule_type === 'daily'" class="form-group">
          <label>Run Time</label>
          <input v-model="config.schedule_time" class="input" placeholder="09:25" />
        </div>

        <div v-if="config.schedule_type === 'minute'" class="form-group">
          <label>Interval (minutes)</label>
          <input v-model.number="config.schedule_interval" type="number" class="input" />
        </div>

        <div class="modal-actions">
          <button class="btn" @click="showForm = false">Cancel</button>
          <button class="btn btn-primary" @click="deploy" :disabled="loading || !config.model_id">
            {{ loading ? 'Deploying...' : 'Deploy' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.page-header h2 { margin: 0; font-size: 18px; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.table-card { overflow-x: auto; }
.name-link { font-family: var(--mono); color: var(--primary); font-weight: 500; }
.mono { font-family: var(--mono); }

.status-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 4px; }
.status-dot.on { background: var(--green); }
.status-dot.off { background: var(--text2); }

.mode-toggle { display: inline-flex; background: var(--border); border-radius: 4px; overflow: hidden; }
.mode-btn {
  padding: 2px 8px;
  border: none;
  background: transparent;
  color: var(--text2);
  font-size: 10px;
  cursor: pointer;
  transition: all 0.15s;
  font-weight: 500;
}
.mode-btn:hover { color: var(--text); }
.mode-btn.active { background: var(--primary); color: white; }

.actions-cell { white-space: nowrap; }

.empty { color: var(--text2); text-align: center; padding: 30px; font-size: 13px; }

/* Modal */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.6); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; min-width: 400px; max-width: 500px; }
.modal h3 { margin: 0 0 16px 0; }
.form-group { margin-bottom: 14px; }
.form-group label { display: block; font-size: 13px; color: var(--text2); margin-bottom: 6px; }
.form-row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }

.input, .select { width: 100%; padding: 8px 12px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); box-sizing: border-box; }
.hint { font-size: 11px; color: var(--text2); margin-top: 4px; font-style: italic; }
.radio-group { display: flex; gap: 16px; }
.radio-group label { display: flex; align-items: center; gap: 6px; cursor: pointer; font-size: 13px; }

.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 16px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: #409EFF; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
</style>
