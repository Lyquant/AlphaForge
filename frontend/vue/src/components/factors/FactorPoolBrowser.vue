<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from '../../i18n'
import type { FactorPool } from '../../services/factorPools'

const props = defineProps<{
  pools: FactorPool[]
  loading: boolean
  error: string
  selectedId: string
}>()

const emit = defineEmits<{
  select: [pool: FactorPool]
  create: []
  retry: []
}>()

const query = ref('')

const filtered = computed(() => {
  const needle = query.value.trim().toLowerCase()
  if (!needle) return props.pools
  return props.pools.filter(pool =>
    [pool.name, pool.description, pool.market, pool.universe, pool.interval]
      .join(' ')
      .toLowerCase()
      .includes(needle),
  )
})

function members(pool: FactorPool) {
  return pool.enabled_count ?? pool.member_count ?? 0
}

function num(value?: number | null, digits = 4) {
  return value == null || Number.isNaN(value) ? '—' : Number(value).toFixed(digits)
}

function pct(value?: number | null) {
  return value == null || Number.isNaN(value) ? '—' : `${(Number(value) * 100).toFixed(1)}%`
}
</script>

<template>
  <div class="fpb">
    <div class="fpb-top">
      <input v-model="query" class="param-input wide" :placeholder="t('Search factor pools')" />
      <button class="btn btn-xs btn-primary" @click="emit('create')">+ {{ t('New pool') }}</button>
    </div>

    <div v-if="error" class="fpb-error">
      <span>{{ error }}</span>
      <button class="btn btn-xs" @click="emit('retry')">{{ t('Retry') }}</button>
    </div>
    <div v-else-if="loading" class="fpb-empty sub">{{ t('Loading…') }}</div>
    <div v-else-if="!filtered.length" class="fpb-empty sub">{{ t('No factor pools yet.') }}</div>

    <button
      v-for="pool in filtered"
      :key="pool.pool_id"
      class="fpb-row"
      :class="{ selected: pool.pool_id === selectedId }"
      @click="emit('select', pool)"
    >
      <div class="fpb-row-top">
        <span class="fpb-name">{{ pool.name }}</span>
        <span class="fpb-ver">v{{ pool.current_version }}</span>
      </div>
      <div class="fpb-scope mono">{{ pool.market }} · {{ pool.universe }} · {{ pool.interval }}</div>
      <div class="fpb-stats">
        <span>{{ t('{n} members', { n: members(pool) }) }}</span>
        <span :class="(pool.member_ic_mean ?? 0) >= 0 ? 'pos' : 'neg'">IC {{ num(pool.member_ic_mean, 4) }}</span>
        <span>IR {{ num(pool.member_ic_ir, 2) }}</span>
        <span>+IC {{ pct(pool.member_ic_positive_ratio) }}</span>
      </div>
    </button>
  </div>
</template>

<style scoped>
.fpb { display: flex; flex-direction: column; gap: 6px; }
.fpb-top { display: flex; align-items: center; gap: 5px; }
.fpb-top .param-input { flex: 1; min-width: 0; }
.fpb-error { display: flex; flex-direction: column; gap: 5px; font-size: 11px; color: var(--red); }
.fpb-empty { padding: 8px 4px; font-size: 11px; }
.fpb-row {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 6px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--text);
  text-align: left;
  cursor: pointer;
}
.fpb-row:hover { background: var(--hover); }
.fpb-row.selected { background: var(--hover); border-color: var(--primary); }
.fpb-row-top { display: flex; align-items: center; gap: 6px; }
.fpb-name { flex: 1; min-width: 0; font-size: 11px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fpb-ver { font-size: 9px; color: var(--text2); border: 1px solid var(--border); border-radius: 99px; padding: 0 5px; }
.fpb-scope { font-size: 9px; color: var(--text2); }
.fpb-stats { display: flex; flex-wrap: wrap; gap: 3px 8px; font-size: 9px; color: var(--text2); }
</style>
