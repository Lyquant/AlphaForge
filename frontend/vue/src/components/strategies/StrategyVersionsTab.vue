<script setup lang="ts">
import { computed } from 'vue'
import { t } from '../../i18n'

const props = defineProps<{ versions: any[]; viewingVersion: any }>()

const previous = computed(() => {
  const version = Number(props.viewingVersion?.version || 0)
  return props.versions.find(item => Number(item.version) === version - 1) || null
})

const diffRows = computed(() => {
  if (!props.viewingVersion) return []
  const before = (previous.value?.spec || {}) as Record<string, any>
  const after = (props.viewingVersion.spec || {}) as Record<string, any>
  const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])].sort()
  return keys
    .map(key => ({
      key,
      before: JSON.stringify(before[key] ?? null),
      after: JSON.stringify(after[key] ?? null),
      changed: JSON.stringify(before[key] ?? null) !== JSON.stringify(after[key] ?? null),
    }))
    .filter(row => row.changed)
})

function when(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value).slice(0, 19).replace('T', ' ') : date.toLocaleString()
}
const emit = defineEmits<{ view: [version: any]; restore: [version: number]; close: [] }>()
</script>

<template>
            <div class="form-title">{{ t('Source versions') }}</div>
            <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Version') }}</th><th>{{ t('Note') }}</th><th>{{ t('Hash') }}</th><th>{{ t('Created') }}</th><th></th></tr></thead>
              <tbody>
                <tr v-for="v in versions" :key="v.version">
                  <td>v{{ v.version }}</td>
                  <td>{{ v.note || '—' }}</td>
                  <td class="mono">{{ (v.code_hash || '').slice(0, 12) || '—' }}</td>
                  <td class="mono">{{ when(v.created_at) }}</td>
                  <td>
                    <div class="row-actions">
                      <button class="btn btn-xs" @click="emit('view', v)">{{ t('View') }}</button>
                      <button v-if="v.version !== props.versions[0]?.version" class="btn btn-xs" @click="emit('restore', v.version)">{{ t('Restore') }}</button>
                    </div>
                  </td>
                </tr>
                <tr v-if="!versions.length"><td colspan="5" class="empty">{{ t('No versions yet.') }}</td></tr>
              </tbody>
            </table>
            </div>
            <div v-if="viewingVersion" class="manifest-card">
              <div class="detail-head">
                <div class="form-title" style="margin:0">
                  {{ t('Version v{version}', { version: viewingVersion.version }) }}
                </div>
                <button class="btn btn-xs" @click="emit('close')">{{ t('Close') }}</button>
              </div>
              <div v-if="diffRows.length" class="diff-table">
                <div class="form-title">{{ t('Changes from v{version}', { version: previous?.version ?? '—' }) }}</div>
                <table class="af">
                  <thead><tr><th>{{ t('Field') }}</th><th>{{ t('Before') }}</th><th>{{ t('After') }}</th></tr></thead>
                  <tbody>
                    <tr v-for="row in diffRows" :key="row.key">
                      <td class="mono">{{ row.key }}</td>
                      <td class="mono">{{ row.before }}</td>
                      <td class="mono">{{ row.after }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <pre v-if="viewingVersion.code" class="contract mono">{{ viewingVersion.code }}</pre>
              <pre v-if="viewingVersion.spec && Object.keys(viewingVersion.spec).length" class="contract mono">{{ JSON.stringify(viewingVersion.spec, null, 2) }}</pre>
            </div>
          
</template>

<style scoped>
.manifest-card { margin-top: 10px; padding: 10px; border: 1px solid var(--border); border-radius: var(--radius); }
.diff-table { margin-bottom: 10px; }
.diff-table table { margin-top: 4px; }
</style>
