<script setup lang="ts">
import { computed } from 'vue'
import { t } from '../i18n'

const props = withDefaults(
  defineProps<{
    total: number
    page: number
    pageSize: number
    pageSizes?: number[]
  }>(),
  { pageSizes: () => [25, 50, 100] }
)
const emit = defineEmits<{
  'update:page': [page: number]
  'update:pageSize': [size: number]
}>()

const pageCount = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))
const from = computed(() => (props.total ? (props.page - 1) * props.pageSize + 1 : 0))
const to = computed(() => Math.min(props.total, props.page * props.pageSize))

function go(next: number) {
  emit('update:page', Math.min(pageCount.value, Math.max(1, next)))
}

function setSize(event: Event) {
  const value = Number((event.target as HTMLSelectElement).value)
  emit('update:pageSize', value)
  emit('update:page', 1)
}
</script>

<template>
  <div class="pager">
    <span class="sub">{{ t('Showing {from}-{to} of {total}', { from, to, total }) }}</span>
    <div class="pager-actions">
      <select class="select-sm" :value="pageSize" @change="setSize">
        <option v-for="size in pageSizes" :key="size" :value="size">{{ size }} / {{ t('page') }}</option>
      </select>
      <button class="btn tiny ghost" :disabled="page <= 1" @click="go(1)">{{ t('First') }}</button>
      <button class="btn tiny ghost" :disabled="page <= 1" @click="go(page - 1)">{{ t('Previous') }}</button>
      <span class="pager-count">{{ page }} / {{ pageCount }}</span>
      <button class="btn tiny ghost" :disabled="page >= pageCount" @click="go(page + 1)">{{ t('Next') }}</button>
      <button class="btn tiny ghost" :disabled="page >= pageCount" @click="go(pageCount)">{{ t('Last') }}</button>
    </div>
  </div>
</template>

<style scoped>
.pager { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 10px; flex-wrap: wrap; }
.pager-actions { display: flex; align-items: center; gap: 4px; }
.pager-count { font-size: 12px; color: var(--text2); padding: 0 4px; }
</style>
