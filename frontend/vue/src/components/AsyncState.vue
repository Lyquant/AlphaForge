<script setup lang="ts">
import { t } from '../i18n'

const props = withDefaults(
  defineProps<{
    loading?: boolean
    error?: string
    empty?: boolean
    emptyText?: string
    retry?: () => void
  }>(),
  {
    loading: false,
    error: '',
    empty: false,
    emptyText: 'No data.',
  }
)
const emit = defineEmits<{ retry: [] }>()

function runRetry() {
  if (props.retry) props.retry()
  else emit('retry')
}
</script>

<template>
  <div v-if="loading" class="async-state"><span class="spinner"></span><span>{{ t('Loading…') }}</span></div>
  <div v-else-if="error" class="async-state error">
    <span>{{ error }}</span>
    <button class="btn btn-xs" @click="runRetry">{{ t('Retry') }}</button>
  </div>
  <div v-else-if="empty" class="async-state">{{ t(emptyText) }}</div>
  <slot v-else />
</template>
