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
const canCreate = computed(
  () =>
    Boolean(props.instanceForm.name.trim())
    && Boolean(props.instanceForm.source_version)
    && (props.instanceForm.execution_mode !== 'paper' || Boolean(props.instanceForm.account_id)),
)

function accountName(accountId: string) {
  return props.accounts.find(account => account.account_id === accountId)?.name || accountId
}
</script>

<template>
  <div class="deployments-card">
    <div class="detail-head">
      <div>
        <h4>{{ t('Deployments') }}</h4>
        <span class="sub">
          {{ t('{running} running / {total} total', { running, total: instances.length }) }}
        </span>
      </div>
      <div class="row-actions">
        <button class="btn btn-xs btn-primary" @click="showForm = !showForm">
          {{ showForm ? t('Cancel') : `+ ${t('New deployment')}` }}
        </button>
      </div>
    </div>

    <div v-if="showForm" class="instance-form">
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

    <div v-if="instances.length" class="instance-list">
      <div
        v-for="inst in instances"
        :key="inst.instance_id"
        class="instance-row"
        :class="{ 'instance-highlight': focusInstance === inst.instance_id }"
      >
        <div class="instance-main">
          <div class="instance-meta">
            <span class="instance-name">{{ inst.name }}</span>
            <span class="badge" :class="inst.status === 'running' ? 'green' : inst.status === 'paused' ? 'amber' : 'gray'">{{ t(inst.status) }}</span>
            <span class="badge gray">v{{ inst.source_version }}</span>
            <span class="badge blue">{{ t(inst.execution_mode) }}</span>
            <span v-if="inst.account_id" class="sub">{{ accountName(inst.account_id) }}</span>
            <span v-else class="badge amber">{{ t('No account') }}</span>
          </div>
          <div class="sub instance-next">
            {{ t('next {when}', { when: inst.next_run_at || '—' }) }}
          </div>
        </div>
        <div class="row-actions inst-actions">
          <button class="btn btn-xs" @click="openTrading(inst)">{{ t('Open in Trading') }}</button>
          <button class="btn btn-xs" @click="backtest(inst)">{{ t('Backtest') }}</button>
        </div>
      </div>
    </div>
    <div v-else-if="!showForm" class="empty-state">
      <p>{{ t('No deployments yet. An instance pins one version to a market and account.') }}</p>
      <button class="btn btn-sm" @click="showForm = true">+ {{ t('New deployment') }}</button>
    </div>
  </div>
</template>

<style scoped>
.deployments-card { padding: 0; min-width: 0; }
.deployments-card h4 { margin: 0; font-size: 13px; }
.instance-list { display: flex; flex-direction: column; gap: 6px; margin-top: 10px; }
.instance-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; }
.instance-row.instance-highlight { border-color: var(--primary); }
.instance-main { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.instance-meta { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.instance-name { font-size: 12px; font-weight: 500; }
.instance-next { font-size: 10px; color: var(--text2); }
.instance-form { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-end; margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border); }
.inst-field { display: flex; flex-direction: column; gap: 3px; font-size: 10px; color: var(--text2); }
.inst-field .param-input, .inst-field .select-sm { min-width: 120px; }
.inst-help { margin-top: 6px; }
.empty-state { padding: 26px 12px; text-align: center; color: var(--text2); font-size: 12px; }
.empty-state p { margin-bottom: 8px; }
</style>
