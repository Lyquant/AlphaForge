<script setup lang="ts">
import { computed } from 'vue'
import { t } from '../../i18n'
import type { StrategyRow } from '../../services/strategies'

const props = defineProps<{
  rows: StrategyRow[]
  total: number
  page: number
  pageSize: number
  loading: boolean
  error: string
  query: string
  market: string
  engine: string
  /** Optional source filter; omitted when the caller does not need it. */
  origin?: string
  markets: { market: string; label: string }[]
  selectedId: string
}>()

const emit = defineEmits<{
  'update:query': [value: string]
  'update:market': [value: string]
  'update:engine': [value: string]
  'update:origin': [value: string]
  search: []
  select: [row: StrategyRow]
  page: [page: number]
  pageSize: [size: number]
}>()

const pageCount = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))

function marketLabel(key: string) {
  return props.markets.find(item => item.market === key)?.label || key
}

function engineLabel(engine: string) {
  if (engine === 'expression') return t('Factor expression')
  if (engine === 'code') return t('Python code')
  if (engine === 'pool') return t('Factor pool')
  return engine || '—'
}

function updated(row: StrategyRow) {
  return String((row as any).updated_at || '').slice(0, 10)
}
</script>

<template>
  <div class="strategy-browser">
    <input
      :value="query"
      class="param-input wide"
      :placeholder="t('Search strategies')"
      @input="emit('update:query', ($event.target as HTMLInputElement).value); emit('search')"
    />
    <div class="sb-filters">
      <select
        class="select-sm"
        :value="market"
        @change="emit('update:market', ($event.target as HTMLSelectElement).value)"
      >
        <option value="">{{ t('All markets') }}</option>
        <option v-for="item in markets" :key="item.market" :value="item.market">
          {{ t(item.label) }}
        </option>
      </select>
      <select
        class="select-sm"
        :value="engine"
        @change="emit('update:engine', ($event.target as HTMLSelectElement).value)"
      >
        <option value="">{{ t('All engines') }}</option>
        <option value="expression">{{ t('Factor expression') }}</option>
        <option value="code">{{ t('Python code') }}</option>
        <option value="pool">{{ t('Factor pool') }}</option>
      </select>
      <select
        v-if="origin !== undefined"
        class="select-sm"
        :value="origin"
        @change="emit('update:origin', ($event.target as HTMLSelectElement).value)"
      >
        <option value="">{{ t('All sources') }}</option>
        <option value="agent">{{ t('Agent') }}</option>
        <option value="ui">{{ t('Me') }}</option>
      </select>
      <span class="sb-total">{{ total }}</span>
    </div>

    <div v-if="error" class="form-error">{{ error }}</div>
    <div v-else-if="loading" class="sb-empty">{{ t('Loading…') }}</div>
    <div v-else-if="!rows.length" class="sb-empty">{{ t('No strategies match these filters.') }}</div>

    <button
      v-for="row in rows"
      :key="row.strategy_id"
      class="sb-row"
      :class="{ selected: row.strategy_id === selectedId }"
      @click="emit('select', row)"
    >
      <div class="sb-top">
        <span class="sb-name">{{ row.strategy_name || row.strategy_id }}</span>
        <span v-if="row.origin === 'agent'" class="sb-origin" :title="t('Agent')">AI</span>
        <span class="sb-engine">{{ engineLabel(row.engine) }}</span>
      </div>
      <div class="sb-meta">
        {{ marketLabel(row.market) }} · {{ row.universe }} · {{ row.interval }}
        <span v-if="updated(row)" class="sb-date">{{ updated(row) }}</span>
      </div>
    </button>

    <div v-if="pageCount > 1" class="sb-pager">
      <button class="btn btn-xs" :disabled="page <= 1" @click="emit('page', page - 1)">‹</button>
      <span class="sub">{{ page }} / {{ pageCount }}</span>
      <button class="btn btn-xs" :disabled="page >= pageCount" @click="emit('page', page + 1)">›</button>
    </div>
  </div>
</template>

<style scoped>
.strategy-browser { display: flex; flex-direction: column; gap: 6px; }
.sb-filters { display: flex; gap: 4px; align-items: center; }
.sb-filters .select-sm { max-width: 110px; }
.sb-total { margin-left: auto; font-size: 10px; color: var(--text2); }
.sb-empty { padding: 10px 4px; font-size: 11px; color: var(--text2); }
.sb-row { display: flex; flex-direction: column; gap: 2px; padding: 6px; border: 1px solid transparent; border-radius: 6px; background: transparent; text-align: left; cursor: pointer; color: var(--text); }
.sb-row:hover { background: var(--hover); }
.sb-row.selected { background: var(--hover); border-color: var(--primary); }
.sb-top { display: flex; align-items: center; gap: 6px; }
.sb-name { font-size: 11px; font-weight: 600; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sb-engine { font-size: 9px; color: var(--text2); border: 1px solid var(--border); border-radius: 99px; padding: 0 5px; white-space: nowrap; }
.sb-origin { font-size: 9px; font-weight: 600; color: var(--primary); border: 1px solid color-mix(in srgb, var(--primary) 45%, transparent); border-radius: 4px; padding: 0 4px; white-space: nowrap; }
.sb-meta { font-size: 9px; color: var(--text2); display: flex; gap: 6px; }
.sb-date { margin-left: auto; }
.sb-pager { display: flex; align-items: center; justify-content: center; gap: 8px; padding-top: 4px; }
</style>
