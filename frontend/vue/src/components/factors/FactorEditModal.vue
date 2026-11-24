<script setup lang="ts">
import { t } from '../../i18n'
import AfModal from '../AfModal.vue'

defineProps<{ saving: boolean; error: string; save: () => void }>()
const emit = defineEmits<{ close: [] }>()
const expression = defineModel<string>('expression', { required: true })
</script>

<template>
<AfModal :title="t('Edit expression')" size="md" @close="emit('close')">
      <label class="edit-field">{{ t('Expression') }}
        <textarea v-model="expression" class="input mono" rows="4" placeholder="$close / Mean($close, 20) - 1"></textarea>
      </label>
      <p class="hint">{{ t('The expression is validated by the engine parser before it is saved.') }}</p>
      <p v-if="error" class="neg err">{{ error }}</p>
      <template #footer>
        <button class="btn btn-sm" @click="emit('close')">{{ t('Cancel') }}</button>
        <button class="btn btn-primary btn-sm" :disabled="saving" @click="save">
          {{ saving ? t('Saving…') : t('Save') }}
        </button>
      </template>
    </AfModal>


</template>
