<script setup lang="ts">
import { t } from '../../i18n'
import AfModal from '../AfModal.vue'
import { PROCESSORS } from '../../services/factors'

defineProps<{ saving: boolean; formError: string; submit: () => void }>()
const emit = defineEmits<{ close: [] }>()
const form = defineModel<any>('form', { required: true })
</script>

<template>
<AfModal :title="t('Register Factor')" size="md" @close="emit('close')">
      <div class="form-grid">
        <label>{{ t('Name') }}<input v-model="form.factor_name" class="input" placeholder="e.g. close_ma_ratio_20" /></label>
        <label>{{ t('Category') }}<input v-model="form.category" class="input" placeholder="other" /></label>
        <label class="span-2">{{ t('Expression') }}<textarea v-model="form.expression" class="input mono" rows="3" placeholder="$close / Mean($close, 20) - 1"></textarea></label>
        <label class="span-2">{{ t('Description') }}<input v-model="form.description" class="input" :placeholder="t('optional')" /></label>
        <label>{{ t('Direction') }}
          <select v-model="form.expected_direction" class="input">
            <option value="higher_is_long">{{ t('higher_is_long') }}</option>
            <option value="lower_is_long">{{ t('lower_is_long') }}</option>
            <option value="neutral">{{ t('neutral') }}</option>
          </select>
        </label>
        <label>{{ t('Forward period (d)') }}<input v-model.number="form.forward_period" type="number" min="1" class="input" /></label>
        <label>{{ t('Rebalance') }}
          <select v-model="form.rebalance_frequency" class="input">
            <option value="daily">{{ t('daily') }}</option><option value="weekly">{{ t('weekly') }}</option><option value="monthly">{{ t('monthly') }}</option>
          </select>
        </label>
        <label>{{ t('Computation cost') }}
          <select v-model="form.computation_cost_hint" class="input">
            <option value="low">{{ t('low') }}</option><option value="medium">{{ t('medium') }}</option><option value="high">{{ t('high') }}</option>
          </select>
        </label>
        <label class="span-2">{{ t('Theoretical basis') }}<textarea v-model="form.theoretical_basis" class="input" rows="2" :placeholder="t('why this factor should work')"></textarea></label>
        <label class="span-2">{{ t('Reference') }}<input v-model="form.reference" class="input" :placeholder="t('paper URL / source factor')" /></label>
        <label class="span-2">{{ t('Tags (comma-separated)') }}<input v-model="form.tags" class="input" :placeholder="t('momentum, value')" /></label>
        <label>{{ t('License') }}
          <select v-model="form.license" class="input">
            <option value="internal">{{ t('internal') }}</option><option value="research">{{ t('research') }}</option><option value="third_party">{{ t('third_party') }}</option>
          </select>
        </label>
        <div class="span-2">
          <span class="field-label">{{ t('Processors') }}</span>
          <div class="proc-list">
            <label v-for="p in PROCESSORS" :key="p" class="proc">
              <input type="checkbox" :value="p" v-model="form.processors" />{{ p }}
            </label>
          </div>
        </div>
      </div>
      <p v-if="formError" class="neg err">{{ formError }}</p>
      <template #footer>
        <button class="btn btn-sm" @click="emit('close')">{{ t('Cancel') }}</button>
        <button class="btn btn-primary btn-sm" :disabled="saving" @click="submit">{{ saving ? t('Saving…') : t('Register') }}</button>
      </template>
    </AfModal>

    <!-- ═══ Edit expression ═══ -->

</template>
