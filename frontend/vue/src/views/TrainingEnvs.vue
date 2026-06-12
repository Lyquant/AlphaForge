<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { trainingApi } from '../services/training'

interface EnvConfig {
  name: string
  env_type: string
  class_path: string
  description: string
  params_schema: Record<string, any>
  requires_gpu: boolean
  dependencies: string[]
  enabled: boolean
  tags: string[]
}

const envs = ref<EnvConfig[]>([])
const loading = ref(false)
const showCreate = ref(false)
const showDetail = ref(false)
const editingEnv = ref<EnvConfig | null>(null)
const selectedEnv = ref<EnvConfig | null>(null)
const testResult = ref<Record<string, any> | null>(null)
const testing = ref(false)

const defaultSchema: Record<string, any> = {
  rl: {
    algorithm: { type: 'string', enum: ['ppo', 'a2c', 'dqn'], default: 'ppo' },
    timesteps: { type: 'integer', default: 100000 },
  },
  qlib: {
    model: { type: 'string', default: 'lightgbm' },
  },
  optuna: {
    n_trials: { type: 'integer', default: 100 },
    sampler: { type: 'string', enum: ['TPESampler', 'RandomSampler'], default: 'TPESampler' },
  },
  factor: {
    factor_type: { type: 'string', default: 'technical' },
  },
}

const form = ref({
  name: '',
  env_type: 'rl',
  class_path: '',
  description: '',
  params_schema: '{}' as string,
  requires_gpu: false,
  dependencies: '',
  tags: '',
})

async function load() {
  loading.value = true
  try {
    const resp = await trainingApi.listEnvs()
    envs.value = (resp as any).data || (resp as any) || []
  } catch(_e) {
    envs.value = []
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingEnv.value = null
  form.value = {
    name: '',
    env_type: 'rl',
    class_path: 'server.training.envs.rl_env.RLEnv',
    description: '',
    params_schema: '{}' as string,
    requires_gpu: false,
    dependencies: '',
    tags: '',
  }
  showCreate.value = true
}

function openEdit(env: EnvConfig) {
  editingEnv.value = env
  form.value = {
    name: env.name,
    env_type: env.env_type,
    class_path: env.class_path,
    description: env.description,
    params_schema: JSON.stringify(env.params_schema),
    requires_gpu: env.requires_gpu,
    dependencies: env.dependencies.join(', '),
    tags: env.tags.join(', '),
  }
  showCreate.value = true
}

function onTypeChange() {
  const s = defaultSchema[form.value.env_type]
  if (s) {
    form.value.params_schema = JSON.stringify(s)
  }
  const base = `server.training.envs.${form.value.env_type}_env`
  const cls = form.value.env_type.charAt(0).toUpperCase() + form.value.env_type.slice(1) + 'Env'
  form.value.class_path = `${base}.${cls}`
}

async function submit() {
  if (!form.value.name || !form.value.class_path) return
  let parsedSchema: Record<string, any> = {}
  try { parsedSchema = JSON.parse(form.value.params_schema) } catch(_e) { /* keep empty */ }
  const data = {
    name: form.value.name,
    env_type: form.value.env_type,
    class_path: form.value.class_path,
    description: form.value.description,
    params_schema: parsedSchema,
    requires_gpu: form.value.requires_gpu,
    dependencies: form.value.dependencies.split(',').map(s => s.trim()).filter(Boolean),
    tags: form.value.tags.split(',').map(s => s.trim()).filter(Boolean),
  }
  try {
    if (editingEnv.value) {
      await trainingApi.updateEnv(editingEnv.value.name, data)
    } else {
      await trainingApi.createEnv(data)
    }
    showCreate.value = false
    await load()
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Save failed')
  }
}

async function toggleEnable(env: EnvConfig) {
  try {
    if (env.enabled) {
      await trainingApi.disableEnv(env.name)
    } else {
      await trainingApi.enableEnv(env.name)
    }
    await load()
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Toggle failed')
  }
}

async function remove(env: EnvConfig) {
  if (!confirm(`Delete environment "${env.name}"?`)) return
  try {
    await trainingApi.deleteEnv(env.name)
    await load()
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Delete failed')
  }
}

async function test(env: EnvConfig) {
  selectedEnv.value = env
  showDetail.value = true
  testResult.value = null
  testing.value = true
  try {
    testResult.value = await trainingApi.testEnv(env.name)
  } catch (e: any) {
    testResult.value = {
      status: 'error',
      error: e.response?.data?.detail || 'Test failed',
    }
  } finally {
    testing.value = false
  }
}

function typeColor(type: string) {
  const m: Record<string, string> = { rl: 'rl', qlib: 'qlib', optuna: 'optuna', factor: 'factor' }
  return m[type] || 'gray'
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>ML Training Environments</h2>
      <button class="btn btn-primary btn-sm" @click="openCreate">+ New Environment</button>
    </div>

    <div class="card table-card">
      <table v-if="envs.length" class="af env-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Class</th>
            <th>Description</th>
            <th>GPU</th>
            <th>Dependencies</th>
            <th>Status</th>
            <th style="width:160px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="env in envs" :key="env.name" :class="{ disabled: !env.enabled }">
            <td class="env-name">
              <span class="type-dot" :class="'type-' + typeColor(env.env_type)"></span>
              {{ env.name }}
            </td>
            <td><code class="type-badge">{{ env.env_type }}</code></td>
            <td class="class-path" :title="env.class_path">{{ env.class_path }}</td>
            <td class="desc">{{ env.description || '—' }}</td>
            <td class="center">{{ env.requires_gpu ? 'Yes' : 'No' }}</td>
            <td class="deps">{{ env.dependencies.join(', ') || '—' }}</td>
            <td>
              <span class="badge" :class="env.enabled ? 'green' : 'gray'">
                {{ env.enabled ? 'Enabled' : 'Disabled' }}
              </span>
            </td>
            <td class="actions">
              <button class="btn-link" @click="test(env)" title="Test">Test</button>
              <button class="btn-link" @click="toggleEnable(env)" :title="env.enabled ? 'Disable' : 'Enable'">
                {{ env.enabled ? 'Disable' : 'Enable' }}
              </button>
              <button class="btn-link" @click="openEdit(env)" title="Edit">Edit</button>
              <button class="btn-link danger" @click="remove(env)" title="Delete">Del</button>
            </td>
          </tr>
        </tbody>
      </table>
      <div v-else class="empty-state">
        <p>No training environments registered.</p>
        <button class="btn btn-primary btn-sm" @click="openCreate">Add one</button>
      </div>
    </div>

    <!-- Create / Edit dialog -->
    <div v-if="showCreate" class="modal-overlay" @click.self="showCreate = false">
      <div class="modal-content modal-lg">
        <h3>{{ editingEnv ? 'Edit' : 'Create' }} ML Environment</h3>
        <div class="form-grid">
          <div class="form-row">
            <label>Name</label>
            <input v-model="form.name" class="input" placeholder="e.g. rl, qlib" :disabled="!!editingEnv" />
          </div>
          <div class="form-row">
            <label>Type</label>
            <select v-model="form.env_type" class="input" @change="onTypeChange" :disabled="!!editingEnv">
              <option value="rl">RL (PPO/A2C/DQN)</option>
              <option value="qlib">Qlib</option>
              <option value="optuna">Optuna (HPO)</option>
              <option value="factor">Factor</option>
            </select>
          </div>
          <div class="form-row full">
            <label>Class Path</label>
            <input v-model="form.class_path" class="input" placeholder="server.training.envs.rl_env.RLEnv" />
          </div>
          <div class="form-row full">
            <label>Description</label>
            <input v-model="form.description" class="input" placeholder="Environment description" />
          </div>
          <div class="form-row">
            <label>Dependencies</label>
            <input v-model="form.dependencies" class="input" placeholder="stable-baselines3, gymnasium" />
          </div>
          <div class="form-row">
            <label>Tags</label>
            <input v-model="form.tags" class="input" placeholder="reinforcement-learning, quant" />
          </div>
          <div class="form-row full">
            <label>
              <input type="checkbox" v-model="form.requires_gpu" /> Requires GPU
            </label>
          </div>
          <div class="form-row full">
            <label>Params Schema (JSON)</label>
            <textarea v-model="form.params_schema" class="input textarea-mono" rows="6"
              placeholder='{"algorithm": {"type": "string", "default": "ppo"}}' />
          </div>
        </div>
        <div class="dialog-actions">
          <button class="btn btn-sm" @click="showCreate = false">Cancel</button>
          <button class="btn btn-primary btn-sm" @click="submit">{{ editingEnv ? 'Update' : 'Create' }}</button>
        </div>
      </div>
    </div>

    <!-- Test result panel -->
    <div v-if="showDetail && selectedEnv" class="modal-overlay" @click.self="showDetail = false">
      <div class="modal-content">
        <h3>ML Test: {{ selectedEnv.name }}</h3>
        <div v-if="testing" class="testing-indicator">Running test...</div>
        <div v-else-if="testResult">
          <div class="test-result" :class="testResult.status === 'ok' ? 'pass' : 'fail'">
            <span class="result-status">{{ testResult.status }}</span>
            <span v-if="testResult.message" class="result-msg">{{ testResult.message }}</span>
            <span v-if="testResult.error" class="result-err">{{ testResult.error }}</span>
          </div>
        </div>
        <div class="dialog-actions">
          <button class="btn btn-sm" @click="showDetail = false">Close</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.page-header h2 { margin: 0; font-size: 18px; }

.card.table-card { overflow-x: auto; }
.env-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.env-table th {
  text-align: left;
  padding: 7px 6px;
  color: var(--text2);
  font-weight: 600;
  font-size: 9px;
  text-transform: uppercase;
  border-bottom: 1px solid var(--border);
  position: sticky;
  top: 0;
  background: var(--card);
  z-index: 1;
}
.env-table td { padding: 6px 6px; border-bottom: 1px solid var(--border); }
.env-table tr:hover td { background: var(--hover); }
.env-table tr.disabled td { opacity: 0.5; }

.env-name { font-weight: 600; display: flex; align-items: center; gap: 8px; }

.type-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.type-rl { background: var(--purple); }
.type-qlib { background: var(--primary); }
.type-optuna { background: var(--amber); }
.type-factor { background: var(--green); }

.type-badge {
  background: var(--bg);
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 11px;
  font-family: monospace;
  color: var(--text2);
}
.class-path {
  font-family: var(--mono);
  font-size: 11px;
  max-width: 250px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text2);
}
.desc { color: var(--text2); font-size: 11px; max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.center { text-align: center; }
.deps { font-size: 11px; color: var(--text2); font-family: var(--mono); max-width: 150px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.actions { display: flex; gap: 4px; flex-wrap: nowrap; }
.btn-link {
  background: none;
  border: none;
  color: var(--primary);
  cursor: pointer;
  font-size: 11px;
  padding: 4px 6px;
  border-radius: 4px;
}
.btn-link:hover { background: var(--hover); }
.btn-link.danger { color: var(--red); }
.btn-link.danger:hover { background: rgba(220,38,38,0.1); }

.empty-state { text-align: center; padding: 40px; color: var(--text2); }
.empty-state p { margin-bottom: 12px; }

.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; z-index: 1000; }
.modal-content { background: var(--card); border-radius: var(--radius); padding: 24px; width: 440px; }
.modal-content.modal-lg { width: 600px; }
.modal-content h3 { margin: 0 0 16px; }

.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.form-row { display: flex; align-items: center; gap: 8px; }
.form-row.full { grid-column: 1 / -1; }
.form-row label { font-size: 12px; color: var(--text2); min-width: 90px; }
.input { flex: 1; padding: 8px 12px; font-size: 13px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); }
.textarea-mono { font-family: monospace; font-size: 12px; resize: vertical; }

.dialog-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }

.test-result { padding: 12px; border-radius: var(--radius); margin-bottom: 8px; }
.test-result.pass { background: #dcfce7; border: 1px solid #86efac; }
.test-result.fail { background: #fef2f2; border: 1px solid #fca5a5; }
.result-status { font-weight: 600; font-size: 13px; }
.result-msg { margin-left: 12px; font-size: 12px; color: var(--text); }
.result-err { margin-left: 12px; font-size: 12px; color: var(--red); font-family: monospace; }
.testing-indicator { text-align: center; padding: 20px; color: var(--text2); font-size: 14px; }
</style>
