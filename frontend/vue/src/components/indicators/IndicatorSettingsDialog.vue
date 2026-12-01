<script setup lang="ts">
import { computed, ref } from 'vue'
import AfModal from '../AfModal.vue'
import { t } from '../../i18n'
import type { ActiveIndicator, IndicatorDef, LineStyle } from '../../types'

const props = defineProps<{
  instance: ActiveIndicator
  definition: IndicatorDef | null
  intervals: string[]
}>()

const emit = defineEmits<{
  close: []
  apply: [patch: Partial<ActiveIndicator>]
}>()

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function defaultsFor(def: IndicatorDef | null): Record<string, number> {
  const out: Record<string, number> = {}
  for (const param of def?.params || []) {
    out[param.name] = typeof param.default === 'number' ? param.default : Number(param.default) || 0
  }
  return out
}

const draft = ref<ActiveIndicator>(clone(props.instance))
const tab = ref<'inputs' | 'style' | 'visibility'>('inputs')

const outputs = computed(() => props.definition?.outputs || [])
const params = computed(() => props.definition?.params || [])

function setOutputColor(output: string, value: string) {
  draft.value.outputColors = { ...(draft.value.outputColors || {}), [output]: value }
}

function outputColor(output: string) {
  return draft.value.outputColors?.[output] || draft.value.color
}

function toggleTimeframe(key: string) {
  const list = new Set(draft.value.timeframes || [])
  if (list.has(key)) list.delete(key)
  else list.add(key)
  draft.value.timeframes = props.intervals.filter((item) => list.has(item))
}

function allTimeframes() {
  return !(draft.value.timeframes || []).length
}

function useAllTimeframes(event: Event) {
  if ((event.target as HTMLInputElement).checked) {
    draft.value.timeframes = []
    return
  }
  if (!(draft.value.timeframes || []).length) draft.value.timeframes = [...props.intervals]
}

function reset() {
  const def = props.definition
  draft.value = {
    ...clone(props.instance),
    params: { ...defaultsFor(def), ...Object.fromEntries(
      Object.entries(props.instance.params || {}).filter(([key]) =>
        (def?.params || []).some((param) => param.name === key),
      ),
    ) },
    panel: (def?.panel === 'overlay' ? 'overlay' : 'subpanel') as 'overlay' | 'subpanel',
    lineWidth: 2,
    lineStyle: 'solid',
    opacity: 1,
    precision: null,
    timeframes: [],
    interval: '',
    outputColors: {},
  }
}

function apply() {
  const nextParams: Record<string, number> = {}
  for (const param of params.value) {
    const raw = Number(draft.value.params?.[param.name] ?? param.default)
    const minimum = param.minimum ?? Number.NEGATIVE_INFINITY
    const maximum = param.maximum ?? Number.POSITIVE_INFINITY
    nextParams[param.name] = Math.min(maximum, Math.max(minimum, raw))
  }
  emit('apply', {
    params: nextParams,
    panel: draft.value.panel,
    color: draft.value.color,
    lineWidth: Number(draft.value.lineWidth) || 2,
    lineStyle: draft.value.lineStyle as LineStyle,
    opacity: Math.min(1, Math.max(0.2, Number(draft.value.opacity) || 1)),
    precision: draft.value.precision === null ? null : Number(draft.value.precision),
    timeframes: [...(draft.value.timeframes || [])],
    interval: draft.value.interval || '',
    outputColors: { ...(draft.value.outputColors || {}) },
  })
}
</script>

<template>
  <AfModal :title="definition?.label || instance.key" size="md" @close="emit('close')">
    <div class="settings-tabs">
      <button class="tab-btn" :class="{ active: tab === 'inputs' }" @click="tab = 'inputs'">
        {{ t('Inputs') }}
      </button>
      <button class="tab-btn" :class="{ active: tab === 'style' }" @click="tab = 'style'">
        {{ t('Style') }}
      </button>
      <button class="tab-btn" :class="{ active: tab === 'visibility' }" @click="tab = 'visibility'">
        {{ t('Visibility') }}
      </button>
    </div>

    <div v-if="tab === 'inputs'" class="settings-body">
      <div v-if="!params.length" class="sub">{{ t('This indicator has no parameters.') }}</div>
      <div class="param-grid">
        <label v-for="param in params" :key="param.name" class="param-cell">
          <span>{{ t(param.label) }}</span>
          <input
            v-model.number="draft.params[param.name]"
            class="param-input"
            type="number"
            :min="param.minimum ?? undefined"
            :max="param.maximum ?? undefined"
            :step="param.step ?? undefined"
          />
        </label>
        <label class="param-cell">
          <span>{{ t('Panel') }}</span>
          <select v-model="draft.panel" class="select-sm">
            <option value="overlay">{{ t('Overlay on price') }}</option>
            <option value="subpanel">{{ t('Own panel') }}</option>
          </select>
        </label>
        <label class="param-cell">
          <span>{{ t('Timeframe') }}</span>
          <select v-model="draft.interval" class="select-sm">
            <option value="">{{ t('Chart timeframe') }}</option>
            <option v-for="iv in intervals" :key="iv" :value="iv">{{ iv }}</option>
          </select>
        </label>
      </div>
    </div>

    <div v-else-if="tab === 'style'" class="settings-body">
      <label class="style-row">
        <span>{{ t('Color') }}</span>
        <input v-model="draft.color" class="color-input" type="color" />
      </label>

      <div v-if="outputs.length > 1" class="output-colors">
        <div class="sub">{{ t('Output colors') }}</div>
        <label v-for="output in outputs" :key="output" class="style-row">
          <span class="mono">{{ output }}</span>
          <input
            class="color-input"
            type="color"
            :value="outputColor(output)"
            @input="setOutputColor(output, ($event.target as HTMLInputElement).value)"
          />
        </label>
      </div>

      <label class="style-row">
        <span>{{ t('Line width') }}</span>
        <select v-model.number="draft.lineWidth" class="select-sm">
          <option :value="1">1</option>
          <option :value="2">2</option>
          <option :value="3">3</option>
          <option :value="4">4</option>
        </select>
      </label>
      <label class="style-row">
        <span>{{ t('Line style') }}</span>
        <select v-model="draft.lineStyle" class="select-sm">
          <option value="solid">{{ t('Solid') }}</option>
          <option value="dashed">{{ t('Dashed') }}</option>
          <option value="dotted">{{ t('Dotted') }}</option>
        </select>
      </label>
      <label class="style-row">
        <span>{{ t('Opacity') }}</span>
        <input v-model.number="draft.opacity" type="range" min="0.2" max="1" step="0.1" />
      </label>
      <label class="style-row">
        <span>{{ t('Precision') }}</span>
        <select
          class="select-sm"
          :value="draft.precision === null || draft.precision === undefined ? '' : String(draft.precision)"
          @change="draft.precision = ($event.target as HTMLSelectElement).value === '' ? null : Number(($event.target as HTMLSelectElement).value)"
        >
          <option value="">{{ t('Auto') }}</option>
          <option v-for="digits in 7" :key="digits" :value="String(digits - 1)">{{ digits - 1 }}</option>
        </select>
      </label>
    </div>

    <div v-else class="settings-body">
      <label class="style-row">
        <span>{{ t('Show on chart') }}</span>
        <input v-model="draft.visible" type="checkbox" />
      </label>
      <div class="sub">{{ t('Timeframes') }}</div>
      <label class="style-row">
        <span>{{ t('All timeframes') }}</span>
        <input
          type="checkbox"
          :checked="allTimeframes()"
          @change="useAllTimeframes"
        />
      </label>
      <div class="tf-grid" :class="{ muted: allTimeframes() }">
        <label v-for="key in intervals" :key="key" class="tf-item">
          <input
            type="checkbox"
            :checked="!(draft.timeframes || []).length || (draft.timeframes || []).includes(key)"
            :disabled="allTimeframes()"
            @change="toggleTimeframe(key)"
          />
          <span class="mono">{{ key }}</span>
        </label>
      </div>
      <p class="sub">{{ t('Uncheck a timeframe to hide this indicator there. All unchecked means every timeframe.') }}</p>
    </div>

    <template #footer>
      <button class="btn btn-sm" @click="reset">{{ t('Reset defaults') }}</button>
      <button class="btn btn-sm" @click="emit('close')">{{ t('Cancel') }}</button>
      <button class="btn btn-primary btn-sm" @click="apply">{{ t('Apply') }}</button>
    </template>
  </AfModal>
</template>

<style scoped>
.settings-tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--border); padding-bottom: 8px; margin-bottom: 10px; }
.tab-btn { border: none; background: transparent; padding: 4px 10px; border-radius: 5px; font-size: 12px; color: var(--text2); cursor: pointer; }
.tab-btn.active { background: var(--primary); color: #fff; }
.settings-body { display: flex; flex-direction: column; gap: 8px; min-height: 160px; }
.param-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 8px; }
.param-cell { display: flex; flex-direction: column; gap: 3px; font-size: 11px; color: var(--text2); }
.output-colors { border: 1px solid var(--border); border-radius: 6px; padding: 6px 8px; display: flex; flex-direction: column; gap: 4px; }
.style-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; font-size: 12px; }
.style-row input[type='range'] { width: 140px; }
.color-input { width: 34px; height: 22px; padding: 0; border: 1px solid var(--border); border-radius: 4px; background: transparent; }
.tf-grid { display: flex; flex-wrap: wrap; gap: 8px; }
.tf-grid.muted { opacity: 0.55; }
.tf-item { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; }
</style>
