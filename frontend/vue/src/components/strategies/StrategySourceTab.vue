<script setup lang="ts">
import { defineAsyncComponent } from 'vue'
import { t } from '../../i18n'
import type { StrategyRow } from '../../services/strategies'

const CodeEditor = defineAsyncComponent(() => import('../CodeEditor.vue'))

defineProps<{ strategy: StrategyRow }>()
const emit = defineEmits<{ contract: [] }>()
</script>

<template>
            <template v-if="strategy.engine === 'code'">
              <div class="form-title">{{ t('Strategy code') }}</div>
              <CodeEditor :model-value="strategy.code || ''" :readonly="true" min-height="360px" />
            </template>
            <template v-else-if="strategy.engine === 'pool'">
              <div class="form-title">{{ t('Factor pool') }}</div>
              <pre class="contract mono">{{ strategy.factor_pool_id }} · v{{ strategy.factor_pool_version || 0 }}</pre>
            </template>
            <template v-else>
              <div class="form-title">{{ t('Expression') }}</div>
              <pre class="contract mono">{{ strategy.expression }}</pre>
            </template>
            <div class="row-actions" style="margin-top:8px">
              <button class="btn btn-sm" @click="emit('contract')">{{ t('API reference') }}</button>
            </div>
          
</template>
