<script setup lang="ts">
import { computed, defineAsyncComponent, ref } from 'vue'
import { t } from '../../i18n'
import type { StrategyRow } from '../../services/strategies'

const CodeEditor = defineAsyncComponent(() => import('../CodeEditor.vue'))

const props = defineProps<{
  strategy: StrategyRow
  versions?: any[]
  viewingVersion?: any
  runs?: any[]
  /** The canvas owns the object index, so the rail is hidden there. */
  embedded?: boolean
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

const ordered = computed(() =>
  [...(props.versions || [])].sort((a, b) => Number(b.version) - Number(a.version)),
)

const previous = computed(
  () => ordered.value.find(item => Number(item.version) === currentVersion.value - 1) || null,
)

/** A version's outcome travels with it: how many runs it produced, how they did. */
const runStats = computed(() => {
  const groups = new Map<number, { values: number[]; count: number }>()
  for (const run of props.runs || []) {
    if (run.status !== 'completed') continue
    const version = Number(run.source_version || 0)
    const entry = groups.get(version) || { values: [], count: 0 }
    entry.count += 1
    const sharpe = run.metrics?.sharpe
    if (typeof sharpe === 'number') entry.values.push(sharpe)
    groups.set(version, entry)
  }
  const table = new Map<number, { runs: number; median: number | null }>()
  for (const [version, entry] of groups) {
    const values = [...entry.values].sort((a, b) => a - b)
    table.set(version, {
      runs: entry.count,
      median: values.length ? values[Math.floor((values.length - 1) / 2)] : null,
    })
  }
  return table
})

type Tab = 'code' | 'diff' | 'params'
const tab = ref<Tab>('code')

type Line = { type: 'same' | 'add' | 'del'; text: string; left: number | null; right: number | null }

function splitLines(value: unknown) {
  return String(value || '').replace(/\r\n/g, '\n').split('\n')
}

/** A line-level LCS, capped so a huge rewrite degrades to a plain replace. */
function lineDiff(before: string, after: string): Line[] {
  const a = splitLines(before)
  const b = splitLines(after)
  const n = a.length
  const m = b.length
  const out: Line[] = []
  if (n * m > 90000) {
    for (let index = 0; index < n; index += 1) out.push({ type: 'del', text: a[index], left: index + 1, right: null })
    for (let index = 0; index < m; index += 1) out.push({ type: 'add', text: b[index], left: null, right: index + 1 })
    return out
  }
  const dp: Uint32Array[] = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1))
  for (let i = n - 1; i >= 0; i -= 1) {
    for (let j = m - 1; j >= 0; j -= 1) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1])
    }
  }
  let i = 0
  let j = 0
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      out.push({ type: 'same', text: a[i], left: i + 1, right: j + 1 })
      i += 1
      j += 1
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      out.push({ type: 'del', text: a[i], left: i + 1, right: null })
      i += 1
    } else {
      out.push({ type: 'add', text: b[j], left: null, right: j + 1 })
      j += 1
    }
  }
  while (i < n) out.push({ type: 'del', text: a[i], left: i + 1, right: null }), (i += 1)
  while (j < m) out.push({ type: 'add', text: b[j], left: null, right: j + 1 }), (j += 1)
  return out
}

const codeLines = computed<Line[]>(() => {
  const text = selected.value?.spec?.code || props.strategy.code || ''
  return splitLines(text).map((line, index) => ({ type: 'same', text: line, left: index + 1, right: index + 1 }))
})

const codeDiff = computed<Line[]>(() => {
  if (!previous.value || props.strategy.engine !== 'code') return []
  const before = previous.value?.spec?.code || ''
  const after = selected.value?.spec?.code || ''
  if (!before && !after) return []
  if (before === after) return []
  return lineDiff(before as string, after as string)
})

const codeStats = computed(() => ({
  added: codeDiff.value.filter(line => line.type === 'add').length,
  removed: codeDiff.value.filter(line => line.type === 'del').length,
}))

function brief(value: unknown) {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'string') return value.length > 200 ? `${value.slice(0, 200)}…` : value
  if (typeof value !== 'object') return String(value)
  const entries = Object.entries(value as Record<string, unknown>)
    .filter(([, item]) => item !== null && item !== undefined && item !== '')
    .map(([key, item]) => `${key}=${typeof item === 'object' ? JSON.stringify(item) : String(item)}`)
  const text = entries.join(' · ')
  return text.length > 200 ? `${text.slice(0, 200)}…` : text || '—'
}

/** Spec fields that actually changed; the code itself is shown as a line diff. */
const specChanges = computed(() => {
  if (!previous.value) return []
  const before = (previous.value.spec || {}) as Record<string, any>
  const after = (selected.value?.spec || {}) as Record<string, any>
  return [...new Set([...Object.keys(before), ...Object.keys(after)])]
    .filter(key => !['code', 'code_hash', 'manifest'].includes(key))
    .sort()
    .map(key => ({
      key,
      before: before[key],
      after: after[key],
      changed: JSON.stringify(before[key] ?? null) !== JSON.stringify(after[key] ?? null),
    }))
    .filter(row => row.changed)
})

const manifest = computed(() => (selected.value?.spec?.manifest || {}) as Record<string, any>)
const spec = computed(() => (selected.value?.spec || {}) as Record<string, any>)
const params = computed(() => (selected.value?.params || selected.value?.spec?.params || {}) as Record<string, any>)

const specRows = computed(() => {
  const source = spec.value
  const keys = [
    'engine', 'market', 'universe', 'interval', 'rebalance', 'benchmark',
    'direction', 'weighting', 'selection', 'constraints', 'cost_model',
    'factor_name', 'factor_pool_id', 'expression',
  ]
  return keys
    .filter(key => source[key] !== undefined && source[key] !== null && source[key] !== '')
    .map(key => ({ key, value: brief(source[key]) }))
})

const addedLines = computed(() => codeStats.value.added)
const removedLines = computed(() => codeStats.value.removed)

function when(value?: string | null) {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? String(value).slice(0, 16).replace('T', ' ')
    : date.toLocaleString(undefined, { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function pick(version: number) {
  if (!version) return
  if (version === latest.value) emit('close')
  else emit('view', { version })
}
</script>

<template>
  <div class="src-page" :class="{ embedded }">
    <aside v-if="!embedded" class="src-versions">
      <button
        v-for="version in ordered"
        :key="version.version"
        class="src-version"
        :class="{ active: Number(version.version) === currentVersion }"
        @click="pick(Number(version.version))"
      >
        <span class="src-version-head">
          <span class="src-vnum">v{{ version.version }}</span>
          <span v-if="Number(version.version) === latest" class="badge blue">{{ t('Current') }}</span>
          <span v-if="version.origin === 'agent'" class="badge purple">AI</span>
        </span>
        <span class="src-vnote">{{ version.note || t('No note.') }}</span>
        <span class="src-vstats">
          {{ t('{n} runs', { n: runStats.get(Number(version.version))?.runs || 0 }) }}
          · {{ t('median Sharpe {value}', { value: runStats.get(Number(version.version))?.median?.toFixed(2) ?? '—' }) }}
        </span>
      </button>
      <div v-if="!ordered.length" class="src-empty sub">{{ t('No versions yet.') }}</div>
    </aside>

    <section class="src-body">
      <header class="src-head">
        <div class="src-title">
          <h4>v{{ currentVersion || '—' }}</h4>
          <span class="sub">{{ when(selected?.created_at) }}<template v-if="selected?.origin"> · {{ selected.origin }}</template></span>
          <span v-if="selected?.code_hash" class="src-hash mono" :title="selected.code_hash">
            {{ String(selected.code_hash).slice(0, 20) }}…
          </span>
        </div>
        <div class="src-actions">
          <button v-if="!isCurrent && currentVersion" class="btn btn-xs" @click="emit('restore', currentVersion)">
            {{ t('Restore this version') }}
          </button>
          <button class="btn btn-xs" @click="emit('contract')">{{ t('API reference') }}</button>
        </div>
      </header>

      <p v-if="selected?.note" class="src-note">{{ selected.note }}</p>

      <div class="src-tabs">
        <button class="src-tab" :class="{ active: tab === 'code' }" @click="tab = 'code'">
          {{ t('Code') }}
        </button>
        <button class="src-tab" :class="{ active: tab === 'diff' }" @click="tab = 'diff'">
          {{ t('Changes') }}
          <span v-if="previous" class="src-count">
            +{{ addedLines }} −{{ removedLines }}
            <template v-if="specChanges.length"> · {{ specChanges.length }}</template>
          </span>
        </button>
        <button class="src-tab" :class="{ active: tab === 'params' }" @click="tab = 'params'">
          {{ t('Parameters') }}
        </button>
      </div>

      <div class="src-content">
        <template v-if="tab === 'code'">
          <CodeEditor
            v-if="strategy.engine === 'code'"
            :model-value="String(selected?.spec?.code || strategy.code || '')"
            :readonly="true"
            min-height="420px"
          />
          <pre v-else-if="strategy.engine === 'pool'" class="src-pre mono">{{ spec.factor_pool_id }} · v{{ spec.factor_pool_version || 0 }}</pre>
          <pre v-else class="src-pre mono">{{ spec.expression || strategy.expression }}</pre>
        </template>

        <template v-else-if="tab === 'diff'">
          <div v-if="!previous" class="src-empty sub">{{ t('The first version of this strategy has nothing to diff against.') }}</div>
          <template v-else>
            <div v-if="codeDiff.length" class="src-diff">
              <div class="src-diff-head sub">
                {{ t('Code · v{before} → v{after}', { before: previous.version, after: currentVersion }) }}
                <span class="src-diff-stat"><span class="pos">+{{ addedLines }}</span> <span class="neg">−{{ removedLines }}</span></span>
              </div>
              <div class="src-diff-body mono">
                <div
                  v-for="(line, index) in codeDiff"
                  :key="index"
                  class="src-line"
                  :class="line.type"
                >
                  <span class="src-ln">{{ line.left ?? '' }}</span>
                  <span class="src-ln">{{ line.right ?? '' }}</span>
                  <span class="src-sign">{{ line.type === 'add' ? '+' : line.type === 'del' ? '−' : ' ' }}</span>
                  <span class="src-text">{{ line.text || ' ' }}</span>
                </div>
              </div>
            </div>
            <div v-else class="src-empty sub">{{ t('The code is identical to the previous version.') }}</div>

            <div v-if="specChanges.length" class="src-spec">
              <div class="src-diff-head sub">{{ t('Configuration changes') }}</div>
              <table class="af">
                <thead><tr><th>{{ t('Field') }}</th><th>{{ t('Before') }}</th><th>{{ t('After') }}</th></tr></thead>
                <tbody>
                  <tr v-for="row in specChanges" :key="row.key">
                    <td class="mono">{{ row.key }}</td>
                    <td class="mono src-before">{{ brief(row.before) }}</td>
                    <td class="mono src-after">{{ brief(row.after) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
        </template>

        <template v-else>
          <div class="src-params">
            <div class="src-block">
              <div class="src-block-title sub">{{ t('Parameters') }}</div>
              <pre class="src-pre mono">{{ JSON.stringify(params, null, 2) }}</pre>
            </div>
            <div v-if="manifest && Object.keys(manifest).length" class="src-block">
              <div class="src-block-title sub">{{ t('Manifest') }}</div>
              <dl class="src-dl">
                <template v-for="(value, key) in manifest" :key="key">
                  <dt>{{ key }}</dt>
                  <dd class="mono">{{ brief(value) }}</dd>
                </template>
              </dl>
            </div>
            <div class="src-block">
              <div class="src-block-title sub">{{ t('Specification') }}</div>
              <dl class="src-dl">
                <template v-for="row in specRows" :key="row.key">
                  <dt>{{ row.key }}</dt>
                  <dd class="mono">{{ row.value }}</dd>
                </template>
              </dl>
            </div>
          </div>
        </template>
      </div>
    </section>
  </div>
</template>

<style scoped>
.src-page {
  display: flex;
  gap: 18px;
  flex: 1;
  min-height: 0;
  min-width: 0;
}
.src-page.embedded { gap: 0; }
.src-page.embedded .src-body { min-height: 0; }
.src-versions {
  flex: 0 0 232px;
  min-height: 0;
  overflow: auto;
  padding-right: 10px;
  border-right: 1px dashed var(--border);
}
.src-version {
  display: flex;
  flex-direction: column;
  gap: 3px;
  width: 100%;
  padding: 7px 8px;
  border: none;
  border-radius: 6px;
  background: transparent;
  text-align: left;
  cursor: pointer;
}
.src-version:hover { background: var(--hover); }
.src-version.active { background: color-mix(in srgb, var(--primary) 8%, transparent); }
.src-version-head { display: flex; align-items: center; gap: 5px; }
.src-vnum { font-size: 12px; font-weight: 650; color: var(--text); }
.src-vnote {
  font-size: 10.5px;
  color: var(--text2);
  line-height: 1.35;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.src-vstats { font-size: 9.5px; color: var(--text2); }

.src-body {
  display: flex;
  flex-direction: column;
  gap: 8px;
  flex: 1;
  min-width: 0;
  min-height: 0;
}
.src-head { display: flex; align-items: flex-start; gap: 10px; }
.src-title { display: flex; align-items: baseline; gap: 10px; min-width: 0; flex-wrap: wrap; }
.src-title h4 { margin: 0; font-size: 14px; }
.src-hash { font-size: 9.5px; color: var(--text2); }
.src-actions { display: flex; gap: 6px; margin-left: auto; flex: none; }
.src-note { margin: 0; font-size: 11px; color: var(--text2); line-height: 1.5; }

.src-tabs { display: flex; gap: 2px; border-bottom: 1px dashed var(--border); }
.src-tab {
  padding: 5px 9px;
  border: none;
  background: transparent;
  color: var(--text2);
  font-size: 11.5px;
  cursor: pointer;
}
.src-tab:hover { color: var(--text); }
.src-tab.active { color: var(--text); font-weight: 600; box-shadow: inset 0 -2px 0 var(--primary); }
.src-count { margin-left: 5px; font-size: 9.5px; color: var(--text2); font-weight: 400; }

.src-content { flex: 1; min-height: 0; overflow: auto; }
.src-pre {
  margin: 0;
  padding: 10px;
  background: var(--hover);
  border-radius: 8px;
  font-size: 11px;
  line-height: 1.55;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.src-empty { padding: 16px 0; }
.src-diff-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin: 6px 0 4px;
  font-size: 10.5px;
}
.src-diff-stat { margin-left: auto; font-family: var(--mono); }
.src-diff-stat .pos { color: var(--green); }
.src-diff-stat .neg { color: var(--red); }
.src-diff-body {
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow: auto;
  font-size: 11px;
  line-height: 1.5;
}
.src-line { display: flex; gap: 0; white-space: pre; }
.src-line > span { padding: 0 4px; }
.src-ln {
  width: 38px;
  flex: none;
  text-align: right;
  color: var(--text2);
  opacity: 0.7;
  user-select: none;
}
.src-sign { width: 14px; flex: none; color: var(--text2); }
.src-text { flex: 1; }
.src-line.add { background: rgba(5, 150, 105, 0.1); }
.src-line.add .src-sign { color: var(--green); }
.src-line.del { background: rgba(220, 38, 38, 0.09); }
.src-line.del .src-sign { color: var(--red); }
.src-spec { margin-top: 12px; }
.src-spec table.af td { white-space: normal; overflow-wrap: anywhere; font-size: 10.5px; }
.src-before { color: var(--red); }
.src-after { color: var(--green); }
.src-params { display: flex; flex-direction: column; gap: 14px; }
.src-block-title { margin-bottom: 4px; }
.src-dl { display: grid; grid-template-columns: 130px minmax(0, 1fr); gap: 4px 12px; margin: 0; }
.src-dl dt { font-size: 10px; color: var(--text2); font-family: var(--mono); }
.src-dl dd { margin: 0; font-size: 11px; overflow-wrap: anywhere; }
@media (max-width: 900px) {
  .src-page { flex-direction: column; }
  .src-versions { flex: none; border-right: none; border-bottom: 1px dashed var(--border); padding: 0 0 8px; }
}
</style>
