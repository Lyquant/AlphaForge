<script setup lang="ts">
/**
 * Toast — transient notification bar at top of screen.
 * Auto-dismisses after 3s.
 */
import { ref, onMounted } from 'vue'

interface Toast {
  id: number
  message: string
  type: 'success' | 'error' | 'info'
}

const toasts = ref<Toast[]>([])
let nextId = 1

export function showToast(message: string, type: 'success' | 'error' | 'info' = 'info') {
  const id = nextId++
  toasts.value.push({ id, message, type })
  setTimeout(() => {
    const idx = toasts.value.findIndex(t => t.id === id)
    if (idx >= 0) toasts.value.splice(idx, 1)
  }, 3000)
}

// Expose globally
if (typeof window !== 'undefined') {
  (window as any).showToast = showToast
}
</script>

<template>
  <div class="toast-container">
    <div v-for="t in toasts" :key="t.id" class="toast" :class="'toast-' + t.type">
      <span class="toast-icon">{{ t.type === 'success' ? '✅' : t.type === 'error' ? '❌' : 'ℹ️' }}</span>
      <span class="toast-msg">{{ t.message }}</span>
    </div>
  </div>
</template>

<style scoped>
.toast-container {
  position: fixed;
  top: 16px;
  right: 16px;
  z-index: 1000;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.toast {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 16px;
  border-radius: 8px;
  box-shadow: 0 4px 24px rgba(0,0,0,0.3);
  animation: toastIn 0.2s ease-out;
  font-size: 12px;
  min-width: 200px;
}
.toast-success { background: #dcfce7; color: #15803d; }
.toast-error { background: #fef2f2; color: #991b1b; }
.toast-info { background: #eff6ff; color: #1e40af; }
.toast-icon { font-size: 14px; }
.toast-msg { flex: 1; }

@keyframes toastIn {
  from { transform: translateX(100%); opacity: 0; }
  to { transform: translateX(0); opacity: 1; }
}
</style>
