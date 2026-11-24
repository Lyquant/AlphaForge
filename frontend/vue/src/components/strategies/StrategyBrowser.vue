<script setup lang="ts">
import { t } from '../../i18n'
import AsyncState from '../AsyncState.vue'
import TablePager from '../TablePager.vue'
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
  markets: { market: string; label: string }[]
}>()

function marketLabel(key: string) {
  return props.markets.find(item => item.market === key)?.label || key
}
function engineLabel(engine: string) {
  if (engine === 'expression') return t('Factor expression')
  if (engine === 'code') return t('Python code')
  if (engine === 'pool') return t('Factor pool')
  return engine || '—'
}

const emit = defineEmits<{
  'update:query': [value: string]
  'update:market': [value: string]
  'update:engine': [value: string]
  search: []
  select: [row: StrategyRow]
  page: [page: number]
  pageSize: [size: number]
}>()
</script>

<template>
  <div class="browse-panel">
    <div class="browse-toolbar">
      <input
        :value="query"
        class="param-input"
        :placeholder="t('Search name, description or expression')"
        @input="emit('update:query', ($event.target as HTMLInputElement).value); emit('search')"
      />
      <select
        :value="market"
        class="select-sm"
        @change="emit('update:market', ($event.target as HTMLSelectElement).value)"
      >
        <option value="">{{ t('All markets') }}</option>
        <option v-for="m in markets" :key="m.market" :value="m.market">{{ t(m.label) }}</option>
      </select>
      <select
        :value="engine"
        class="select-sm"
        @change="emit('update:engine', ($event.target as HTMLSelectElement).value)"
      >
        <option value="">{{ t('All engines') }}</option>
        <option value="expression">{{ t('Expression') }}</option>
        <option value="code">{{ t('Python code') }}</option>
        <option value="pool">{{ t('Factor pool') }}</option>
      </select>
      <span class="sub">{{ t('{n} strategies', { n: total }) }}</span>
    </div>
    <AsyncState :loading="loading" :error="error">
      <div class="table-scroll">
        <table class="af browse-table">
          <thead>
            <tr>
              <th>{{ t('Name') }}</th>
              <th>{{ t('Market') }}</th>
              <th>{{ t('Universe') }}</th>
              <th>{{ t('Engine') }}</th>
              <th>{{ t('Updated') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.strategy_id" class="row-click" @click="emit('select', row)">
              <td>
                <div>{{ row.strategy_name }}</div>
                <div class="sub-label">{{ row.description || row.expression }}</div>
              </td>
              <td class="mono">{{ marketLabel(row.market) }}</td>
              <td class="mono">{{ row.universe }}</td>
              <td><span class="badge gray">{{ engineLabel(row.engine) }}</span></td>
              <td class="mono">{{ String(row.updated_at || '').slice(0, 10) }}</td>
            </tr>
            <tr v-if="!rows.length">
              <td colspan="5" class="empty">{{ t('No strategies match these filters.') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </AsyncState>
    <TablePager
      :total="total"
      :page="page"
      :page-size="pageSize"
      @update:page="emit('page', $event)"
      @update:page-size="emit('pageSize', $event)"
    />
  </div>
</template>

<style scoped>
.browse-panel { padding: 2px; }
.browse-toolbar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.browse-toolbar .param-input { max-width: 320px; }
.browse-table .row-click { cursor: pointer; }
.browse-table tr.row-click:hover { background: var(--hover); }
</style>
