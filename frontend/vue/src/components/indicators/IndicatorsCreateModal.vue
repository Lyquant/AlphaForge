<script setup lang="ts">
import { t } from '../../i18n'
import AfModal from '../AfModal.vue'

defineProps<{
  saving: boolean
  createError: string
  saveCustom: () => void
}>()
const emit = defineEmits<{ close: [] }>()
const draft = defineModel<any>('draft', { required: true })
</script>

<template>
<AfModal :title="t('New indicator')" size="md" @close="emit('close')">
      <div class="create-grid">
        <label>{{ t('Name') }}<input v-model="draft.name" class="param-input" placeholder="Dual EMA spread" /></label>
        <label>{{ t('Panel') }}
          <select v-model="draft.panel" class="param-input">
            <option value="subpanel">{{ t('own panel (below price)') }}</option>
            <option value="overlay">{{ t('overlay on price') }}</option>
          </select>
        </label>
        <label class="wide">{{ t('Formula') }}
          <textarea v-model="draft.formula" class="param-input mono" rows="3" placeholder="EMA(CLOSE,12)-EMA(CLOSE,26)" />
        </label>
        <label class="wide">{{ t('Description') }}<input v-model="draft.description" class="param-input" :placeholder="t('optional')" /></label>
      </div>
      <div class="formula-help">
        {{ t('Fields') }} <span class="mono">OPEN HIGH LOW CLOSE VOL AMOUNT</span> ·
        {{ t('functions') }} <span class="mono">MA(X,N) EMA(X,N) SMA(X,N,M) REF(X,N) SUM STD MAX MIN HHV LLV COUNT ABS SQRT LOG IF(C,A,B)</span> ·
        {{ t('arithmetic') }} <span class="mono">+ - * / ( ) &lt; &gt; &lt;= &gt;= == != AND OR NOT</span> ·
        {{ t('variables') }} <span class="mono">MID = MA(CLOSE,20); HI: HIGH; LO: LOW</span>. {{ t('Windows are literals, 1–500.') }}
      </div>
      <div v-if="createError" class="form-error">{{ createError }}</div>
      <template #footer>
        <button class="btn btn-sm" @click="emit('close')">{{ t('Cancel') }}</button>
        <button class="btn btn-primary btn-sm" :disabled="saving" @click="saveCustom">
          {{ saving ? t('Saving…') : t('Save indicator') }}
        </button>
      </template>
    </AfModal>
</template>
