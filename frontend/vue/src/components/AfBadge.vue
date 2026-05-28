<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  text: string
  color?: string
}>(), {
  color: 'blue',
})

const colorClass = computed(() => {
  const map: Record<string, string> = {
    green: 'badge-green', red: 'badge-red', amber: 'badge-amber',
    blue: 'badge-blue', purple: 'badge-purple', cyan: 'badge-cyan',
    orange: 'badge-orange',
  }
  return map[props.color] || 'badge-blue'
})
</script>

<template>
  <span class="af-badge" :class="colorClass">{{ text }}</span>
</template>

<style scoped>
.af-badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
  text-transform: capitalize;
  white-space: nowrap;
}
.badge-green { background: rgba(16,185,129,0.15); color: #059669; }
.badge-red { background: rgba(239,68,68,0.15); color: #dc2626; }
.badge-amber { background: rgba(245,158,11,0.15); color: #d97706; }
.badge-blue { background: rgba(59,130,246,0.15); color: #2563eb; }
.badge-purple { background: rgba(139,92,246,0.15); color: #7c3aed; }
.badge-cyan { background: rgba(6,182,212,0.15); color: #0891b2; }
.badge-orange { background: rgba(249,115,22,0.15); color: #ea580c; }
</style>
