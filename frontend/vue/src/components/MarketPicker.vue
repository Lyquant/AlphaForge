<script setup lang="ts">
import { computed, onMounted, watch } from 'vue'
import { useMarketsStore } from '../stores/markets'
import { t } from '../i18n'

const props = withDefaults(
  defineProps<{
    market: string
    universe: string
    interval?: string
    showInterval?: boolean
    showUniverse?: boolean
    disabled?: boolean
    compact?: boolean
  }>(),
  { interval: '1d', showInterval: true, showUniverse: true, disabled: false, compact: false },
)

const emit = defineEmits<{
  (e: 'update:market', value: string): void
  (e: 'update:universe', value: string): void
  (e: 'update:interval', value: string): void
}>()

const store = useMarketsStore()

const universes = computed(() => store.universesFor(props.market))
const intervals = computed(() => store.intervalsFor(props.market))
const planned = computed(() => store.isPlanned(props.market))

function universeLabel(item: { value: string; label: string }) {
  const display = item.label.includes(' — ') ? item.label.split(' — ')[1] : item.label
  const translated = t(display)
  return item.label.includes(' — ') ? `${item.value} — ${translated}` : translated
}

async function ensure() {
  await store.load()
  if (!props.market) emit('update:market', store.defaultMarket)
  if (!props.universe) emit('update:universe', store.defaultUniverse(props.market))
}

// Revalidate whenever the market changes *or* the catalog finishes loading:
// a universe carried over from another market (the research context) is not
// valid here, and the picker must fall back to that market's default.
watch(
  () => [props.market, store.markets.length] as const,
  ([key]) => {
    if (!store.markets.length) return
    const list = store.universesFor(key)
    if (!list.some((u) => u.value === props.universe)) emit('update:universe', store.defaultUniverse(key))
    const allowed = store.intervalsFor(key)
    if (!allowed.includes(props.interval)) emit('update:interval', allowed[0])
  },
  { immediate: true },
)

onMounted(ensure)
</script>

<template>
  <div class="market-picker" :class="{ compact }">
    <label class="mp-field">
      <span v-if="!compact" class="mp-label">{{ t('Market') }}</span>
      <select
        class="select-sm"
        :value="market"
        :disabled="disabled"
        @change="emit('update:market', ($event.target as HTMLSelectElement).value)"
      >
        <option v-for="m in store.markets" :key="m.market" :value="m.market">
          {{ t(m.label) }}{{ m.status === 'planned' ? ` ${t('(not configured)')}` : '' }}
        </option>
        <option v-if="!store.markets.length" :value="market">{{ market }}</option>
      </select>
    </label>

    <label v-if="showUniverse" class="mp-field">
      <span v-if="!compact" class="mp-label">{{ t('Universe') }}</span>
      <select
        class="select-sm"
        :value="universe"
        :disabled="disabled"
        @change="emit('update:universe', ($event.target as HTMLSelectElement).value)"
      >
        <option v-for="u in universes" :key="u.value" :value="u.value">{{ universeLabel(u) }}</option>
      </select>
    </label>

    <label v-if="showInterval" class="mp-field">
      <span v-if="!compact" class="mp-label">{{ t('Interval') }}</span>
      <select
        class="select-sm"
        :value="interval"
        :disabled="disabled || intervals.length <= 1"
        @change="emit('update:interval', ($event.target as HTMLSelectElement).value)"
      >
        <option v-for="i in intervals" :key="i" :value="i">{{ i }}</option>
      </select>
    </label>

    <span v-if="planned" class="badge amber" :title="t('No provider on this machine yet')">{{ t('planned') }}</span>
  </div>
</template>

<style scoped>
.market-picker {
  display: inline-flex;
  align-items: flex-end;
  gap: 8px;
}
.market-picker.compact { align-items: center; }
.mp-field { display: flex; flex-direction: column; gap: 2px; }
.mp-label { font-size: 9px; text-transform: uppercase; color: var(--text2); letter-spacing: 0.05em; }
</style>
