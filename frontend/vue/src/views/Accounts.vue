<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { t } from '../i18n'
import { brokersApi } from '../services/brokers'
import type { BrokerBody, BrokerOption, BrokerRow } from '../services/brokers'
import { formatApiError } from '../services/client'
import { useToast } from '../stores/toast'

const { addToast } = useToast()

const rows = ref<BrokerRow[]>([])
const brokerOptions = ref<BrokerOption[]>([])
const modes = ref<string[]>(['paper', 'live'])
const markets = ref<string[]>([])
const loading = ref(false)
const loadError = ref('')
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

/** Translate a backend code when a key exists, otherwise show the code. */
function codeLabel(prefix: string, value: string): string {
  const key = `${prefix}.${value}`
  const label = t(key)
  return label === key ? value : label
}

function marketLabel(value: string) {
  return codeLabel('market', value)
}

function modeLabel(value: string) {
  return codeLabel('mode', value)
}

function errorText(error: unknown, fallback: string) {
  const message = formatApiError(error)
  return message && message !== 'Unknown error' ? message : t(fallback)
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const res = (await brokersApi.list()) as any
    rows.value = res.brokers || []
    brokerOptions.value = res.brokers_available || []
    modes.value = res.modes || modes.value
    markets.value = res.markets || markets.value
  } catch (e: any) {
    loadError.value = errorText(e, 'Failed to load broker accounts')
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
    addToast(t('Give the connection a name'), 'error')
    return
  }
  busy.value = true
  try {
    if (editing.value) {
      await brokersApi.update(editing.value, form.value)
      addToast(t('Connection updated'), 'success')
    } else {
      await brokersApi.create(form.value)
      addToast(t('Connection added'), 'success')
    }
    showForm.value = false
    await load()
  } catch (e: any) {
    addToast(errorText(e, 'Could not save the connection'), 'error')
  } finally {
    busy.value = false
  }
}

async function toggle(row: BrokerRow) {
  try {
    await brokersApi.update(row.broker_id, { status: row.status === 'active' ? 'disabled' : 'active' })
    await load()
  } catch (e: any) {
    addToast(errorText(e, 'Could not update the connection'), 'error')
  }
}

async function remove(row: BrokerRow) {
  if (!window.confirm(t('Delete connection "{name}"?', { name: row.name }))) return
  try {
    await brokersApi.remove(row.broker_id)
    addToast(t('Connection deleted'), 'success')
    await load()
  } catch (e: any) {
    addToast(errorText(e, 'Could not delete the connection'), 'error')
  }
}

async function check(row: BrokerRow) {
  try {
    const res = (await brokersApi.check(row.broker_id)) as any
    checks.value = { ...checks.value, [row.broker_id]: { ok: res.ok, detail: res.detail } }
  } catch (e: any) {
    checks.value = {
      ...checks.value,
      [row.broker_id]: { ok: false, detail: errorText(e, 'check failed') },
    }
  }
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>{{ t('Broker connections') }}</h2>
        <span class="sub">{{ t('Broker and exchange connections used by execution · credentials stay in the environment') }}</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-primary btn-sm" @click="startCreate">{{ t('New connection') }}</button>
      </div>
    </div>

    <div v-if="loadError" class="app-error-banner">
      <span>{{ loadError }}</span>
      <button class="btn btn-xs" @click="load">{{ t('Retry') }}</button>
    </div>

    <div class="card notice">
      <strong>{{ t('Secrets are not stored here.') }}</strong>
      {{ t('A connection records the') }} <em>{{ t('name') }}</em> {{ t('of the environment variable that holds its key (for example') }} <code>BROKER_CITIC_KEY</code>{{ t('). The value lives in the process environment or a secrets manager, so the database and git never contain it, and rotating a key needs no redeploy of this page.') }}
    </div>

    <div v-if="showForm" class="card form-card">
      <div class="detail-head">
        <h3>{{ editing ? t('Edit connection') : t('New connection') }}</h3>
        <button class="btn btn-xs" @click="showForm = false">{{ t('Cancel') }}</button>
      </div>

      <div class="form-grid">
        <div class="field">
          <label>{{ t('Name') }}</label>
          <input v-model="form.name" class="param-input" :placeholder="t('CITIC main')" />
        </div>
        <div class="field">
          <label>{{ t('Broker') }}</label>
          <select v-model="form.broker" class="select-sm">
            <option v-for="b in brokerOptions" :key="b.value" :value="b.value">{{ b.label }}</option>
          </select>
        </div>
        <div class="field">
          <label>{{ t('Market') }}</label>
          <select v-model="form.market" class="select-sm">
            <option v-for="m in markets" :key="m" :value="m">{{ marketLabel(m) }}</option>
          </select>
        </div>
        <div class="field">
          <label>{{ t('Mode') }}</label>
          <select v-model="form.mode" class="select-sm">
            <option v-for="m in modes" :key="m" :value="m">{{ modeLabel(m) }}</option>
          </select>
        </div>
        <div class="field">
          <label>{{ t('Credential env var') }}</label>
          <input v-model="form.credential_env" class="param-input mono" placeholder="BROKER_CITIC_KEY" />
        </div>
        <div class="field">
          <label>{{ t('Endpoint (optional)') }}</label>
          <input v-model="form.endpoint" class="param-input mono" placeholder="https://…" />
        </div>
        <div class="field wide">
          <label>{{ t('Note') }}</label>
          <input v-model="form.note" class="param-input" />
        </div>
      </div>

      <div v-if="form.mode === 'live'" class="notice warn">
        {{ t('No live broker adapter is installed. A live connection can be stored for configuration, but it cannot place orders or run a live account.') }}
      </div>
      <div class="sub" style="margin:8px 0 10px">
        {{ t('A live connection must name the environment variable holding its key. The paper broker needs none — its fills happen inside this system.') }}
      </div>
      <button class="btn btn-primary btn-sm" :disabled="busy" @click="save">
        {{ busy ? t('Saving…') : editing ? t('Update') : t('Add connection') }}
      </button>
    </div>

    <div class="card">
      <h3>{{ t('Connections') }}</h3>
      <div v-if="loading" class="placeholder"><p>{{ t('Loading…') }}</p></div>
      <div v-else-if="rows.length" class="conn-list">
        <div v-for="row in rows" :key="row.broker_id" class="conn-row">
          <div class="conn-main">
            <span class="conn-name">{{ row.name }}</span>
            <span class="badge blue">{{ marketLabel(row.market) }}</span>
            <span class="badge gray">{{ modeLabel(row.mode) }}</span>
            <span class="badge" :class="row.status === 'active' ? 'green' : 'gray'">{{ t(row.status) }}</span>
            <span class="conn-broker">{{ row.broker_label }}</span>
            <span v-if="row.credential_env" class="mono conn-credential">{{ row.credential_env }}</span>
            <span class="sub-label" :class="row.credentials_present ? 'ok' : 'muted'">{{ row.credentials_hint }}</span>
          </div>
          <div v-if="row.note" class="conn-note">{{ row.note }}</div>
          <div class="row-actions">
            <button class="btn btn-xs" @click="check(row)">{{ t('Check') }}</button>
            <button class="btn btn-xs" @click="startEdit(row)">{{ t('Edit') }}</button>
            <button class="btn btn-xs" @click="toggle(row)">
              {{ row.status === 'active' ? t('Disable') : t('Enable') }}
            </button>
            <button class="btn btn-xs btn-danger" @click="remove(row)">{{ t('Delete') }}</button>
          </div>
        </div>
      </div>
      <div v-else-if="!loadError" class="empty-state">{{ t('No connections configured.') }}</div>

      <template v-for="(result, id) in checks" :key="id">
        <div class="check-line">
          <span class="badge" :class="result.ok ? 'green' : 'amber'">
            {{ result.ok ? t('ready') : t('not ready') }}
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
.param-input, .select-sm { width: 100%; }
.conn-list { display: flex; flex-direction: column; gap: 8px; }
.conn-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 6px;
}
.conn-main { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; flex: 1; min-width: 0; }
.conn-name { font-weight: 600; font-size: 12px; }
.conn-broker { font-size: 11px; color: var(--text2); }
.conn-credential { font-size: 11px; color: var(--text2); }
.conn-note { flex-basis: 100%; font-size: 11px; color: var(--text2); }
.param-input.mono { font-family: var(--mono); font-size: 11px; }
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
