<script setup lang="ts">
defineOptions({ name: 'SettingsField' })

const props = defineProps<{
  label: string
  model: Record<string, any>
  field: string
}>()

function isGroup(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === 'object' && !Array.isArray(v)
}

function onArrayInput(e: Event) {
  const raw = (e.target as HTMLInputElement).value
  props.model[props.field] = raw.split(',').map(s => {
    const t = s.trim()
    return t !== '' && !isNaN(Number(t)) ? Number(t) : t
  })
}

function arrayText(v: unknown[]): string {
  return (v || []).join(', ')
}
</script>

<template>
  <div v-if="isGroup(model[field])" class="group">
    <div class="group-title">{{ label }}</div>
    <div class="group-grid">
      <SettingsField
        v-for="(_, key) in (model[field] as Record<string, any>)"
        :key="key"
        :label="String(key)"
        :model="model[field] as Record<string, any>"
        :field="String(key)"
      />
    </div>
  </div>
  <label v-else class="field">
    <span class="field-label">{{ label }}</span>
    <input
      v-if="typeof model[field] === 'boolean'"
      type="checkbox"
      :checked="model[field]"
      @change="model[field] = ($event.target as HTMLInputElement).checked"
    />
    <input
      v-else-if="typeof model[field] === 'number'"
      type="number"
      step="any"
      class="input"
      :value="model[field]"
      @input="model[field] = Number(($event.target as HTMLInputElement).value)"
    />
    <input
      v-else-if="Array.isArray(model[field])"
      type="text"
      class="input"
      :value="arrayText(model[field])"
      @input="onArrayInput"
    />
    <input
      v-else
      type="text"
      class="input"
      :value="model[field]"
      @input="model[field] = ($event.target as HTMLInputElement).value"
    />
  </label>
</template>

<style scoped>
.group { grid-column: 1 / -1; border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }
.group-title { font-size: 12px; font-weight: 600; margin-bottom: 8px; }
.group-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 8px 14px; }
.field { display: flex; flex-direction: column; gap: 4px; }
.field-label { font-size: 11px; color: var(--text2); }
.input {
  padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px;
  background: var(--bg); color: var(--text); font-size: 12px; width: 100%;
}
</style>
