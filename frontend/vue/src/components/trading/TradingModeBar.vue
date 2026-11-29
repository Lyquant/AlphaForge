<script setup lang="ts">
import { t } from '../../i18n'

defineProps<{
  mode: string
  view: string
  accounts: any[]
  selectedId: string
}>()

const emit = defineEmits<{
  mode: [value: string]
  account: [value: string]
  newAccount: []
}>()

function pickAccount(event: Event) {
  emit('account', (event.target as HTMLSelectElement).value)
}
</script>

<template>
  <div class="trading-modebar">
    <div class="mode-switch">
      <button class="mode-btn" :class="{ active: mode === 'paper' }" @click="emit('mode', 'paper')">
        {{ t('Paper') }}
      </button>
      <button class="mode-btn" :class="{ active: mode === 'live' }" @click="emit('mode', 'live')">
        {{ t('Live') }} <span class="badge gray">{{ t('not installed') }}</span>
      </button>
    </div>
    <select
      v-if="view === 'accounts' && accounts.length"
      class="select-sm"
      :value="selectedId"
      @change="pickAccount"
    >
      <option value="">{{ t('All accounts') }}</option>
      <option v-for="a in accounts" :key="a.account_id" :value="a.account_id">{{ a.name }}</option>
    </select>
    <span class="badge" :class="mode === 'live' ? 'red' : 'amber'">
      {{ mode === 'live' ? t('live · not installed') : t('paper mode only') }}
    </span>
    <button
      v-if="view === 'accounts' && mode === 'paper'"
      class="btn btn-xs btn-primary"
      @click="emit('newAccount')"
    >+ {{ t('New account') }}</button>
  </div>
</template>

<style scoped>
.trading-modebar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  min-width: 0;
}
.mode-switch { display: inline-flex; border: 1px solid var(--border); border-radius: 6px; overflow: hidden; }
.mode-btn { border: none; background: var(--card); color: var(--text2); font-size: 11px; padding: 4px 10px; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; }
.mode-btn.active { background: var(--primary); color: #fff; }
.mode-btn + .mode-btn { border-left: 1px solid var(--border); }
</style>
