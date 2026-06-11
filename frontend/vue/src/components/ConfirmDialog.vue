<script setup lang="ts">
/**
 * ConfirmDialog — reusable replacement for native confirm/alert.
 */
import { ref, watch } from 'vue'

const props = defineProps<{
  visible: boolean
  title: string
  message: string
  confirmText?: string
  cancelText?: string
  danger?: boolean
}>()

const emit = defineEmits<{
  confirm: []
  cancel: []
}>()

const localVisible = ref(props.visible)
watch(() => props.visible, (v) => { localVisible.value = v })

function close() { localVisible.value = false; emit('cancel') }
function confirm() { localVisible.value = false; emit('confirm') }

function handleKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape' && localVisible.value) close()
}
watch(() => localVisible.value, (v) => {
  if (v) window.addEventListener('keydown', handleKeydown)
  else window.removeEventListener('keydown', handleKeydown)
})
</script>

<template>
  <div v-if="localVisible" class="confirm-overlay" @click.self="close">
    <div class="confirm-dialog">
      <h3>{{ title }}</h3>
      <p class="confirm-message">{{ message }}</p>
      <div class="confirm-actions">
        <button class="btn btn-sm" @click="close">{{ cancelText || 'Cancel' }}</button>
        <button class="btn btn-sm" :class="danger ? 'btn-danger' : 'btn-primary'" @click="confirm">
          {{ confirmText || 'Confirm' }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.confirm-overlay {
  position: fixed; inset: 0; background: rgba(0,0,0,0.6);
  display: flex; align-items: center; justify-content: center; z-index: 300;
}
.confirm-dialog {
  background: var(--card, #1e1e1e); color: var(--text, #e0e0e0);
  border: 1px solid var(--border, #333); border-radius: 10px;
  padding: 24px; width: 400px; max-width: 90vw;
  box-shadow: 0 8px 32px rgba(0,0,0,0.5);
}
.confirm-dialog h3 { margin: 0 0 12px; font-size: 15px; font-weight: 600; }
.confirm-message { font-size: 13px; color: var(--text2, #999); margin: 0 0 20px; line-height: 1.5; white-space: pre-wrap; }
.confirm-actions { display: flex; justify-content: flex-end; gap: 8px; }
.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary, #409eff); color: white; }
.btn-danger { background: #dc2626; color: white; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
</style>
