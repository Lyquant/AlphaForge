<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from '../../i18n'
import type { StrategyInstance } from '../../services/strategies'
import type { TradeAccount } from '../../services/trading'

const props = defineProps<{
  instanceForm: {
    name: string
    execution_mode: string
    account_id: string
    source_version: number | null
    schedule_time: string
  }
  accounts: TradeAccount[]
  instances: StrategyInstance[]
  versions: any[]
  focusInstance: string
  createInstance: () => void
  backtest: (instance: StrategyInstance) => void
  openTrading: (instance: StrategyInstance) => void
}>()

// Deployments are status-first: the list is the page, the create form is an
// action. It opens by itself only when there is nothing deployed yet.
const showForm = ref(false)
const running = computed(() => props.instances.filter(inst => inst.status === 'running').length)
const paused = computed(() => props.instances.filter(inst => inst.status === 'paused').length)
const stopped = computed(() => props.instances.filter(inst => inst.status === 'stopped').length)
const canCreate = computed(
  () =>
    Boolean(props.instanceForm.name.trim())
    && Boolean(props.instanceForm.source_version)
    && (props.instanceForm.execution_mode !== 'paper' || Boolean(props.instanceForm.account_id)),
)

const nextRun = computed(() => {
  const times = props.instances
    .filter(inst => inst.status === 'running' && inst.next_run_at)
    .map(inst => new Date(inst.next_run_at as string).getTime())
    .filter(value => Number.isFinite(value))
  return times.length ? when(new Date(Math.min(...times)).toISOString()) : null
})

function accountName(accountId?: string) {
  if (!accountId) return ''
  return props.accounts.find(account => account.account_id === accountId)?.name || accountId
}

function when(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value).slice(0, 16).replace('T', ' ')
  return date.toLocaleString(undefined, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function statusTone(status: string) {
  if (status === 'running') return 'green'
  if (status === 'paused') return 'amber'
  return 'gray'
}
</script>

<template>
  <div class="dep-page">
    <div class="dep-stats">
      <div class="dep-stat">
        <span class="dep-k">{{ t('Running') }}</span>
        <span class="dep-v">{{ running }}<span class="dep-sub">/ {{ instances.length }}</span></span>
      </div>
      <div class="dep-stat">
        <span class="dep-k">{{ t('Paused') }}</span>
        <span class="dep-v">{{ paused }}</span>
      </div>
      <div class="dep-stat">
        <span class="dep-k">{{ t('Stopped') }}</span>
        <span class="dep-v">{{ stopped }}</span>
      </div>
      <div class="dep-stat">
        <span class="dep-k">{{ t('Next run') }}</span>
        <span class="dep-v dep-time">{{ nextRun || '—' }}</span>
      </div>
    </div>

    <div class="dep-toolbar">
      <span class="sub">
        {{ t('An instance pins one source version to a market and an account.') }}
      </span>
      <button class="btn btn-xs btn-primary" @click="showForm = !showForm">
        {{ showForm ? t('Cancel') : `+ ${t('New deployment')}` }}
      </button>
    </div>

    <div v-if="showForm" class="dep-form">
      <label class="inst-field">
        <span>{{ t('Name') }}</span>
        <input v-model="instanceForm.name" class="param-input" :placeholder="t('instance name')" />
      </label>
      <label class="inst-field">
        <span>{{ t('Mode') }}</span>
        <select v-model="instanceForm.execution_mode" class="select-sm">
          <option value="paper">{{ t('paper') }}</option>
          <option value="signal">{{ t('signal') }}</option>
        </select>
      </label>
      <label class="inst-field">
        <span>{{ t('Account') }}</span>
        <select v-model="instanceForm.account_id" class="select-sm">
          <option value="">{{ t('No account') }}</option>
          <option v-for="acc in accounts" :key="acc.account_id" :value="acc.account_id">
            {{ acc.name }}
          </option>
        </select>
      </label>
      <label class="inst-field">
        <span>{{ t('Version') }}</span>
        <select v-model.number="instanceForm.source_version" class="select-sm">
          <option :value="null" disabled>{{ t('Select version') }}</option>
          <option v-for="v in versions" :key="v.version" :value="v.version">v{{ v.version }}</option>
        </select>
      </label>
      <label class="inst-field">
        <span>{{ t('Schedule') }}</span>
        <input v-model="instanceForm.schedule_time" class="param-input mono" placeholder="18:30" />
      </label>
      <button class="btn btn-sm" :disabled="!canCreate" @click="createInstance">
        {{ t('Create instance') }}
      </button>
    </div>
    <div v-if="showForm" class="sub inst-help">
      {{ t('Deploy creates an instance from this source version. Start, pause, account binding and planning are managed in Trading → Instances.') }}
    </div>
    <div v-if="showForm && instanceForm.execution_mode === 'paper' && !accounts.length" class="form-warning">
      {{ t('Create an account in the Trading module first.') }}
    </div>

    <div v-if="instances.length" class="dep-grid">
      <article
        v-for="inst in instances"
        :key="inst.instance_id"
        class="dep-card"
        :class="{ 'dep-focus': focusInstance === inst.instance_id }"
      >
        <header class="dep-head">
          <span class="dep-dot" :class="inst.status"></span>
          <span class="dep-name" :title="inst.name">{{ inst.name }}</span>
          <span class="badge" :class="statusTone(inst.status)">{{ t(inst.status) }}</span>
          <span class="badge blue">{{ t(inst.execution_mode) }}</span>
          <span class="badge gray">v{{ inst.source_version }}</span>
        </header>

        <dl class="dep-meta">
          <div>
            <dt>{{ t('Market') }}</dt>
            <dd class="mono">{{ inst.market }} · {{ inst.universe }} · {{ inst.interval }}</dd>
          </div>
          <div>
            <dt>{{ t('Account') }}</dt>
            <dd :class="{ muted: !inst.account_id }">{{ inst.account_id ? accountName(inst.account_id) : t('No account') }}</dd>
          </div>
          <div>
            <dt>{{ t('Next run') }}</dt>
            <dd class="mono">{{ when(inst.next_run_at) }}</dd>
          </div>
          <div>
            <dt>{{ t('Last run') }}</dt>
            <dd class="mono">{{ when(inst.last_run_at) }}</dd>
          </div>
          <div>
            <dt>{{ t('Created') }}</dt>
            <dd class="mono">{{ when(inst.created_at) }}</dd>
          </div>
        </dl>

        <footer class="dep-actions">
          <button class="btn btn-xs" @click="openTrading(inst)">{{ t('Open in Trading') }}</button>
          <button class="btn btn-xs" @click="backtest(inst)">{{ t('Backtest') }}</button>
        </footer>
      </article>
    </div>
    <div v-else-if="!showForm" class="dep-empty">
      <p>{{ t('No deployments yet. An instance pins one version to a market and account.') }}</p>
      <button class="btn btn-sm" @click="showForm = true">+ {{ t('New deployment') }}</button>
    </div>
  </div>
</template>

<style scoped>
.dep-page { display: flex; flex-direction: column; gap: 10px; flex: 1; min-height: 0; min-width: 0; overflow: auto; }
.dep-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 28px;
  padding-bottom: 10px;
  border-bottom: 1px dashed var(--border);
}
.dep-stat { display: flex; flex-direction: column; gap: 1px; }
.dep-k {
  font-size: 9px;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  color: var(--text2);
}
.dep-v { font-size: 16px; font-weight: 600; color: var(--text); }
.dep-sub { margin-left: 3px; font-size: 11px; font-weight: 400; color: var(--text2); }
.dep-time { font-size: 13px; font-weight: 500; }
.dep-toolbar { display: flex; align-items: center; gap: 10px; }
.dep-toolbar .sub { font-size: 10.5px; }
.dep-toolbar .btn { margin-left: auto; }
.dep-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 10px;
  align-content: start;
}
.dep-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border: 1px dashed var(--border);
  border-radius: 8px;
  min-width: 0;
}
.dep-card.dep-focus { border-color: var(--primary); }
.dep-head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
.dep-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--text2); flex: none; }
.dep-dot.running { background: var(--green); }
.dep-dot.paused { background: var(--amber); }
.dep-dot.stopped { background: var(--text2); }
.dep-name {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text);
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dep-meta {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 6px 14px;
  margin: 0;
}
.dep-meta dt { font-size: 9px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text2); }
.dep-meta dd { margin: 1px 0 0; font-size: 11px; overflow-wrap: anywhere; }
.dep-meta dd.muted { color: var(--text2); }
.dep-actions { display: flex; gap: 6px; margin-top: auto; }
.instance-form, .dep-form {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: flex-end;
  padding-top: 8px;
  border-top: 1px dashed var(--border);
}
.inst-field { display: flex; flex-direction: column; gap: 3px; font-size: 10px; color: var(--text2); }
.inst-field .param-input, .inst-field .select-sm { min-width: 120px; }
.inst-help { margin-top: -4px; }
.dep-empty { padding: 26px 12px; text-align: center; color: var(--text2); font-size: 12px; }
.dep-empty p { margin-bottom: 8px; }
</style>
