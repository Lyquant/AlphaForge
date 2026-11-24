<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from '../../i18n'
import type { TradeAccount } from '../../services/trading'

const props = defineProps<{
  instances: any[]
  accounts: TradeAccount[]
  strategies: any[]
  mode: 'paper' | 'live'
  busy: boolean
  openInstance: (inst: any) => void
  openAccount: (id: string) => void
  planInstance: (id: string) => void
  setInstanceStatus: (id: string, action: 'start' | 'pause' | 'stop') => void
  refresh: () => void
}>()

const q = ref('')
const status = ref('')
const account = ref('')

const rows = computed(() => {
  const needle = q.value.trim().toLowerCase()
  return props.instances.filter((inst) => {
    if (status.value && inst.status !== status.value) return false
    if (account.value && inst.account_id !== account.value) return false
    if (!needle) return true
    return `${inst.name} ${inst.source_id} ${inst.instance_id}`.toLowerCase().includes(needle)
  })
})

function accountName(id: string) {
  return props.accounts.find(a => a.account_id === id)?.name || id || '—'
}

function strategyName(id: string) {
  return props.strategies.find(s => s.strategy_id === id)?.strategy_name || id || '—'
}

function when(value: string | null | undefined) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

const statusClass = (value: string) =>
  value === 'running' ? 'green' : value === 'paused' ? 'amber' : 'gray'
</script>

<template>
  <div class="instances-page">
    <div class="filters">
      <input v-model="q" class="param-input" :placeholder="t('Search instances')" />
      <select v-model="status" class="select-sm">
        <option value="">{{ t('All statuses') }}</option>
        <option value="running">{{ t('running') }}</option>
        <option value="paused">{{ t('paused') }}</option>
        <option value="stopped">{{ t('stopped') }}</option>
      </select>
      <select v-model="account" class="select-sm">
        <option value="">{{ t('All accounts') }}</option>
        <option v-for="a in accounts" :key="a.account_id" :value="a.account_id">{{ a.name }}</option>
      </select>
      <button class="btn btn-sm" :disabled="busy" @click="props.refresh">{{ t('Refresh') }}</button>
      <span class="sub">{{ t('{n} instances', { n: rows.length }) }}</span>
    </div>

    <div class="card">
      <div class="table-scroll">
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Instance') }}</th>
              <th>{{ t('Strategy') }}</th>
              <th>{{ t('Account') }}</th>
              <th>{{ t('Mode') }}</th>
              <th>{{ t('Status') }}</th>
              <th>{{ t('Last run') }}</th>
              <th>{{ t('Next run') }}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="inst in rows" :key="inst.instance_id">
              <td>
                <button class="link-btn mono" @click="props.openInstance(inst)">{{ inst.name }}</button>
                <div class="sub mono">{{ inst.instance_id }} · v{{ inst.source_version }}</div>
              </td>
              <td>{{ strategyName(inst.source_id) }}</td>
              <td>
                <button v-if="inst.account_id && props.accounts.some(a => a.account_id === inst.account_id)" class="link-btn" @click="props.openAccount(inst.account_id)">{{ accountName(inst.account_id) }}</button>
                <span v-else class="badge amber">{{ inst.account_id ? t('Account deleted') : t('Unassigned') }}</span>
              </td>
              <td><span class="badge gray">{{ t(inst.execution_mode) }}</span></td>
              <td><span class="badge" :class="statusClass(inst.status)">{{ t(inst.status) }}</span></td>
              <td class="mono">{{ when(inst.last_run_at) }}</td>
              <td class="mono">{{ when(inst.next_run_at) }}</td>
              <td class="row-actions">
                <template v-if="props.mode === 'paper'">
                <button v-if="inst.status !== 'running'" class="btn btn-xs" @click="props.setInstanceStatus(inst.instance_id, 'start')">{{ t('Start') }}</button>
                <button v-if="inst.status === 'running'" class="btn btn-xs" @click="props.setInstanceStatus(inst.instance_id, 'pause')">{{ t('Pause') }}</button>
                <button v-if="inst.status !== 'stopped'" class="btn btn-xs" @click="props.setInstanceStatus(inst.instance_id, 'stop')">{{ t('Stop') }}</button>
                <button v-if="inst.status === 'running' && inst.account_id && props.accounts.some(a => a.account_id === inst.account_id)" class="btn btn-xs" @click="props.planInstance(inst.instance_id)">{{ t('Plan now') }}</button>
                </template>
                <span v-else class="sub">{{ t('Live not available') }}</span>
              </td>
            </tr>
            <tr v-if="!rows.length"><td colspan="8" class="empty">{{ t('No strategy instances yet.') }}</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.instances-page { display: flex; flex-direction: column; gap: 10px; }
.filters { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.filters .param-input { max-width: 220px; }
.link-btn { border: none; background: transparent; color: var(--primary); cursor: pointer; padding: 0; font-size: 12px; }
</style>
