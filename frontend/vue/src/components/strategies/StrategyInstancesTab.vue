<script setup lang="ts">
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
</script>

<template>
            <div class="form-title">{{ t('Deployments') }}</div>
            <div class="instance-form">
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
              <button
                class="btn btn-sm"
                :disabled="!instanceForm.name.trim() || !instanceForm.source_version || (instanceForm.execution_mode === 'paper' && !instanceForm.account_id)"
                @click="createInstance"
              >{{ t('Create instance') }}</button>
            </div>
            <div class="sub inst-help">
              {{ t('Deploy creates an instance from this source version. Start, pause, account binding and planning are managed in Trading → Instances.') }}
            </div>
            <div v-if="instanceForm.execution_mode === 'paper' && !accounts.length" class="form-warning">
              {{ t('Create an account in the Trading module first.') }}
            </div>
            <div v-if="instances.length" class="instance-list">
              <div
                v-for="inst in instances"
                :key="inst.instance_id"
                class="instance-row"
                :class="{ 'instance-highlight': focusInstance === inst.instance_id }"
              >
                <div class="instance-meta">
                  <span class="instance-name">{{ inst.name }}</span>
                  <span class="badge gray">v{{ inst.source_version }}</span>
                  <span class="badge blue">{{ t(inst.execution_mode) }}</span>
                  <span class="badge" :class="inst.status === 'running' ? 'green' : inst.status === 'paused' ? 'amber' : 'gray'">{{ t(inst.status) }}</span>
                  <span v-if="inst.account_id" class="sub">{{ accounts.find(a => a.account_id === inst.account_id)?.name || inst.account_id }}</span>
                  <span v-else class="badge amber">{{ t('No account') }}</span>
                  <span class="instance-next mono">{{ t('next {when}', { when: inst.next_run_at || '—' }) }}</span>
                </div>
                <div class="row-actions inst-actions">
                  <button class="btn btn-xs" @click="openTrading(inst)">{{ t('Open in Trading') }}</button>
                  <button class="btn btn-xs" @click="backtest(inst)">{{ t('Backtest') }}</button>
                </div>
              </div>
            </div>
            <div v-else class="empty-state">{{ t('No instances yet.') }}</div>
          
</template>

<style scoped>
.instance-list { display: flex; flex-direction: column; gap: 6px; }
.instance-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; }
.instance-row.instance-highlight { border-color: var(--primary); }
.instance-meta { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.instance-name { font-size: 12px; font-weight: 500; }
.instance-next { font-size: 10px; color: var(--text2); }
.instance-form { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-end; margin-bottom: 6px; }
.inst-field { display: flex; flex-direction: column; gap: 3px; font-size: 10px; color: var(--text2); }
.inst-field .param-input, .inst-field .select-sm { min-width: 120px; }
.inst-help { margin-bottom: 8px; }
</style>
