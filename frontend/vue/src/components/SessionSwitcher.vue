<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { t } from '../i18n'
import { moduleForRoute } from '../navigation'
import { useSessions, type SessionKind } from '../composables/useSessions'

// The compact session control for a narrow window: once the sidebar collapses
// to icons the session list is gone, so the content header has to carry it.
const route = useRoute()
const { groups, open, create } = useSessions()

const kind = computed<SessionKind | ''>(() => {
  const entityTabs = moduleForRoute(route).entityTabs
  if (entityTabs === 'charts') return 'chart'
  if (entityTabs === 'strategies') return 'strategy'
  return ''
})
const rows = computed(() => groups.value.flatMap((group) => group.rows))
const selected = computed(() => rows.value.find((row) => row.active)?.key || '')
const addLabel = computed(() => (kind.value === 'chart' ? t('New chart') : t('Open a strategy')))

function pick(event: Event) {
  const key = (event.target as HTMLSelectElement).value
  const row = rows.value.find((item) => item.key === key)
  if (row) open(row)
}
</script>

<template>
  <div v-if="kind" class="session-switch">
    <select
      class="session-switch-select"
      :value="selected"
      :aria-label="t('Sessions')"
      @change="pick"
    >
      <option value="" disabled>{{ t('Sessions') }}</option>
      <optgroup v-for="group in groups" :key="group.kind" :label="group.label">
        <option v-for="row in group.rows" :key="row.key" :value="row.key">
          {{ row.label }}
        </option>
      </optgroup>
    </select>
    <button
      class="session-switch-add"
      :title="addLabel"
      :aria-label="addLabel"
      @click="create(kind)"
    >+</button>
  </div>
</template>

<style scoped>
.session-switch {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  flex: 0 1 auto;
}
.session-switch-select {
  max-width: 170px;
  min-width: 0;
  height: 26px;
  padding: 0 6px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--card);
  color: var(--text);
  font-size: 11.5px;
}
.session-switch-add {
  width: 24px;
  height: 24px;
  flex: none;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--text2);
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
}
.session-switch-add:hover { background: var(--hover); color: var(--text); }
</style>
