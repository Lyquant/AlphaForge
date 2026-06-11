<script setup lang="ts">
/**
 * Pagination — reusable pagination component for factor lists.
 */
import { computed } from 'vue'

const props = defineProps<{
  total: number
  page: number
  pageSize: number
}>()

const emit = defineEmits<{
  'update:page': [page: number]
  'update:pageSize': [size: number]
}>()

const totalPages = computed(() => Math.ceil(props.total / props.pageSize) || 1)

const visiblePages = computed(() => {
  const pages: number[] = []
  const max = 7
  let start = Math.max(1, props.page - Math.floor(max / 2))
  const end = Math.min(totalPages.value, start + max - 1)
  start = Math.max(1, end - max + 1)
  for (let i = start; i <= end; i++) pages.push(i)
  return pages
})

function goToPage(p: number) {
  emit('update:page', Math.max(1, Math.min(totalPages.value, p)))
}

function startIdx() { return (props.page - 1) * props.pageSize + 1 }
function endIdx() { return Math.min(props.page * props.pageSize, props.total) }
</script>

<template>
  <div v-if="totalPages > 1" class="pagination-bar">
    <span class="pagination-info">{{ startIdx() }}–{{ endIdx() }} of {{ total }}</span>
    <button class="btn btn-xs" :disabled="page === 1" @click="goToPage(1)">«</button>
    <button class="btn btn-xs" :disabled="page === 1" @click="goToPage(page - 1)">‹</button>
    <template v-for="p in visiblePages" :key="p">
      <button class="btn btn-xs" :class="{ active: p === page }" @click="goToPage(p)">{{ p }}</button>
    </template>
    <button class="btn btn-xs" :disabled="page === totalPages" @click="goToPage(page + 1)">›</button>
    <button class="btn btn-xs" :disabled="page === totalPages" @click="goToPage(totalPages)">»</button>
    <select :value="pageSize" @change="emit('update:pageSize', +($event.target as HTMLSelectElement).value)" class="page-size-select">
      <option :value="20">20/page</option>
      <option :value="50">50/page</option>
      <option :value="100">100/page</option>
    </select>
  </div>
</template>

<style scoped>
.pagination-bar { display: flex; align-items: center; justify-content: center; gap: 4px; padding: 12px 0; margin-top: 4px; }
.pagination-info { font-size: 11px; color: var(--text2); margin-right: 12px; }
.page-size-select { padding: 3px 6px; border: 1px solid var(--border); border-radius: 4px; background: var(--card); color: var(--text); font-size: 11px; margin-left: 8px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.btn-xs:hover { opacity: 0.85; }
.btn-xs.active { background: var(--primary); color: white; }
.btn-xs:disabled { opacity: 0.3; cursor: not-allowed; }
</style>
