<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { brokersApi } from '../services/brokers'
import type { BrokerBody, BrokerOption, BrokerRow } from '../services/brokers'
import { useToast } from '../stores/toast'

const { addToast } = useToast()

const rows = ref<BrokerRow[]>([])
const brokerOptions = ref<BrokerOption[]>([])
const modes = ref<string[]>(['paper', 'live'])
const markets = ref<string[]>(['cn_a', 'hk', 'us'])
const loading = ref(false)
const busy = ref(false)
const showForm = ref(false)
const editing = ref<string | null>(null)
const checks = ref<Record<string, { ok: boolean; detail: string }>>({})

const form = ref<BrokerBody>(blank())

function blank(): BrokerBody {
  return {
    name: '',
    broker: 'paper',
    market: 'cn_a',
    mode: 'paper',
    credential_env: '',
    endpoint: '',
    note: '',
  }
}

async function load() {
  loading.value = true
  try {
    const res = (await brokersApi.list()) as any
    rows.value = res.brokers || []
    brokerOptions.value = res.brokers_available || []
    modes.value = res.modes || modes.value
    markets.value = res.markets || markets.value
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Failed to load broker accounts', 'error')
  } finally {
    loading.value = false
  }
}

function startCreate() {
  editing.value = null
  form.value = blank()
  showForm.value = true
}

function startEdit(row: BrokerRow) {
  editing.value = row.broker_id
  form.value = {
    name: row.name,
    broker: row.broker,
    market: row.market,
    mode: row.mode,
    credential_env: row.credential_env,
    endpoint: row.endpoint,
    note: row.note,
  }
  showForm.value = true
}

async function save() {
  if (!form.value.name.trim()) {
    addToast('Give the connection a name', 'error')
    return
  }
  busy.value = true
  try {
    if (editing.value) {
      await brokersApi.update(editing.value, form.value)
      addToast('Connection updated', 'success')
    } else {
      await brokersApi.create(form.value)
      addToast('Connection added', 'success')
    }
    showForm.value = false
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not save the connection', 'error')
  } finally {
    busy.value = false
  }
}

async function toggle(row: BrokerRow) {
  try {
    await brokersApi.update(row.broker_id, { status: row.status === 'active' ? 'disabled' : 'active' })
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not update the connection', 'error')
  }
}

async function remove(row: BrokerRow) {
  if (!window.confirm(`Delete connection "${row.name}"?`)) return
  try {
    await brokersApi.remove(row.broker_id)
    addToast('Connection deleted', 'success')
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not delete the connection', 'error')
  }
}

async function check(row: BrokerRow) {
  try {
    const res = (await brokersApi.check(row.broker_id)) as any
    checks.value = { ...checks.value, [row.broker_id]: { ok: res.ok, detail: res.detail } }
  } catch (e: any) {
    checks.value = {
      ...checks.value,
      [row.broker_id]: { ok: false, detail: e?.response?.data?.detail || 'check failed' },
    }
  }
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Accounts</h2>
        <span class="sub">Broker and exchange connections used by execution · credentials stay in the environment</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-primary btn-sm" @click="startCreate">New connection</button>
      </div>
    </div>

    <div class="card notice">
      <strong>Secrets are not stored here.</strong>
      A connection records the <em>name</em> of the environment variable that holds its key
      (for example <code>BROKER_CITIC_KEY</code>). The value lives in the process environment or a
      secrets manager, so the database and git never contain it, and rotating a key needs no
      redeploy of this page.
    </div>

    <div v-if="showForm" class="card form-card">
      <div class="detail-head">
        <h3>{{ editing ? 'Edit connection' : 'New connection' }}</h3>
        <button class="btn btn-xs" @click="showForm = false">Cancel</button>
      </div>

      <div class="form-grid">
        <div class="field">
          <label>Name</label>
          <input v-model="form.name" class="param-input" placeholder="CITIC main" />
        </div>
        <div class="field">
          <label>Broker</label>
          <select v-model="form.broker" class="select-sm">
            <option v-for="b in brokerOptions" :key="b.value" :value="b.value">{{ b.label }}</option>
          </select>
        </div>
        <div class="field">
          <label>Market</label>
          <select v-model="form.market" class="select-sm">
            <option v-for="m in markets" :key="m" :value="m">{{ m }}</option>
          </select>
        </div>
        <div class="field">
          <label>Mode</label>
          <select v-model="form.mode" class="select-sm">
            <option v-for="m in modes" :key="m" :value="m">{{ m }}</option>
          </select>
        </div>
        <div class="field">
          <label>Credential env var</label>
          <input v-model="form.credential_env" class="param-input mono" placeholder="BROKER_CITIC_KEY" />
        </div>
        <div class="field">
          <label>Endpoint (optional)</label>
          <input v-model="form.endpoint" class="param-input mono" placeholder="https://…" />
        </div>
        <div class="field wide">
          <label>Note</label>
          <input v-model="form.note" class="param-input" />
        </div>
      </div>

      <div class="sub" style="margin:8px 0 10px">
        A live connection must name the environment variable holding its key. The paper broker needs
        none — its fills happen inside this system.
      </div>
      <button class="btn btn-primary btn-sm" :disabled="busy" @click="save">
        {{ busy ? 'Saving…' : editing ? 'Update' : 'Add connection' }}
      </button>
    </div>

    <div class="card">
      <h3>Connections</h3>
      <div v-if="loading" class="placeholder"><p>Loading…</p></div>
      <table v-else class="af">
        <thead>
          <tr>
            <th>Name</th><th>Broker</th><th>Market</th><th>Mode</th>
            <th>Credential</th><th>Status</th><th>Note</th><th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.broker_id">
            <td>{{ row.name }}</td>
            <td>{{ row.broker_label }}</td>
            <td><span class="badge blue">{{ row.market }}</span></td>
            <td><span class="badge" :class="row.mode === 'live' ? 'amber' : 'gray'">{{ row.mode }}</span></td>
            <td>
              <span class="mono">{{ row.credential_env || '—' }}</span>
              <div class="sub-label" :class="row.credentials_present ? 'ok' : 'muted'">
                {{ row.credentials_hint }}
              </div>
            </td>
            <td><span class="badge" :class="row.status === 'active' ? 'green' : 'gray'">{{ row.status }}</span></td>
            <td class="muted">{{ row.note || '—' }}</td>
            <td class="row-actions">
              <button class="btn btn-xs" @click="check(row)">Check</button>
              <button class="btn btn-xs" @click="startEdit(row)">Edit</button>
              <button class="btn btn-xs" @click="toggle(row)">
                {{ row.status === 'active' ? 'Disable' : 'Enable' }}
              </button>
              <button class="btn btn-xs btn-danger" @click="remove(row)">Delete</button>
            </td>
          </tr>
          <tr v-if="!rows.length">
            <td colspan="8" class="empty">No connections configured.</td>
          </tr>
        </tbody>
      </table>

      <template v-for="(result, id) in checks" :key="id">
        <div class="check-line">
          <span class="badge" :class="result.ok ? 'green' : 'amber'">
            {{ result.ok ? 'ready' : 'not ready' }}
          </span>
          <span class="mono">{{ rows.find(r => r.broker_id === id)?.name }}</span>
          <span class="sub">{{ result.detail }}</span>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.notice {
  padding: 12px 14px;
  margin-bottom: 12px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--text2);
  border-left: 3px solid var(--amber);
}
.notice strong { color: var(--text); }
.notice code {
  font-family: var(--mono);
  font-size: 11px;
  background: var(--bg);
  padding: 1px 5px;
  border-radius: 4px;
}
.form-card { padding: 14px; margin-bottom: 12px; }
.form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 10px;
}
.field label { display: block; font-size: 10px; color: var(--text2); margin-bottom: 2px; }
.field.wide { grid-column: 1 / -1; }
.param-input, .select-sm {
  width: 100%;
  padding: 4px 6px;
  border: 1px solid var(--border);
  border-radius: 5px;
  font-size: 12px;
  color: var(--text);
  outline: none;
  background: var(--card);
}
.param-input:focus { border-color: var(--primary); }
.param-input.mono { font-family: var(--mono); font-size: 11px; }
.row-actions { display: flex; gap: 4px; }
.sub-label { font-size: 10px; }
.sub-label.ok { color: var(--green); }
.sub-label.muted { color: var(--text2); opacity: 0.8; }
.muted { color: var(--text2); }
.check-line {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 0;
  border-top: 1px solid var(--border);
  font-size: 12px;
}
</style>
