<script setup lang="ts">
import { t } from '../../i18n'

const props = defineProps<{
  rows: any[]
  total: number
  loading: boolean
  page: number
  pageCount: number
  filters: any
  health?: Record<string, { status?: string }>
  tiers: readonly { value: string; label: string }[]
  sortKey: string
  sortDir: 'asc' | 'desc'
  selected: string | null
  fmtPct: (value: number | null, digits?: number) => string
  fmtNum: (value: number | null, digits?: number) => string
  icClass: (value: number | null) => string
  openDetail: (name: string) => void
  onSearchInput: () => void
  toggleArrayFilter: (key: any, value: string) => void
  toggleSort: (key: any) => void
}>()

const emit = defineEmits<{ 'update:page': [page: number] }>()

function sortMark(key: string) {
  if (props.sortKey !== key) return ''
  return props.sortDir === 'asc' ? '↑' : '↓'
}

function toggleStatus(value: string) {
  props.toggleArrayFilter('status', value)
}

function healthStatus(name: string) {
  const status = props.health?.[name]?.status || ''
  return status === 'healthy' || status === 'warning' || status === 'critical' ? status : ''
}
</script>

<template>
  <div class="factor-browser">
    <input
      v-model="filters.q"
      class="param-input wide"
      :placeholder="t('Search factor, expression, tag or author')"
      @input="onSearchInput"
    />

    <div class="fb-toolbar">
      <button class="fb-sort" :class="{ on: sortKey === 'ic_mean' }" @click="toggleSort('ic_mean')">
        {{ t('IC') }} {{ sortMark('ic_mean') }}
      </button>
      <button class="fb-sort" :class="{ on: sortKey === 'ic_ir' }" @click="toggleSort('ic_ir')">
        {{ t('ICIR') }} {{ sortMark('ic_ir') }}
      </button>
      <button
        class="fb-sort"
        :class="{ on: sortKey === 'ic_positive_ratio' }"
        @click="toggleSort('ic_positive_ratio')"
      >
        {{ t('+IC') }} {{ sortMark('ic_positive_ratio') }}
      </button>
      <span class="fb-total">{{ total }}</span>
    </div>

    <details class="fb-filters">
      <summary>{{ t('Filters') }}</summary>
      <div class="fb-filter-block">
        <span class="fb-label">{{ t('Status') }}</span>
        <button
          class="fb-chip"
          :class="{ on: filters.status.includes('active') }"
          @click="toggleStatus('active')"
        >{{ t('active') }}</button>
        <button
          class="fb-chip"
          :class="{ on: filters.status.includes('inactive') }"
          @click="toggleStatus('inactive')"
        >{{ t('inactive') }}</button>
      </div>
      <div class="fb-filter-block">
        <span class="fb-label">{{ t('Tier') }}</span>
        <button
          v-for="tier in tiers"
          :key="tier.value"
          class="fb-chip"
          :class="{ on: filters.tier.includes(tier.value) }"
          @click="toggleArrayFilter('tier', tier.value)"
        >{{ t(tier.label) }}</button>
      </div>
      <div v-if="filters.author.length" class="fb-filter-block">
        <span class="fb-label">{{ t('Author') }}</span>
        <button
          v-for="author in filters.author"
          :key="author"
          class="fb-chip on"
          @click="toggleArrayFilter('author', author)"
        >{{ author }} ×</button>
      </div>
    </details>

    <div v-if="loading" class="fb-empty">{{ t('Loading…') }}</div>
    <div v-else-if="!rows.length" class="fb-empty">{{ t('No factors match these filters.') }}</div>

    <button
      v-for="row in rows"
      :key="row.factor"
      class="fb-row"
      :class="{ selected: row.factor === selected }"
      @click="openDetail(row.factor)"
    >
      <div class="fb-row-top">
        <span class="fb-name">{{ row.factor }}</span>
        <span
          v-if="healthStatus(row.factor)"
          class="fb-health"
          :class="healthStatus(row.factor)"
          :title="t(healthStatus(row.factor))"
        >{{ t(healthStatus(row.factor)) }}</span>
        <span class="fb-dot" :class="row.status === 'active' ? 'on' : ''"></span>
      </div>
      <div class="fb-expr mono">{{ row.expression || '—' }}</div>
      <div class="fb-stats">
        <span :class="icClass(row.ic_mean)">IC {{ fmtNum(row.ic_mean, 4) }}</span>
        <span>IR {{ fmtNum(row.ic_ir, 2) }}</span>
        <span>+IC {{ fmtPct(row.ic_positive_ratio, 1) }}</span>
        <span class="fb-cat">{{ row.category || '—' }}</span>
      </div>
    </button>

    <div v-if="pageCount > 1" class="fb-pager">
      <button class="btn btn-xs" :disabled="page <= 1" @click="emit('update:page', page - 1)">
        ‹
      </button>
      <span class="sub">{{ page }} / {{ pageCount }}</span>
      <button class="btn btn-xs" :disabled="page >= pageCount" @click="emit('update:page', page + 1)">
        ›
      </button>
    </div>
  </div>
</template>

<style scoped>
.factor-browser { display: flex; flex-direction: column; gap: 6px; }
.fb-toolbar { display: flex; align-items: center; gap: 4px; }
.fb-sort { border: 1px solid var(--border); background: transparent; border-radius: 5px; padding: 2px 6px; font-size: 10px; color: var(--text2); cursor: pointer; }
.fb-sort.on { border-color: var(--primary); color: var(--primary); }
.fb-total { margin-left: auto; font-size: 10px; color: var(--text2); }
.fb-filters { font-size: 10px; color: var(--text2); }
.fb-filters summary { cursor: pointer; }
.fb-filter-block { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; margin-top: 4px; }
.fb-label { font-size: 9px; text-transform: uppercase; letter-spacing: 0.05em; }
.fb-chip { border: 1px solid var(--border); background: transparent; border-radius: 99px; padding: 1px 7px; font-size: 10px; color: var(--text2); cursor: pointer; }
.fb-chip.on { border-color: var(--primary); color: var(--primary); }
.fb-empty { padding: 10px 4px; font-size: 11px; color: var(--text2); }
.fb-row { display: flex; flex-direction: column; gap: 2px; padding: 6px; border: 1px solid transparent; border-radius: 6px; background: transparent; text-align: left; cursor: pointer; color: var(--text); }
.fb-row:hover { background: var(--hover); }
.fb-row.selected { background: var(--hover); border-color: var(--primary); }
.fb-row-top { display: flex; align-items: center; gap: 6px; }
.fb-name { font-size: 11px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
.fb-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--text2); opacity: 0.4; }
.fb-dot.on { background: #10b981; opacity: 1; }
.fb-health {
  flex: none;
  font-size: 8px;
  line-height: 1;
  padding: 2px 5px;
  border: 1px solid currentColor;
  border-radius: 99px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  opacity: 0.85;
}
.fb-health.healthy { color: #059669; }
.fb-health.warning { color: #b45309; }
.fb-health.critical { color: #dc2626; }
.fb-expr { font-size: 10px; color: var(--text2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fb-stats { display: flex; gap: 8px; font-size: 9px; color: var(--text2); flex-wrap: wrap; }
.fb-cat { margin-left: auto; }
.fb-pager { display: flex; align-items: center; justify-content: center; gap: 8px; padding-top: 4px; }
</style>
