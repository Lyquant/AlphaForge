<script setup lang="ts">
import { computed, defineAsyncComponent } from 'vue'
import { t } from '../../i18n'
import type { StrategyRow } from '../../services/strategies'

const CodeEditor = defineAsyncComponent(() => import('../CodeEditor.vue'))

const props = defineProps<{
  strategy: StrategyRow
  versions?: any[]
  viewingVersion?: any
}>()

const emit = defineEmits<{
  view: [version: any]
  restore: [version: number]
  close: []
  contract: []
}>()

const latest = computed(() => Number(props.versions?.[0]?.version || 0))

/** The version whose code and diff the panel shows. */
const selected = computed(() => {
  const version = Number(props.viewingVersion?.version || 0)
  if (version) return props.viewingVersion
  return props.versions?.[0] || null
})

const currentVersion = computed(() => Number(selected.value?.version || 0))
const isCurrent = computed(() => !currentVersion.value || currentVersion.value === latest.value)
const code = computed(() => props.viewingVersion?.code || props.strategy.code || '')
const previous = computed(
  () => props.versions?.find(item => Number(item.version) === currentVersion.value - 1) || null,
)

function brief(value: unknown) {
  // The code is compared by hash; long values are cut so the table stays a
  // summary rather than a wall of JSON.
  const text = JSON.stringify(value ?? null)
  return text && text.length > 160 ? `${text.slice(0, 160)}…` : text
}

const diffRows = computed(() => {
  if (!selected.value) return []
  const before = (previous.value?.spec || {}) as Record<string, any>
  const after = (selected.value.spec || {}) as Record<string, any>
  return [...new Set([...Object.keys(before), ...Object.keys(after)])]
    .sort()
    .filter(key => key !== 'code')
    .map(key => ({
      key,
      before: brief(before[key] ?? null),
      after: brief(after[key] ?? null),
      changed: JSON.stringify(before[key] ?? null) !== JSON.stringify(after[key] ?? null),
    }))
    .filter(row => row.changed)
})

const codeChanged = computed(
  () =>
    Boolean(props.strategy.engine === 'code')
    && Boolean(previous.value?.code_hash)
    && Boolean(selected.value?.code_hash)
    && previous.value.code_hash !== selected.value.code_hash,
)

const hasDiff = computed(() => Boolean(previous.value) && (diffRows.value.length > 0 || codeChanged.value))

function when(value?: string | null) {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? String(value).slice(0, 16).replace('T', ' ')
    : date.toLocaleString()
}

function pick(event: Event) {
  const version = Number((event.target as HTMLSelectElement).value)
  if (!version) return
  if (version === latest.value) emit('close')
  else emit('view', { version })
}
</script>

<template>
  <div class="code-card">
    <div class="detail-head code-head">
      <div class="code-title">
        <h4>{{ t('Source & versions') }}</h4>
        <select
          class="code-select"
          :value="String(currentVersion)"
          :aria-label="t('Version')"
          @change="pick"
        >
          <option v-for="version in versions" :key="version.version" :value="String(version.version)">
            v{{ version.version }}{{ Number(version.version) === latest ? ` · ${t('Current')}` : '' }}
          </option>
          <option v-if="!versions?.length" value="">{{ t('No versions yet.') }}</option>
        </select>
      </div>
      <div class="row-actions">
        <button v-if="!isCurrent && currentVersion" class="btn btn-xs" @click="emit('restore', currentVersion)">
          {{ t('Restore this version') }}
        </button>
        <button class="btn btn-xs" @click="emit('contract')">{{ t('API reference') }}</button>
      </div>
    </div>

    <div class="sub code-meta">
      <span class="mono">v{{ currentVersion || '—' }}</span>
      <template v-if="selected?.code_hash">
        · <span class="mono">{{ String(selected.code_hash).slice(0, 22) }}…</span>
      </template>
      <template v-if="selected?.created_at"> · {{ when(selected.created_at) }}</template>
      <template v-if="selected?.origin"> · {{ selected.origin }}</template>
      <template v-if="selected?.note"> · {{ selected.note }}</template>
    </div>

    <div v-if="hasDiff" class="code-diff">
      <div class="sub diff-title">{{ t('Changes from v{version}', { version: previous?.version ?? '—' }) }}</div>
      <table class="af">
        <thead><tr><th>{{ t('Field') }}</th><th>{{ t('Before') }}</th><th>{{ t('After') }}</th></tr></thead>
        <tbody>
          <tr v-if="codeChanged">
            <td class="mono">code</td>
            <td class="mono">{{ String(previous?.code_hash || '').slice(0, 16) }}…</td>
            <td class="mono">{{ String(selected?.code_hash || '').slice(0, 16) }}…</td>
          </tr>
          <tr v-for="row in diffRows" :key="row.key">
            <td class="mono">{{ row.key }}</td>
            <td class="mono">{{ row.before }}</td>
            <td class="mono">{{ row.after }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <template v-if="strategy.engine === 'code'">
      <CodeEditor :model-value="code" :readonly="true" min-height="360px" />
    </template>
    <template v-else-if="strategy.engine === 'pool'">
      <pre class="contract mono">{{ strategy.factor_pool_id }} · v{{ strategy.factor_pool_version || 0 }}</pre>
    </template>
    <template v-else>
      <pre class="contract mono">{{ strategy.expression }}</pre>
    </template>
  </div>
</template>

<style scoped>
.code-card { padding: 0; min-width: 0; }
.code-head { align-items: flex-end; gap: 10px; flex-wrap: wrap; margin-bottom: 4px; }
.code-head h4 { margin: 0; font-size: 13px; }
.code-title { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0; }
.code-select {
  max-width: 320px;
  min-width: 0;
  height: 26px;
  padding: 0 6px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--card);
  color: var(--text);
  font-size: 11px;
}
.code-meta { margin: 2px 0 8px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.code-diff { margin-bottom: 10px; }
.diff-title { margin-bottom: 4px; }
.code-diff table.af { table-layout: fixed; }
.code-diff table.af td, .code-diff table.af th { white-space: normal; overflow-wrap: anywhere; }
.code-diff table.af th:first-child, .code-diff table.af td:first-child { width: 120px; }
</style>
