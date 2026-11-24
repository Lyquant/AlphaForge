<script setup lang="ts">
/**
 * ToastNotification — Global toast stack rendered in MainLayout.
 * Powered by useToast store, triggered by axios interceptor or components.
 */
import { t } from '../i18n'
import { useToast } from '../stores/toast'

const { toasts, removeToast } = useToast()

function toastClass(type: string) {
  return {
    success: 'toast-success',
    error: 'toast-error',
    warning: 'toast-warning',
    info: 'toast-info',
  }[type] || 'toast-info'
}

function toastIcon(type: string) {
  return {
    success: '✓',
    error: '✕',
    warning: '⚠',
    info: 'ℹ',
  }[type] || 'ℹ'
}
</script>

<template>
  <Teleport to="body">
    <div class="toast-container">
      <TransitionGroup name="toast">
        <div
          v-for="toast in toasts"
          :key="toast.id"
          :class="['toast', toastClass(toast.type)]"
          :title="t('Dismiss')"
          :aria-label="t('Dismiss')"
          @click="removeToast(toast.id)"
        >
          <span class="toast-icon">{{ toastIcon(toast.type) }}</span>
          <span class="toast-msg">{{ toast.message }}</span>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<style scoped>
.toast-container {
  position: fixed;
  bottom: 24px;
  right: 24px;
  z-index: 9999;
  display: flex;
  flex-direction: column;
  gap: 8px;
  pointer-events: none;
  max-width: 420px;
}

.toast {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 16px;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.4;
  cursor: pointer;
  pointer-events: auto;
  box-shadow: 0 4px 16px rgba(0,0,0,0.15);
  backdrop-filter: blur(8px);
  transition: all 0.2s ease;
}

.toast:hover { opacity: 0.9; }

.toast-icon { font-size: 16px; font-weight: 700; flex-shrink: 0; }
.toast-msg { flex: 1; }

.toast-success { background: #065f46; color: #d1fae5; border: 1px solid #059669; }
.toast-error { background: #7f1d1d; color: #fecaca; border: 1px solid #dc2626; }
.toast-warning { background: #78350f; color: #fef3c7; border: 1px solid #d97706; }
.toast-info { background: #1e3a5f; color: #dbeafe; border: 1px solid #3b82f6; }

/* Transition */
.toast-enter-active { transition: all 0.3s ease-out; }
.toast-leave-active { transition: all 0.2s ease-in; }
.toast-enter-from { opacity: 0; transform: translateX(40px); }
.toast-leave-to { opacity: 0; transform: translateX(40px); }
</style>
