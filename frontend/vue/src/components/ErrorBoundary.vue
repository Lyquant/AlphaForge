<template>
  <div v-if="!error">
    <slot />
  </div>
  <div v-else class="error-boundary">
    <div class="error-card">
      <h3>⚠️ 页面加载失败</h3>
      <p class="error-msg">{{ error }}</p>
      <button class="btn" @click="reset">重新加载</button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onErrorCaptured } from 'vue'

const error = ref<string | null>(null)

onErrorCaptured((err) => {
  error.value = err.message || String(err)
  console.error('ErrorBoundary caught:', err)
  return false // prevent propagation
})

function reset() {
  error.value = null
  window.location.reload()
}
</script>

<style scoped>
.error-boundary {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 40px;
}
.error-card {
  background: var(--card);
  border: 1px solid var(--red);
  border-radius: var(--radius);
  padding: 24px;
  text-align: center;
  max-width: 500px;
}
.error-card h3 {
  margin: 0 0 12px;
  color: var(--red);
}
.error-msg {
  font-size: 13px;
  color: var(--text2);
  margin: 0 0 16px;
  word-break: break-all;
}
.btn {
  padding: 8px 20px;
  background: var(--primary);
  color: white;
  border: none;
  border-radius: 6px;
  cursor: pointer;
  font-size: 13px;
}
.btn:hover { opacity: 0.85; }
</style>
