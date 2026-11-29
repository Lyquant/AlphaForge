<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from '../../i18n'
import type { TradeAccount } from '../../services/trading'

const props = defineProps<{
  accounts: TradeAccount[]
  instances: any[]
  selectedAccount: string
  selectedInstance: string
  mode: 'paper' | 'live'
}>()

const emit = defineEmits<{
  account: [id: string]
  instance: [instance: any]
}>()

const query = ref('')

function matches(text: string) {
  const needle = query.value.trim().toLowerCase()
  return !needle || text.toLowerCase().includes(needle)
}

const accounts = computed(() =>
  props.accounts.filter(account => matches(`${account.name} ${account.account_id} ${account.strategy_id}`)),
)
const instances = computed(() =>
  props.instances.filter(instance => matches(`${instance.name} ${instance.instance_id} ${instance.source_id}`)),
)

function accountName(id: string) {
  return props.accounts.find(account => account.account_id === id)?.name || id || '—'
}

function money(value: number | undefined | null) {
  return value === undefined || value === null ? '—' : Math.round(value).toLocaleString()
}
</script>

<template>
  <div class="trading-browser">
    <input
      v-model="query"
      class="param-input wide"
      :placeholder="t('Search accounts and instances')"
    />
    <div class="tb-mode">{{ mode === 'live' ? t('Live (locked)') : t('Paper') }}</div>

    <div class="tb-title">{{ t('Accounts') }} <span>{{ accounts.length }}</span></div>
    <button
      v-for="account in accounts"
      :key="account.account_id"
      class="tb-row"
      :class="{ selected: account.account_id === selectedAccount }"
      @click="emit('account', account.account_id)"
    >
      <div class="tb-top">
        <span class="tb-name">{{ account.name }}</span>
        <span class="tb-badge" :class="account.status">{{ t(account.status) }}</span>
      </div>
      <div class="tb-meta">
        {{ t('Cash') }} {{ money(account.cash) }} · {{ account.account_id }}
      </div>
    </button>
    <div v-if="!accounts.length" class="tb-empty">{{ t('No accounts in this mode.') }}</div>

    <div class="tb-title" style="margin-top: 8px">{{ t('Instances') }} <span>{{ instances.length }}</span></div>
    <button
      v-for="instance in instances"
      :key="instance.instance_id"
      class="tb-row"
      :class="{ selected: instance.instance_id === selectedInstance }"
      @click="emit('instance', instance)"
    >
      <div class="tb-top">
        <span class="tb-name">{{ instance.name }}</span>
        <span class="tb-badge" :class="instance.status">{{ t(instance.status) }}</span>
      </div>
      <div class="tb-meta">
        {{ accountName(instance.account_id) }} · {{ instance.market }} · {{ instance.universe }}
      </div>
    </button>
    <div v-if="!instances.length" class="tb-empty">{{ t('No instances in this mode.') }}</div>
  </div>
</template>

<style scoped>
.trading-browser { display: flex; flex-direction: column; gap: 5px; }
.tb-mode { font-size: 10px; color: var(--text2); }
.tb-title { display: flex; justify-content: space-between; font-size: 10px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text2); margin-top: 4px; }
.tb-row { display: flex; flex-direction: column; gap: 2px; padding: 6px; border: 1px solid transparent; border-radius: 6px; background: transparent; text-align: left; cursor: pointer; color: var(--text); }
.tb-row:hover { background: var(--hover); }
.tb-row.selected { background: var(--hover); border-color: var(--primary); }
.tb-top { display: flex; align-items: center; gap: 6px; }
.tb-name { font-size: 11px; font-weight: 600; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tb-badge { font-size: 9px; border: 1px solid var(--border); border-radius: 99px; padding: 0 5px; color: var(--text2); }
.tb-badge.active, .tb-badge.running { color: #166534; border-color: #86efac; }
.tb-badge.paused { color: #92400e; border-color: #fcd34d; }
.tb-meta { font-size: 9px; color: var(--text2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tb-empty { padding: 6px 4px; font-size: 10px; color: var(--text2); }
</style>
