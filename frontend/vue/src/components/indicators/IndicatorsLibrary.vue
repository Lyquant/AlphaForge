<script setup lang="ts">
import { t } from '../../i18n'
import TablePager from '../TablePager.vue'

defineProps<{
  catalog: any[]
  activeKey: string
  customRows: any[]
  customTotal: number
  customLoading: boolean
  versionsList: any[]
  categoryLabel: (category: string) => string
  openCustom: (item: any) => void
  onCustomSearch: () => void
  changeCustomPage: (page: number) => void
  changeCustomSize: (size: number) => void
  loadVersions: () => void
  saveVersion: () => void
  restoreVersion: (version: number) => void
}>()

const emit = defineEmits<{ 'open-chart': [key: string] }>()
const libraryTab = defineModel<'builtin' | 'custom'>('libraryTab', { required: true })
const customQuery = defineModel<string>('customQuery', { required: true })
const customPage = defineModel<number>('customPage', { required: true })
const customPageSize = defineModel<number>('customPageSize', { required: true })
const versionFormula = defineModel<string>('versionFormula', { required: true })
const versionNote = defineModel<string>('versionNote', { required: true })
</script>

<template>
    <div class="card">
      <div class="tab-bar">
        <button class="tab-btn" :class="{ active: libraryTab === 'builtin' }" @click="libraryTab = 'builtin'">{{ t('Built-in') }}</button>
        <button class="tab-btn" :class="{ active: libraryTab === 'custom' }" @click="libraryTab = 'custom'">{{ t('Custom') }}</button>
      </div>
      <div v-if="libraryTab === 'builtin'" class="table-scroll">
        <table class="af">
          <thead><tr><th>{{ t('Indicator') }}</th><th>{{ t('Category') }}</th><th>{{ t('Outputs') }}</th><th>{{ t('Formula') }}</th><th></th></tr></thead>
          <tbody>
            <tr v-for="item in catalog.filter(i => !i.custom)" :key="item.key">
              <td>{{ item.label }}</td>
              <td>{{ categoryLabel(item.category) }}</td>
              <td class="mono">{{ item.outputs.join(', ') }}</td>
              <td class="mono sub-label">{{ item.formula }}</td>
              <td class="row-actions">
                <button class="btn btn-xs" @click="emit('open-chart', item.key)">{{ t('Add to chart') }}</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div v-if="libraryTab === 'custom'" id="custom-browser" class="card" style="margin-top:12px">
      <div class="detail-head">
        <div>
          <h3>{{ t('Custom indicators') }}</h3>
          <span class="sub">{{ t('{n} saved formulas', { n: customTotal }) }}</span>
        </div>
        <input
          v-model="customQuery"
          class="param-input"
          style="max-width:260px"
          :placeholder="t('Search custom indicators')"
          @input="onCustomSearch"
        />
      </div>
      <div class="table-scroll">
        <table class="af">
          <thead>
            <tr><th>{{ t('Name') }}</th><th>{{ t('Key') }}</th><th>{{ t('Formula') }}</th><th>{{ t('Panel') }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in customRows" :key="item.key" class="row-click" @click="openCustom(item)">
              <td>{{ item.label }}</td>
              <td class="mono">{{ item.key }}</td>
              <td class="mono sub-label">{{ item.formula }}</td>
              <td>{{ item.panel }}</td>
            </tr>
            <tr v-if="!customRows.length && !customLoading">
              <td colspan="4" class="empty">{{ t('No custom indicators yet.') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <TablePager
        :total="customTotal"
        :page="customPage"
        :page-size="customPageSize"
        @update:page="changeCustomPage"
        @update:page-size="changeCustomSize"
      />
    </div>

    <div class="card" v-if="activeKey.startsWith('custom:')" style="margin-top:12px">
      <div class="detail-head">
        <div>
          <h3>{{ t('Indicator versions') }}</h3>
          <span class="sub">{{ t('Alerts bind to the version selected at creation') }}</span>
        </div>
        <button class="btn btn-xs" @click="loadVersions">{{ t('Refresh') }}</button>
      </div>
      <div class="row-actions" style="margin-bottom:8px">
        <input v-model="versionFormula" class="param-input mono" style="max-width:320px" placeholder="CLOSE - MA(CLOSE,20)" />
        <input v-model="versionNote" class="param-input" style="max-width:180px" :placeholder="t('note')" />
        <button class="btn btn-sm" @click="saveVersion">{{ t('Save new version') }}</button>
      </div>
      <div class="table-scroll">
      <table class="af">
        <thead><tr><th>{{ t('Version') }}</th><th>{{ t('Formula') }}</th><th>{{ t('Note') }}</th><th>{{ t('Created') }}</th><th></th></tr></thead>
        <tbody>
          <tr v-for="v in versionsList" :key="v.version">
            <td>v{{ v.version }}</td>
            <td class="mono">{{ v.formula }}</td>
            <td>{{ v.note || '—' }}</td>
            <td class="mono">{{ v.created_at }}</td>
            <td><button class="btn btn-xs" @click="restoreVersion(v.version)">{{ t('Restore') }}</button></td>
          </tr>
          <tr v-if="!versionsList.length"><td colspan="5" class="empty">{{ t('No versions yet.') }}</td></tr>
        </tbody>
      </table>
      </div>
    </div>
</template>

<style scoped>
.row-click { cursor: pointer; }
.row-click:hover { background: var(--hover); }
</style>
