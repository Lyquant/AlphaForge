<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { strategiesApi } from '../services/strategies'

const router = useRouter()

interface StrategyInfo {
  name: string
  filename: string
  description: string
  size: number
  modified: number
}

const strategies = ref<StrategyInfo[]>([])
const loading = ref(false)
const searchQuery = ref('')
const showEditor = ref(false)
const editorName = ref('')
const editorContent = ref('')

onMounted(async () => {
  loading.value = true
  try {
    const resp = await strategiesApi.list()
    strategies.value = (resp as any).strategies || []
  } catch (e) {
    console.error('Failed to load strategies:', e)
  } finally {
    loading.value = false
  }
})

const filteredStrategies = computed(() => {
  let result = [...strategies.value]
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    result = result.filter(s =>
      s.name.toLowerCase().includes(q) ||
      s.description.toLowerCase().includes(q)
    )
  }
  return result
})

const stats = computed(() => ({
  total: strategies.value.length,
  totalSize: (strategies.value.reduce((sum, s) => sum + s.size, 0) / 1024).toFixed(1) + ' KB',
}))

function openStrategy(name: string) {
  router.push(`/strategy/${name}`)
}

function newStrategy() {
  editorName.value = ''
  editorContent.value = '"""Strategy description"""\n\ndef run(factor_data, config, context):\n    """Implement your strategy logic here."""\n    return {\n        "description": "",\n        "signals": [],\n        "metrics": {},\n    }\n'
  showEditor.value = true
}

async function saveStrategy() {
  if (!editorName.value) return
  try {
    await strategiesApi.create({ name: editorName.value, content: editorContent.value })
    showEditor.value = false
    const resp = await strategiesApi.list()
    strategies.value = (resp as any).strategies || []
  } catch (e) {
    console.error('Failed to save strategy:', e)
  }
}

async function deleteStrategy(name: string) {
  if (!confirm(`Delete strategy "${name}"?`)) return
  try {
    await strategiesApi.delete(name)
    const resp = await strategiesApi.list()
    strategies.value = (resp as any).strategies || []
  } catch (e) {
    console.error('Failed to delete strategy:', e)
  }
}

function formatModified(ts: number): string {
  return new Date(ts * 1000).toLocaleDateString()
}
</script>

<template>
  <div>
    <div class="page-header">
      <h2>ML Strategies</h2>
      <button class="btn btn-primary btn-sm" @click="newStrategy">+ New Strategy</button>
    </div>

    <div class="stats-row">
      <div class="stat-card stat-blue"><span class="stat-label">Total</span><span class="stat-value">{{ stats.total }}</span></div>
      <div class="stat-card stat-green"><span class="stat-label">Total Size</span><span class="stat-value">{{ stats.totalSize }}</span></div>
    </div>

    <div class="toolbar">
      <input v-model="searchQuery" type="text" class="search-input" placeholder="Search strategies..." />
    </div>

    <div v-if="loading" class="loading">Loading strategies...</div>

    <div class="card table-card" v-else>
      <table class="af strategy-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Description</th>
            <th>Size</th>
            <th>Modified</th>
            <th style="width:120px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in filteredStrategies" :key="s.name">
            <td class="name-cell"><span class="strategy-name">{{ s.name }}</span></td>
            <td class="desc-cell">{{ s.description || '—' }}</td>
            <td>{{ (s.size / 1024).toFixed(1) }} KB</td>
            <td>{{ formatModified(s.modified) }}</td>
            <td class="actions-cell">
              <button class="btn btn-xs" @click="openStrategy(s.name)">Edit</button>
              <button class="btn btn-primary btn-xs" @click="openStrategy(s.name)">Run</button>
              <button class="btn btn-xs btn-gray" @click="deleteStrategy(s.name)">Delete</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="showEditor" class="modal-overlay" @click.self="showEditor = false">
      <div class="modal-content modal-wide">
        <h3>New ML Strategy</h3>
        <div class="form-row"><label>Name</label><input v-model="editorName" class="input" placeholder="strategy_name" /></div>
        <div class="form-row form-col"><label>Code</label><textarea v-model="editorContent" class="code-input" rows="12"></textarea></div>
        <div class="dialog-actions">
          <button class="btn btn-sm" @click="showEditor = false">Cancel</button>
          <button class="btn btn-primary btn-sm" @click="saveStrategy">Save</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stats-row { display: flex; gap: 12px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 18px; display: flex; flex-direction: column; gap: 4px; }
.stat-label { font-size: 11px; color: var(--text2); }
.stat-value { font-size: 22px; font-weight: 700; }
.stat-blue .stat-value { color: var(--primary); }
.stat-green .stat-value { color: var(--green); }

.toolbar { margin-bottom: 12px; }
.search-input {
  width: 240px; padding: 6px 12px; font-size: 12px;
  border: 1px solid var(--border); border-radius: 6px; background: var(--card);
}
.search-input:focus { outline: none; border-color: var(--primary); }

.table-card { overflow-x: auto; }
.strategy-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.strategy-table th {
  text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600;
  font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border);
  position: sticky; top: 0; background: var(--card); z-index: 1;
}
.strategy-table td { padding: 6px 8px; }
tr:hover td { background: var(--hover); }

.name-cell { font-family: var(--mono); }
.strategy-name { color: var(--primary); font-weight: 500; cursor: pointer; }
.desc-cell { max-width: 300px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.actions-cell { white-space: nowrap; }

.modal-overlay {
  position: fixed; inset: 0; background: rgba(0,0,0,0.4);
  display: flex; align-items: center; justify-content: center; z-index: 1000;
}
.modal-content {
  background: var(--card); border-radius: var(--radius); padding: 24px;
  width: 420px; max-height: 80vh; overflow-y: auto; box-shadow: var(--shadow);
}
.modal-wide { width: 600px; }
.modal-content h3 { margin: 0 0 16px; font-size: 16px; }
.dialog-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
.form-row { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }
.form-row.form-col { flex-direction: column; align-items: stretch; }
.form-row label { font-size: 13px; color: var(--text2); min-width: 60px; }
.input { flex: 1; padding: 6px 10px; font-size: 13px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); font-family: var(--mono); }
.code-input { flex: 1; padding: 10px; font-size: 12px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; color: var(--text); font-family: var(--mono); resize: vertical; }
</style>
