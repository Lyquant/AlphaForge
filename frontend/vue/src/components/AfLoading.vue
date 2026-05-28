<script setup lang="ts">
withDefaults(defineProps<{
  text?: string
  size?: 'sm' | 'md'
}>(), {
  text: 'Loading...',
  size: 'md',
})
</script>

<template>
  <div class="loading" :class="size">
    <div class="spinner" />
    <span>{{ text }}</span>
  </div>
</template>

<style scoped>
.loading {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  color: var(--text2);
  font-size: 13px;
  padding: 40px;
}
.loading.sm { padding: 16px; font-size: 11px; }
.spinner {
  width: 18px;
  height: 18px;
  border: 2px solid var(--border);
  border-top-color: var(--primary);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}
.loading.sm .spinner { width: 12px; height: 12px; border-width: 1px; }
@keyframes spin { to { transform: rotate(360deg) } }
</style>
